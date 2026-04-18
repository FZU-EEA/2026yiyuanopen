"""
EC800M Voice Chat - WebSocket streaming server
Pipeline: device streams AMR chunks → VAD → ASR → streaming LLM → per-sentence TTS → MP3 stream back.

Target latency: first audio response in 1-2s after user stops speaking.
"""

import os
import sys
import time
import json
import asyncio
import subprocess
import logging
import tempfile
from urllib.parse import quote

import torch
import httpx
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form
from fastapi.responses import Response

# ── Config ───────────────────────────────────────────
ASR_MODEL_DIR = "/home/eea/FireRedASR/pretrained_models/FireRedASR-LLM-L"
FIREREDASR_ROOT = "/home/eea/FireRedASR"

LLM_BASE_URL = "https://cch.inmoe.org/v1"
LLM_API_KEY = "sk-c0cff88c1205b86425979555f4c4bb4f"
LLM_MODEL = "gpt-5.4-mini"  # 更快的模型
LLM_PROXY = "socks5://172.16.60.62:5555"

BERTVITS2_ROOT = "/home/eea/Bert-VITS2-orig"
BERTVITS2_CONFIG = "/mnt/backup/ai-xiaofei/config.json"
BERTVITS2_MODEL = "/mnt/backup/ai-xiaofei/G_1800.pth"
BERTVITS2_SPEAKER = "TF"

SYSTEM_PROMPT = "你是语音助手。用最简短的中文回答，不超过 20 字。不要 markdown。"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("voice-ws")

# ── Model Loading ───────────────────────────────────
sys.path.insert(0, FIREREDASR_ROOT)
os.environ["CUDA_VISIBLE_DEVICES"] = "0"
from fireredasr.models.fireredasr import FireRedAsr

log.info("Loading FireRedASR…")
asr_model = FireRedAsr.from_pretrained("llm", ASR_MODEL_DIR)
log.info("ASR ready")

# Bert-VITS2
sys.path.insert(0, BERTVITS2_ROOT)
os.chdir(BERTVITS2_ROOT)
import utils as bv_utils
import commons as bv_commons
from models import SynthesizerTrn as BVSynthesizerTrn
from text.symbols import symbols as bv_symbols
from text import cleaned_text_to_sequence as bv_cleaned_text_to_sequence
from text import get_bert as bv_get_bert
from text.cleaner import clean_text as bv_clean_text

bertvits_hps = bv_utils.get_hparams_from_file(BERTVITS2_CONFIG)
bertvits_net_g = BVSynthesizerTrn(
    len(bv_symbols),
    bertvits_hps.data.filter_length // 2 + 1,
    bertvits_hps.train.segment_size // bertvits_hps.data.hop_length,
    n_speakers=bertvits_hps.data.n_speakers,
    **bertvits_hps.model,
).cuda()
bv_utils.load_checkpoint(BERTVITS2_MODEL, bertvits_net_g, None, skip_optimizer=True)
bertvits_net_g.eval()
bertvits_sr = bertvits_hps.data.sampling_rate
log.info("Bert-VITS2 ready (sr=%d)", bertvits_sr)



# VAD (webrtcvad - lightweight C-based)
import webrtcvad
vad = webrtcvad.Vad(3)  # aggressiveness 0-3; 3 最严格，减少误触发
VAD_FRAME_MS = 30  # 30ms frames @ 16kHz = 480 samples = 960 bytes
log.info("VAD ready (webrtcvad mode=2)")


def has_voice_in_pcm(pcm_int16: np.ndarray) -> bool:
    """Check if any 30ms frame in pcm has voice. pcm is int16 @ 16kHz mono."""
    # webrtcvad needs 10/20/30ms frames
    frame_samples = 16000 * VAD_FRAME_MS // 1000
    voice_frames = 0
    total_frames = 0
    for i in range(0, len(pcm_int16) - frame_samples, frame_samples):
        frame = pcm_int16[i:i + frame_samples].tobytes()
        if vad.is_speech(frame, 16000):
            voice_frames += 1
        total_frames += 1
    if total_frames == 0:
        return False
    # Consider speech if >50% of frames have voice（严格：减少误触发）
    return voice_frames / total_frames > 0.5

# ── Helpers ─────────────────────────────────────────
def amr_to_pcm_wav(amr_path: str, target_sr: int = 16000) -> np.ndarray:
    """Decode AMR to int16 PCM array at target_sr."""
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", amr_path,
         "-ar", str(target_sr), "-ac", "1", "-f", "s16le", "-"],
        capture_output=True, check=False,
    )
    if proc.returncode != 0:
        return np.zeros(0, dtype=np.int16)
    return np.frombuffer(proc.stdout, dtype=np.int16)


