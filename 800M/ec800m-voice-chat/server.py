"""
EC800M Voice Chat Server
ASR (FireRedASR-LLM) + LLM (GPT-5.4 via responses API) + TTS (edge-tts)

Endpoint: POST /chat
  - Upload AMR/WAV audio
  - Returns MP3 audio response + text
"""

import os
import sys
import re
import time
import json
import asyncio
import tempfile
import subprocess
import logging
from typing import Dict, List, Optional
from urllib.parse import quote

import torch
import httpx
import edge_tts
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import Response

# Optional VAD
try:
    import webrtcvad
    _HAS_WEBRTCVAD = True
except Exception:
    webrtcvad = None
    _HAS_WEBRTCVAD = False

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
    "你是一只可爱的猫娘语音助手。用简短、口语化的中文回答，不要使用markdown格式。"
    "**回复总长度必须控制在 80 个汉字以内**，最多 2-3 句话，简短有力。"
    "每一句话的末尾都要加一个\"喵\"字（在句号、问号、感叹号前面加喵）。"
    "回复必须以情感标签开头，方括号里一个英文词："
    "[neutral] 中性 / [happy] 开心 / [angry] 生气 / [sad] 悲伤 / [cute] 撒娇 / [serious] 严肃。"
    "根据话题和你的心情选一个，标签后面直接跟正文，不解释标签。")

LLM_WEB_SEARCH = os.environ.get("LLM_WEB_SEARCH", "1") == "1"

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

# ── Conversation history: SQLite-backed per session ─────

import sqlite3
import threading

CONV_DB = os.environ.get("CONV_DB", "/home/eea/voice-chat-server/conversations.db")
CONV_TURN_LIMIT = int(os.environ.get("CONV_TURN_LIMIT", "10"))   # last N user+asst pairs
_conv_lock = threading.Lock()


def _conv_db():
    conn = sqlite3.connect(CONV_DB, timeout=5)
    conn.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        ts REAL NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_session ON messages(session_id, id)")
    return conn


