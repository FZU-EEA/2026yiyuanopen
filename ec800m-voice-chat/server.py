"""
EC800M Voice Chat Server
ASR (FireRedASR-LLM) + LLM (GPT-5.4 via responses API) + TTS (edge-tts)

Endpoint: POST /chat
  - Upload AMR/WAV audio
  - Returns MP3 audio response + text
"""

import os
import sys
import time
import json
import asyncio
import tempfile
import subprocess
import logging

import torch
import httpx
import edge_tts
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import Response

# ── Config ──────────────────────────────────────────────

ASR_MODEL_DIR = os.environ.get("ASR_MODEL_DIR", "/home/eea/FireRedASR/pretrained_models/FireRedASR-LLM-L")
FIREREDASR_ROOT = os.environ.get("FIREREDASR_ROOT", "/home/eea/FireRedASR")

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://cch.inmoe.org/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "sk-c0cff88c1205b86425979555f4c4bb4f")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-5.4")
LLM_PROXY = os.environ.get("LLM_PROXY", "socks5://172.16.60.62:5555")

TTS_VOICE = os.environ.get("TTS_VOICE", "zh-CN-XiaoyiNeural")  # edge-tts 回退
TTS_RATE = os.environ.get("TTS_RATE", "+0%")

# Bert-VITS2 (优先使用) -- 设置 TTS_ENGINE=edge 切回 edge-tts
TTS_ENGINE = os.environ.get("TTS_ENGINE", "bertvits2")
BERTVITS2_ROOT = os.environ.get("BERTVITS2_ROOT", "/home/eea/Bert-VITS2-orig")
BERTVITS2_CONFIG = os.environ.get("BERTVITS2_CONFIG", "/mnt/backup/ai-xiaofei/config.json")
BERTVITS2_MODEL = os.environ.get("BERTVITS2_MODEL", "/mnt/backup/ai-xiaofei/G_1800.pth")
BERTVITS2_SPEAKER = os.environ.get("BERTVITS2_SPEAKER", "TF")

SYSTEM_PROMPT = os.environ.get("SYSTEM_PROMPT",
    "你是一个友好的语音助手。用简短、口语化的中文回答。不要使用markdown格式。")