def asr_transcribe_file(wav_path: str) -> str:
    results = asr_model.transcribe(
        ["u"], [wav_path],
        {"use_gpu": 1, "beam_size": 3, "decode_max_len": 0, "decode_min_len": 0,
         "repetition_penalty": 3.0, "llm_length_penalty": 1.0, "temperature": 1.0},
    )
    return results[0]["text"] if results else ""


def bertvits2_sentence_to_mp3(text: str) -> bytes:
    """Synth one sentence → 24kHz mono 64kbps MP3."""
    if not text.strip():
        return b""
    bert, phones, tones, lang_ids = _bv_get_text(text, "ZH")
    device = "cuda"
    with torch.no_grad():
        speakers = torch.LongTensor([bertvits_hps.data.spk2id[BERTVITS2_SPEAKER]]).to(device)
        audio = bertvits_net_g.infer(
            phones.to(device).unsqueeze(0),
            torch.LongTensor([phones.size(0)]).to(device),
            speakers,
            tones.to(device).unsqueeze(0),
            lang_ids.to(device).unsqueeze(0),
            bert.to(device).unsqueeze(0),
            noise_scale=0.5, noise_scale_w=0.9, length_scale=1.0, sdp_ratio=0.2,
        )[0][0, 0].cpu().numpy()
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()
    proc = subprocess.Popen(
        ["ffmpeg", "-y",
         "-f", "s16le", "-ar", str(bertvits_sr), "-ac", "1", "-i", "pipe:0",
         "-ar", "24000", "-ac", "1",
         "-codec:a", "libmp3lame", "-b:a", "64k",
         "-f", "mp3", "pipe:1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    mp3, _ = proc.communicate(pcm)
    return mp3


def _bv_get_text(text, lang):
    norm_text, phone, tone, word2ph = bv_clean_text(text, lang)
    phone, tone, language = bv_cleaned_text_to_sequence(phone, tone, lang)
    if bertvits_hps.data.add_blank:
        phone = bv_commons.intersperse(phone, 0)
        tone = bv_commons.intersperse(tone, 0)
        language = bv_commons.intersperse(language, 0)
        for i in range(len(word2ph)):
            word2ph[i] = word2ph[i] * 2
        word2ph[0] += 1
    bert = bv_get_bert(norm_text, word2ph, lang)
    return bert, torch.LongTensor(phone), torch.LongTensor(tone), torch.LongTensor(language)


async def llm_stream(user_text: str, history: list) -> "async generator":
    """Streaming LLM call. Yields text deltas."""
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    msgs.extend(history[-10:])
    msgs.append({"role": "user", "content": user_text})

    transport = httpx.AsyncHTTPTransport(proxy=LLM_PROXY) if LLM_PROXY else None
    async with httpx.AsyncClient(transport=transport, timeout=60) as client:
        async with client.stream(
            "POST", f"{LLM_BASE_URL}/responses",
            headers={
                "Authorization": f"Bearer {LLM_API_KEY}",
                "Content-Type": "application/json",
                "User-Agent": "codex-cli",
            },
            json={"model": LLM_MODEL, "input": msgs, "stream": True},
        ) as resp:
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    evt = json.loads(line[6:])
                except Exception:
                    continue
                if evt.get("type") == "response.output_text.delta":
                    delta = evt.get("delta", "")
                    if delta:
                        yield delta
                elif evt.get("type") == "response.completed":
                    return


def split_sentences(text: str) -> list:
    """Split on Chinese/English sentence terminators; returns (sentences, remainder)."""
    import re
    parts = re.split(r"([。！？!?])", text)
    sentences = []
    buf = ""
    for i in range(0, len(parts) - 1, 2):
        sent = parts[i] + parts[i + 1]
        if sent.strip():
            sentences.append(sent)
    remainder = parts[-1] if len(parts) % 2 == 1 else ""
    return sentences, remainder


# ── State Machine per Connection ─────────────────────
class Session:
    """Per-connection state: audio ring buffer, conversation history, state."""

    def __init__(self):
        self.audio_int16 = np.zeros(0, dtype=np.int16)  # 16kHz PCM buffer
        self.history: list = []
        self.state = "idle"           # idle → listening → processing → speaking
        self.last_voice_ts = 0.0
        self.voice_started = False

    def append_pcm(self, pcm: np.ndarray):
        self.audio_int16 = np.concatenate([self.audio_int16, pcm])
        # keep max 30s
        max_len = 16000 * 30
        if len(self.audio_int16) > max_len:
            self.audio_int16 = self.audio_int16[-max_len:]

    def clear_audio(self):
        self.audio_int16 = np.zeros(0, dtype=np.int16)


# ── FastAPI ─────────────────────────────────────────
app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok", "mode": "ws-streaming", "tts": f"Bert-VITS2/{BERTVITS2_SPEAKER}"}


async def _keepalive_task(ws: WebSocket, stop_event: asyncio.Event):
    """每 15 秒发 ping，防 FRP 空闲断开"""
    try:
        while not stop_event.is_set():
            await asyncio.sleep(15)
            if stop_event.is_set():
                break
            try:
                await ws.send_text(json.dumps({"type": "ping"}))
            except Exception:
                break
    except Exception:
        pass


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    sess = Session()
    log.info("WS connected")
    amr_chunks = []

    # Greeting so client can verify recv works
    await ws.send_text(json.dumps({"type": "hello", "msg": "connected"}))

    stop_ka = asyncio.Event()
    ka_task = asyncio.create_task(_keepalive_task(ws, stop_ka))

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                log.info("client disconnect")
                break

            if msg.get("bytes") is not None:
                # Audio chunk (AMR bytes)
                amr_data = msg["bytes"]
                # Write to temp AMR file and decode
                with tempfile.NamedTemporaryFile(suffix=".amr", delete=False) as f:
                    f.write(amr_data)
                    amr_path = f.name
                try:
                    pcm = amr_to_pcm_wav(amr_path, 16000)
                    sess.append_pcm(pcm)
                finally:
                    os.unlink(amr_path)

                # VAD check on last ~1s of audio
                if len(sess.audio_int16) >= 16000:
                    recent = sess.audio_int16[-16000:]
                    has_voice = has_voice_in_pcm(recent)
                    now = time.time()
                    if has_voice:
                        if not sess.voice_started:
                            log.info("Voice started")
                            await ws.send_text(json.dumps({"type": "vad", "state": "speech"}))
                            sess.voice_started = True
                        sess.last_voice_ts = now
                    else:
                        # If voice has ended for > 0.4s → trigger processing
                        if sess.voice_started and (now - sess.last_voice_ts) > 0.4:
                            log.info("Voice ended, processing")
                            sess.voice_started = False
                            await _process_utterance(ws, sess)
                            sess.clear_audio()

            elif msg.get("text") is not None:
                try:
                    d = json.loads(msg["text"])
                except Exception:
                    continue
                if d.get("type") == "reset":
                    sess.clear_audio()
                    sess.voice_started = False
                    sess.history.clear()
    except WebSocketDisconnect:
        log.info("WS disconnected")
    finally:
        stop_ka.set()
        try:
            await ka_task
        except:
            pass


async def _process_utterance(ws: WebSocket, sess: Session):
    """Run ASR → streaming LLM → per-sentence TTS, send back as MP3 chunks."""
    sess.state = "processing"
    # Save audio to WAV for ASR
    import wave
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav_path = f.name
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(sess.audio_int16.tobytes())

    try:
        t0 = time.time()
        user_text = asr_transcribe_file(wav_path)
        log.info("ASR [%.2fs]: %s", time.time() - t0, user_text)
        if not user_text.strip():
            return
        await ws.send_text(json.dumps({"type": "user", "text": user_text}))

        # Collect full LLM response, then generate ONE MP3
        full_reply = ""
        async for delta in llm_stream(user_text, sess.history):
            full_reply += delta
        log.info("LLM done: %s", full_reply)
        await ws.send_text(json.dumps({"type": "partial", "text": full_reply}))

        sess.state = "speaking"
        await ws.send_text(json.dumps({"type": "tts_start"}))
        t1 = time.time()
        mp3 = bertvits2_sentence_to_mp3(full_reply)
        log.info("TTS [%.2fs] full reply → %d bytes", time.time() - t1, len(mp3))
        if mp3:
            await ws.send_bytes(mp3)

        sess.history.append({"role": "user", "content": user_text})
        sess.history.append({"role": "assistant", "content": full_reply})
        if len(sess.history) > 20:
            sess.history = sess.history[-20:]

        await ws.send_text(json.dumps({"type": "tts_end", "reply": quote(full_reply)}))
    finally:
        os.unlink(wav_path)
        sess.state = "idle"


@app.get("/ota/client.py")
def ota_client():
    """Provide latest device client code."""
    try:
        with open("/home/eea/voice-chat-server/ec800m_client.py", "rb") as f:
            return Response(content=f.read(), media_type="text/plain")
    except Exception as e:
        return Response(content=str(e), status_code=500)


@app.get("/ota/ws_client.py")
def ota_ws_client():
    """Provide WebSocket device client."""
    try:
        with open("/home/eea/voice-chat-server/ec800m_ws_client.py", "rb") as f:
            return Response(content=f.read(), media_type="text/plain")
    except Exception as e:
        return Response(content=str(e), status_code=500)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8090)