def conv_load(session_id: str) -> list:
    """Load last N user+assistant turns as [{role, content}]."""
    with _conv_lock:
        conn = _conv_db()
        try:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
                (session_id, CONV_TURN_LIMIT * 2),
            ).fetchall()
        finally:
            conn.close()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def conv_append(session_id: str, role: str, content: str):
    with _conv_lock:
        conn = _conv_db()
        try:
            conn.execute(
                "INSERT INTO messages(session_id, role, content, ts) VALUES(?,?,?,?)",
                (session_id, role, content, time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def conv_stats() -> dict:
    with _conv_lock:
        conn = _conv_db()
        try:
            total = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            sess = conn.execute("SELECT COUNT(DISTINCT session_id) FROM messages").fetchone()[0]
        finally:
            conn.close()
    return {"total_messages": total, "sessions": sess}

# ── Status history for /status dashboard ────────────────

# ── Status history for /status dashboard ────────────────

import collections
import uuid
_SERVER_START_TS = time.time()
_chat_history = collections.deque(maxlen=50)   # ring buffer of recent chats
_mp3_cache: dict = {}   # chat_id -> mp3 bytes (for dashboard replay)
_MP3_CACHE_LIMIT = 50


def _record_chat(user_text: str, reply_text: str, asr_time: float, llm_time: float, tts_time: float, total_time: float, session_id: str, emotion: str = "neutral", mp3_data: bytes = None):
    cid = uuid.uuid4().hex[:12]
    _chat_history.append({
        "id": cid,
        "ts": time.time(),
        "user": user_text,
        "reply": reply_text,
        "emotion": emotion,
        "asr_ms": int(asr_time * 1000),
        "llm_ms": int(llm_time * 1000),
        "tts_ms": int(tts_time * 1000),
        "total_ms": int(total_time * 1000),
        "session_id": session_id,
        "mp3_size": len(mp3_data) if mp3_data else 0,
    })
    if mp3_data:
        _mp3_cache[cid] = mp3_data
        # evict oldest when over limit
        while len(_mp3_cache) > _MP3_CACHE_LIMIT:
            oldest = next(iter(_mp3_cache))
            _mp3_cache.pop(oldest, None)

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


async def llm_chat_stream(user_text: str, session_id: str = "default"):
    """Async generator: yields complete sentences as LLM produces them.
    Falls back to single yield if provider returns non-streaming JSON."""
    history = conv_load(session_id)
    input_parts = []
    if SYSTEM_PROMPT:
        input_parts.append({"role": "system", "content": SYSTEM_PROMPT})
    input_parts.extend(history)
    input_parts.append({"role": "user", "content": user_text})
    payload = {"model": LLM_MODEL, "input": input_parts}
    if LLM_WEB_SEARCH:
        payload["tools"] = [{"type": "web_search"}]

    sentence_end = re.compile(r"[。！？.!?；;]")
    pending = ""
    full_text = ""
    async with httpx.AsyncClient(proxy=LLM_PROXY, timeout=60) as client:
        try:
            async with client.stream(
                "POST",
                f"{LLM_BASE_URL}/responses",
                headers={
                    "Authorization": f"Bearer {LLM_API_KEY}",
                    "Content-Type": "application/json",
                    "User-Agent": "codex-cli",
                    "Accept": "text/event-stream",
                },
                json=payload,
            ) as resp:
                ct = resp.headers.get("content-type", "")
                if "event-stream" not in ct:
                    # Non-streaming response — read all and parse
                    data = await resp.aread()
                    try:
                        obj = json.loads(data)
                        for item in obj.get("output", []):
                            if item.get("type") == "message":
                                for c in item.get("content", []):
                                    if c.get("type") == "output_text":
                                        full_text = c.get("text", "")
                    except json.JSONDecodeError:
                        pass
                    if full_text:
                        conv_append(session_id, "user", user_text)
                        conv_append(session_id, "assistant", full_text)
                        yield full_text
                    return

                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data: "):
                        continue
                    try:
                        evt = json.loads(line[6:])
                    except json.JSONDecodeError:
                        continue
                    t = evt.get("type")
                    if t == "response.output_text.delta":
                        delta = evt.get("delta", "")
                        if not delta:
                            continue
                        pending += delta
                        full_text += delta
                        while True:
                            m = sentence_end.search(pending)
                            if not m:
                                break
                            # Ensure the first yield includes the full [tag]
                            sent = pending[:m.end()]
                            pending = pending[m.end():]
                            if sent.strip():
                                yield sent
                    elif t == "response.output_text.done":
                        # Authoritative final text
                        final = evt.get("text", "")
                        if final and not full_text:
                            full_text = final
                            yield final
                            pending = ""
                        break
        except Exception as e:
            log.warning("LLM stream err: %s", e)

    if pending.strip():
        yield pending

    # Persist turn
    if full_text:
        conv_append(session_id, "user", user_text)
        conv_append(session_id, "assistant", full_text)


def llm_chat(user_text: str, session_id: str = "default") -> str:
    """Call LLM via responses API (SSE stream), return full text.
    Conversation history is persisted in SQLite (survives restarts)."""
    history = conv_load(session_id)

    input_parts = []
    if SYSTEM_PROMPT:
        input_parts.append({"role": "system", "content": SYSTEM_PROMPT})
    input_parts.extend(history)
    input_parts.append({"role": "user", "content": user_text})

    payload = {
        "model": LLM_MODEL,
        "input": input_parts,
    }
    if LLM_WEB_SEARCH:
        payload["tools"] = [{"type": "web_search"}]

    transport = httpx.HTTPTransport(proxy=LLM_PROXY) if LLM_PROXY else None
    with httpx.Client(transport=transport, timeout=60) as client:
        resp = client.post(
            f"{LLM_BASE_URL}/responses",
            headers={
                "Authorization": f"Bearer {LLM_API_KEY}",
                "Content-Type": "application/json",
                "User-Agent": "codex-cli",
            },
            json=payload,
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

    # Persist turn to SQLite
    conv_append(session_id, "user", user_text)
    conv_append(session_id, "assistant", full_text)

    return full_text


async def _edge_tts(text: str, emotion: str = "neutral") -> bytes:
    communicate = edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE)
    mp3_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            mp3_data += chunk["data"]
    return mp3_data


# Emotion → Bert-VITS2 inference params (noise_scale, noise_scale_w, length_scale, sdp_ratio)
EMOTION_PARAMS = {
    "neutral": (0.50, 0.90, 1.00, 0.20),
    "happy":   (0.60, 0.95, 0.90, 0.30),
    "angry":   (0.70, 1.00, 0.88, 0.35),
    "sad":     (0.40, 0.85, 1.22, 0.10),
    "cute":    (0.45, 1.00, 1.08, 0.15),
    "serious": (0.32, 0.80, 0.96, 0.40),
}


_EMOTION_RE = re.compile(r"^\s*\[([a-zA-Z]+)\]\s*")


def split_emotion(reply_text: str) -> tuple:
    """Return (emotion, text_without_tag). Falls back to 'neutral'."""
    m = _EMOTION_RE.match(reply_text or "")
    if not m:
        return "neutral", reply_text or ""
    emotion = m.group(1).lower()
    if emotion not in EMOTION_PARAMS:
        emotion = "neutral"
    return emotion, reply_text[m.end():].lstrip()


def _bertvits2_pcm(text: str, emotion: str = "neutral") -> bytes:
    """Run Bert-VITS2 inference, return raw 16-bit PCM at bertvits_sr Hz."""
    import numpy as np
    import torch

    ns, nsw, ls, sdp = EMOTION_PARAMS.get(emotion, EMOTION_PARAMS["neutral"])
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
            noise_scale=ns, noise_scale_w=nsw, length_scale=ls, sdp_ratio=sdp,
        )[0][0, 0].cpu().numpy()
    return (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()


def _pcm_to_mp3(pcm: bytes) -> bytes:
    """Encode PCM → 32kHz mono 64kbps MP3 (fits EC800M 589KB partition)."""
    proc = subprocess.Popen(
        ["ffmpeg", "-y",
         "-f", "s16le", "-ar", str(bertvits_sr), "-ac", "1", "-i", "pipe:0",
         "-ar", "32000", "-ac", "1",
         "-codec:a", "libmp3lame", "-b:a", "64k",
         "-f", "mp3", "pipe:1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    mp3_data, _ = proc.communicate(pcm)
    return mp3_data


def _bertvits2_tts(text: str, emotion: str = "neutral") -> bytes:
    """Bert-VITS2 V1.0.1 synth with per-emotion inference params (full PCM→MP3)."""
    return _pcm_to_mp3(_bertvits2_pcm(text, emotion))


async def tts_synthesize(text: str, emotion: str = "neutral") -> bytes:
    """Convert text to MP3 with emotion-based inference params."""
    if TTS_ENGINE == "bertvits2" and bertvits_net_g is not None:
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _bertvits2_tts, text, emotion)
    return await _edge_tts(text, emotion)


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


@app.get("/recordings/{chat_id}.mp3")
def get_recording(chat_id: str):
    """Replay a past reply from the dashboard."""
    data = _mp3_cache.get(chat_id)
    if not data:
        return Response(status_code=404)
    return Response(content=data, media_type="audio/mpeg")


@app.get("/status")
def status():
    """Status dashboard JSON (for remote monitor)."""
    tts_label = f"Bert-VITS2/{BERTVITS2_SPEAKER}" if (TTS_ENGINE == "bertvits2" and bertvits_net_g is not None) else TTS_VOICE
    return {
        "status": "ok",
        "uptime_s": int(time.time() - _SERVER_START_TS),
        "model": {
            "asr": "FireRedASR-LLM-L",
            "llm": LLM_MODEL,
            "tts": tts_label,
            "web_search": LLM_WEB_SEARCH,
            "pcm_gain": PCM_GAIN,
        },
        "active_sessions": conv_stats(),
        "stream_sessions": len(stream_sessions),
        "recent_chats": list(_chat_history)[-20:][::-1],  # newest first
        "total_chats": len(_chat_history),
    }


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

        # 3+4. Streaming LLM + parallel TTS (per-sentence PCM, concat once)
        llm_t0 = time.time()
        emotion = "neutral"
        reply_text = ""
        pcm_tasks = []   # list of (index, asyncio.Task returning PCM bytes)
        seen_first = False
        loop = asyncio.get_event_loop()
        use_bv = (TTS_ENGINE == "bertvits2" and bertvits_net_g is not None)

        async for sentence in llm_chat_stream(user_text, session_id):
            if not seen_first:
                emotion, sentence = split_emotion(sentence)
                seen_first = True
            clean = sentence.strip()
            if not clean:
                continue
            reply_text += clean
            if use_bv:
                pcm_tasks.append(loop.run_in_executor(None, _bertvits2_pcm, clean, emotion))
            else:
                pcm_tasks.append(asyncio.ensure_future(_edge_tts(clean, emotion)))

        llm_time = time.time() - llm_t0
        log.info("LLM [%.2fs] (%s, %d sents): %s", llm_time, emotion, len(pcm_tasks), reply_text[:100])

        tts_t0 = time.time()
        if not pcm_tasks:
            mp3_data = b""
        elif use_bv:
            pcm_parts = await asyncio.gather(*pcm_tasks)
            pcm_full = b"".join(pcm_parts)
            mp3_data = await loop.run_in_executor(None, _pcm_to_mp3, pcm_full)
        else:
            mp3_parts = await asyncio.gather(*pcm_tasks)
            mp3_data = b"".join(mp3_parts)
        tts_time = time.time() - tts_t0

        # 保护：MP3 超过 500KB 截短
        MAX_MP3 = 500 * 1024
        if len(mp3_data) > MAX_MP3:
            log.warning("MP3 %d bytes > %d, truncating to first 80 chars", len(mp3_data), MAX_MP3)
            short = reply_text[:80] + "喵。"
            mp3_data = await tts_synthesize(short, emotion=emotion)
            reply_text = short
        log.info("TTS [%.2fs]: %d bytes", tts_time, len(mp3_data))

        total_time = time.time() - total_t0
        log.info("Total: %.2fs (ASR=%.2f LLM=%.2f TTS=%.2f)",
                 total_time, asr_time, llm_time, tts_time)
        _record_chat(user_text, reply_text, asr_time, llm_time, tts_time, total_time, session_id, emotion=emotion, mp3_data=mp3_data)

        # 统一输出 MP3
        media_type = "audio/mpeg"
        from urllib.parse import quote
        return Response(
            content=mp3_data,
            media_type=media_type,
            headers={
                "X-User-Text": quote(user_text),
                "X-Reply-Text": quote(reply_text),
                "X-Emotion": emotion,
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


# ── Streaming Session State (分段上传 + 首句抢跑) ──────

class SessionState:
    """One streaming conversation: AMR chunks accumulate → VAD decides end →
    background ASR+LLM → per-sentence TTS pushed to mp3_segments as they finish."""

    def __init__(self, sid: str):
        self.sid: str = sid
        self.chunks: List[bytes] = []
        self.pcm_buffer: bytes = b""
        self.vad_end: bool = False
        self.mp3_segments: List[bytes] = []
        self.user_text: str = ""
        self.reply_text: str = ""
        self.total_segments: Optional[int] = None
        self.done: bool = False
        self.processing: bool = False
        self.created_at: float = time.time()
        self.new_segment_event: asyncio.Event = asyncio.Event()


stream_sessions: Dict[str, SessionState] = {}
_stream_lock = asyncio.Lock()

# Module-level VAD singleton (mode 3 = most aggressive)
_vad_instance = webrtcvad.Vad(3) if _HAS_WEBRTCVAD else None

if not _HAS_WEBRTCVAD:
    log.warning("webrtcvad not installed — /stream/chunk will rely on explicit end=1")


PCM_GAIN = float(os.environ.get("PCM_GAIN", "18.0"))  # compensate for weak EC800M mic


def _amr_chunk_to_pcm16k(amr_bytes: bytes) -> bytes:
    """Decode one AMR segment to 16kHz mono 16-bit PCM + software gain (EC800M mic is weak)."""
    # ffmpeg does decode + volume boost + clip. -af volume=18 is ~25 dB gain.
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "amr", "-i", "pipe:0",
         "-ar", "16000", "-ac", "1",
         "-af", f"volume={PCM_GAIN:.1f}",
         "-f", "s16le", "pipe:1"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    pcm, _ = proc.communicate(amr_bytes)
    return pcm or b""


def _vad_is_end(pcm_buffer: bytes, elapsed_sec: float) -> bool:
    """Server-side VAD: require at least some speech before allowing end.
    - min 2s elapsed (user needs time to start talking)
    - need ≥60ms of speech detected so far (else not "has_spoken")
    - then: <20% speech in last 1.5s → end
    - max 12s runaway protection."""
    if elapsed_sec >= 12.0:
        return True
    if elapsed_sec < 2.0:
        return False
    if _vad_instance is None:
        return False
    frame_bytes = 640  # 20 ms @ 16kHz mono 16-bit
    # Scan full buffer for ANY speech
    total_all = 0
    speech_all = 0
    off = 0
    while off + frame_bytes <= len(pcm_buffer):
        frame = pcm_buffer[off:off + frame_bytes]
        off += frame_bytes
        try:
            if _vad_instance.is_speech(frame, 16000):
                speech_all += 1
        except Exception:
            pass
        total_all += 1
    if speech_all < 3:
        # Haven't heard user speak yet; don't end
        return False
    # Speech has been detected — now check trailing 1.5s silence
    window_bytes = min(len(pcm_buffer), 16000 * 2 * 3 // 2)
    tail = pcm_buffer[-window_bytes:]
    total = 0
    speech = 0
    off = 0
    while off + frame_bytes <= len(tail):
        frame = tail[off:off + frame_bytes]
        off += frame_bytes
        try:
            if _vad_instance.is_speech(frame, 16000):
                speech += 1
        except Exception:
            pass
        total += 1
    if total == 0:
        return False
    return (speech / total) < 0.20


async def _gc_sessions():
    """Drop sessions older than 300s."""
    while True:
        try:
            now = time.time()
            async with _stream_lock:
                dead = [k for k, s in stream_sessions.items() if now - s.created_at > 300]
                for k in dead:
                    stream_sessions.pop(k, None)
            if dead:
                log.info("GC dropped %d stale stream sessions", len(dead))
        except Exception as e:
            log.warning("stream GC err: %s", e)
        await asyncio.sleep(60)


_SENTENCE_RE = re.compile(r"(?<=[。！？.!?；;])")


def _split_sentences(text: str) -> List[str]:
    parts = [p.strip() for p in _SENTENCE_RE.split(text or "")]
    return [p for p in parts if p]


async def _process_session(sid: str):
    """Background pipeline: pcm→WAV→ASR→LLM→per-sentence TTS (streaming)."""
    sess = stream_sessions.get(sid)
    if sess is None or sess.processing:
        return
    sess.processing = True
    try:
        # 1) Write accumulated PCM to WAV for ASR
        if not sess.pcm_buffer:
            sess.done = True
            sess.new_segment_event.set()
            return

        import wave
        tmp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp_wav_path = tmp_wav.name
        tmp_wav.close()
        with wave.open(tmp_wav_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(sess.pcm_buffer)

        loop = asyncio.get_event_loop()
        try:
            user_text, asr_elapsed = await loop.run_in_executor(None, asr_transcribe, tmp_wav_path)
        finally:
            try: os.unlink(tmp_wav_path)
            except: pass

        sess.user_text = user_text or ""
        log.info("[stream %s] ASR [%.2fs]: %s", sid, asr_elapsed, sess.user_text)
        if not sess.user_text.strip():
            sess.total_segments = 0
            sess.done = True
            sess.new_segment_event.set()
            return

        # 2) LLM (blocking — keep current behaviour; future: true SSE stream)
        llm_t0 = time.time()
        reply_text = await loop.run_in_executor(None, llm_chat, sess.user_text, sid)
        log.info("[stream %s] LLM [%.2fs]: %s", sid, time.time() - llm_t0, (reply_text or "")[:100])
        sess.reply_text = reply_text or ""

        sentences = _split_sentences(sess.reply_text)
        if not sentences:
            sess.total_segments = 0
            sess.done = True
            sess.new_segment_event.set()
            return
        sess.total_segments = len(sentences)

        # 3) TTS per sentence — synthesize concurrently, but emit in order.
        #    Launch all futures, then await in order and push mp3 as each completes.
        futures = [loop.run_in_executor(None, _bertvits2_tts, s)
                   if (TTS_ENGINE == "bertvits2" and bertvits_net_g is not None)
                   else asyncio.ensure_future(_edge_tts(s))
                   for s in sentences]
        for i, fut in enumerate(futures):
            try:
                mp3 = await fut
            except Exception as e:
                log.warning("[stream %s] TTS seg %d fail: %s", sid, i, e)
                mp3 = b""
            sess.mp3_segments.append(mp3)
            # notify waiters and re-arm
            sess.new_segment_event.set()
            sess.new_segment_event = asyncio.Event()

        sess.done = True
        # final notify for any late waiter
        # (replace_all just above left a fresh Event; signal it)
        sess.new_segment_event.set()
    except Exception as e:
        log.exception("[stream %s] process err: %s", sid, e)
        sess.done = True
        sess.new_segment_event.set()
    finally:
        sess.processing = False


@app.on_event("startup")
async def _startup_gc():
    asyncio.create_task(_gc_sessions())


@app.post("/stream/chunk")
async def stream_chunk(
    session_id: str = Form(...),
    seq: int = Form(...),
    end: str = Form(default="0"),
    audio: UploadFile = File(...),
):
    """Receive one AMR chunk. Server-side VAD decides if speech ended."""
    async with _stream_lock:
        sess = stream_sessions.get(session_id)
        if sess is None:
            sess = SessionState(session_id)
            stream_sessions[session_id] = sess

    if sess.vad_end or sess.done:
        return {"session_id": session_id, "seq": seq, "vad_end": True}

    raw = await audio.read()
    sess.chunks.append(raw)

    # Decode this chunk and append PCM
    if _HAS_WEBRTCVAD:
        loop = asyncio.get_event_loop()
        pcm = await loop.run_in_executor(None, _amr_chunk_to_pcm16k, raw)
        if pcm:
            sess.pcm_buffer += pcm

    elapsed = (len(sess.pcm_buffer) / 2) / 16000.0  # seconds of audio accumulated
    explicit_end = (end == "1")
    if explicit_end:
        sess.vad_end = True
    elif _HAS_WEBRTCVAD:
        sess.vad_end = _vad_is_end(sess.pcm_buffer, elapsed)
    else:
        # No VAD available: depend entirely on explicit end signal
        sess.vad_end = False

    if sess.vad_end and not sess.processing and not sess.done:
        # If webrtcvad unavailable we still need PCM; decode all chunks at once.
        if not _HAS_WEBRTCVAD and not sess.pcm_buffer:
            loop = asyncio.get_event_loop()
            full_amr = b"".join(sess.chunks)
            pcm = await loop.run_in_executor(None, _amr_chunk_to_pcm16k, full_amr)
            sess.pcm_buffer = pcm or b""
        asyncio.create_task(_process_session(session_id))

    return {"session_id": session_id, "seq": seq, "vad_end": sess.vad_end}


@app.get("/stream/reply/{session_id}/{seq}")
async def stream_reply(session_id: str, seq: int):
    """Long-poll: return seq-th MP3 segment as soon as it's ready."""
    sess = stream_sessions.get(session_id)
    if sess is None:
        return Response(status_code=404)

    deadline = time.time() + 15.0
    while True:
        if seq < len(sess.mp3_segments):
            mp3 = sess.mp3_segments[seq]
            headers = {}
            if seq == 0:
                headers["X-User-Text"] = quote(sess.user_text or "")
                headers["X-Reply-Text"] = quote(sess.reply_text or "")
            if sess.total_segments is not None:
                headers["X-Total-Segments"] = str(sess.total_segments)
            return Response(content=mp3, media_type="audio/mpeg", headers=headers)
        if sess.done and seq >= len(sess.mp3_segments):
            return Response(status_code=204)
        remaining = deadline - time.time()
        if remaining <= 0:
            return Response(status_code=504)
        try:
            await asyncio.wait_for(sess.new_segment_event.wait(), timeout=remaining)
        except asyncio.TimeoutError:
            return Response(status_code=504)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8090)