CUDA_DEVICE = int(os.environ.get("CUDA_DEVICE", "0"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("voice-chat")

# ── ASR Init ────────────────────────────────────────────

sys.path.insert(0, FIREREDASR_ROOT)
os.environ["CUDA_VISIBLE_DEVICES"] = str(CUDA_DEVICE)

from fireredasr.models.fireredasr import FireRedAsr

log.info("Loading FireRedASR-LLM model...")
t0 = time.time()
asr_model = FireRedAsr.from_pretrained("llm", ASR_MODEL_DIR)
log.info("ASR model loaded in %.1fs", time.time() - t0)

# ── Bert-VITS2 Init (optional) ──────────────────────────

bertvits_net_g = None
bertvits_hps = None
bertvits_infer = None
bertvits_sr = 44100

bertvits_commons = None
bertvits_get_text = None

if TTS_ENGINE == "bertvits2":
    log.info("Loading Bert-VITS2 V1.0.1 model...")
    try:
        sys.path.insert(0, BERTVITS2_ROOT)
        os.chdir(BERTVITS2_ROOT)  # BERT path is relative in V1.0.1 code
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
        bertvits_commons = bv_commons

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
            import torch as _torch
            return bert, _torch.LongTensor(phone), _torch.LongTensor(tone), _torch.LongTensor(language)

        bertvits_get_text = _bv_get_text
        log.info("Bert-VITS2 V1.0.1 loaded (speaker=%s, sr=%d)", BERTVITS2_SPEAKER, bertvits_sr)
    except Exception as e:
        import traceback
        log.error("Failed to load Bert-VITS2, fallback to edge-tts: %s", e)
        traceback.print_exc()
        TTS_ENGINE = "edge"

# Conversation history per session (simple in-memory)
conversations = {}

# ── Helpers ─────────────────────────────────────────────

def convert_to_wav(input_path: str) -> str:
    """Convert any audio to 16kHz 16-bit PCM WAV via ffmpeg."""
    wav_path = input_path + ".wav"
    subprocess.run([
        "ffmpeg", "-y", "-i", input_path,
        "-ar", "16000", "-ac", "1", "-acodec", "pcm_s16le", "-f", "wav",
        wav_path
    ], capture_output=True, check=True)
    return wav_path


def asr_transcribe(wav_path: str) -> tuple:
    """Run ASR, return (text, rtf)."""
    t0 = time.time()
    results = asr_model.transcribe(
        ["utt1"], [wav_path],
        {
            "use_gpu": 1,
            "beam_size": 3,
            "decode_max_len": 0,
            "decode_min_len": 0,
            "repetition_penalty": 3.0,
            "llm_length_penalty": 1.0,
            "temperature": 1.0,
        }
    )
    elapsed = time.time() - t0
    text = results[0]["text"] if results else ""
    return text, elapsed


def llm_chat(user_text: str, session_id: str = "default") -> str:
    """Call LLM via responses API (SSE stream), return full text."""
    if session_id not in conversations:
        conversations[session_id] = []

    history = conversations[session_id]

    # Build input with history
    input_parts = []
    if SYSTEM_PROMPT:
        input_parts.append({"role": "system", "content": SYSTEM_PROMPT})
    for msg in history[-10:]:  # keep last 10 turns
        input_parts.append(msg)
    input_parts.append({"role": "user", "content": user_text})

    transport = httpx.HTTPTransport(proxy=LLM_PROXY) if LLM_PROXY else None
    with httpx.Client(transport=transport, timeout=30) as client:
        resp = client.post(
            f"{LLM_BASE_URL}/responses",
            headers={
                "Authorization": f"Bearer {LLM_API_KEY}",
                "Content-Type": "application/json",
                "User-Agent": "codex-cli",
            },
            json={
                "model": LLM_MODEL,
                "input": input_parts,
            },
        )

    # Parse response: JSON (non-streaming) or SSE (streaming)
    full_text = ""
    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        # Non-streaming JSON response
        data = resp.json()
        for item in data.get("output", []):
            if item.get("type") == "message":
                for c in item.get("content", []):
                    if c.get("type") == "output_text":
                        full_text = c.get("text", "")
                        break
    else:
        # SSE streaming response
        for line in resp.text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            line = line.strip()
            if line.startswith("data: "):
                try:
                    evt = json.loads(line[6:])
                    if evt.get("type") == "response.output_text.done":
                        full_text = evt.get("text", "")
                        break
                    if evt.get("type") == "response.output_text.delta":
                        full_text += evt.get("delta", "")
                except json.JSONDecodeError:
                    continue

    # Update history
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": full_text})

    # Trim history
    if len(history) > 20:
        conversations[session_id] = history[-20:]

    return full_text


async def _edge_tts(text: str) -> bytes:
    communicate = edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE)
    mp3_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_data += chunk["data"]
    return mp3_data


def _bertvits2_tts(text: str) -> bytes:
    """Bert-VITS2 V1.0.1 synth → 16kHz mono PCM WAV (EC800M 原生兼容)."""
    import numpy as np
    import torch

    bert, phones, tones, lang_ids = bertvits_get_text(text, "ZH")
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

    # 保留原始音色：24kHz mono MP3 64kbps（比 16kHz 保留更多高频细节，不加 EQ）
    proc = subprocess.Popen(
        ["ffmpeg", "-y",
         "-f", "s16le", "-ar", str(bertvits_sr), "-ac", "1", "-i", "pipe:0",
         "-ar", "24000", "-ac", "1",
         "-codec:a", "libmp3lame", "-b:a", "64k",
         "-f", "mp3", "pipe:1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    mp3_data, _ = proc.communicate(pcm)
    return mp3_data


async def tts_synthesize(text: str) -> bytes:
    """Convert text to MP3. Uses Bert-VITS2 if configured, else edge-tts."""
    if TTS_ENGINE == "bertvits2" and bertvits_net_g is not None:
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _bertvits2_tts, text)
    return await _edge_tts(text)


# ── FastAPI App ─────────────────────────────────────────

app = FastAPI(title="Voice Chat Server")


@app.get("/ota/client.py")
def ota_client():
    """Provide latest client code for OTA download from device."""
    try:
        with open("/home/eea/voice-chat-server/ec800m_client.py", "rb") as f:
            content = f.read()
        return Response(content=content, media_type="text/plain")
    except Exception as e:
        return Response(content=str(e), status_code=500)


@app.get("/health")
def health():
    tts_label = f"Bert-VITS2/{BERTVITS2_SPEAKER}" if (TTS_ENGINE == "bertvits2" and bertvits_net_g is not None) else TTS_VOICE
    return {"status": "ok", "asr": "FireRedASR-LLM-L", "llm": LLM_MODEL, "tts": tts_label}


@app.get("/voices")
async def list_voices():
    """List available TTS voices."""
    voices = await edge_tts.list_voices()
    zh_voices = [v for v in voices if v["Locale"].startswith("zh-")]
    return {"voices": [{"name": v["ShortName"], "gender": v["Gender"]} for v in zh_voices]}


@app.post("/chat")
async def chat(
    audio: UploadFile = File(...),
    session_id: str = Form(default="default"),
):
    """
    Full voice chat pipeline:
    1. Receive audio (AMR/WAV/MP3)
    2. ASR -> text
    3. LLM -> reply text
    4. TTS -> reply audio (MP3)
    """
    total_t0 = time.time()

    # Save uploaded audio
    suffix = os.path.splitext(audio.filename or "audio.amr")[1] or ".amr"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        content = await audio.read()
        f.write(content)
        input_path = f.name

    try:
        # 1. Convert to WAV
        wav_path = convert_to_wav(input_path)

        # 2. ASR
        asr_t0 = time.time()
        user_text, _ = asr_transcribe(wav_path)
        asr_time = time.time() - asr_t0
        log.info("ASR [%.2fs]: %s", asr_time, user_text)

        if not user_text.strip():
            return Response(
                content=json.dumps({"error": "empty_speech", "text": ""}, ensure_ascii=False),
                media_type="application/json",
                status_code=200,
            )

        # 3. LLM
        llm_t0 = time.time()
        reply_text = llm_chat(user_text, session_id)
        llm_time = time.time() - llm_t0
        log.info("LLM [%.2fs]: %s", llm_time, reply_text[:100])

        # 4. TTS
        tts_t0 = time.time()
        mp3_data = await tts_synthesize(reply_text)
        tts_time = time.time() - tts_t0
        log.info("TTS [%.2fs]: %d bytes", tts_time, len(mp3_data))

        total_time = time.time() - total_t0
        log.info("Total: %.2fs (ASR=%.2f LLM=%.2f TTS=%.2f)",
                 total_time, asr_time, llm_time, tts_time)

        # 统一输出 MP3
        media_type = "audio/mpeg"
        from urllib.parse import quote
        return Response(
            content=mp3_data,
            media_type=media_type,
            headers={
                "X-User-Text": quote(user_text),
                "X-Reply-Text": quote(reply_text),
                "X-ASR-Time": f"{asr_time:.2f}",
                "X-LLM-Time": f"{llm_time:.2f}",
                "X-TTS-Time": f"{tts_time:.2f}",
                "X-Total-Time": f"{total_time:.2f}",
            },
        )
    finally:
        os.unlink(input_path)
        if os.path.exists(input_path + ".wav"):
            os.unlink(input_path + ".wav")


@app.post("/asr")
async def asr_only(audio: UploadFile = File(...)):
    """ASR only endpoint - returns text."""
    suffix = os.path.splitext(audio.filename or "audio.amr")[1] or ".amr"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        content = await audio.read()
        f.write(content)
        input_path = f.name
    try:
        wav_path = convert_to_wav(input_path)
        text, elapsed = asr_transcribe(wav_path)
        return {"text": text, "time": round(elapsed, 2)}
    finally:
        os.unlink(input_path)
        if os.path.exists(input_path + ".wav"):
            os.unlink(input_path + ".wav")


@app.post("/tts")
async def tts_only(text: str = Form(...), voice: str = Form(default=None)):
    """TTS only endpoint - returns MP3."""
    v = voice or TTS_VOICE
    communicate = edge_tts.Communicate(text, v, rate=TTS_RATE)
    mp3_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_data += chunk["data"]
    return Response(content=mp3_data, media_type="audio/mpeg")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8090)
