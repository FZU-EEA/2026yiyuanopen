"""
EC800M-CNLE 语音对话客户端 (QuecPython)

使用：
  import ec800m_client as c
  c.chat(5)          # 录 5 秒对话一次
  c.app()            # 按键模式：按住说话，松开发送

部署：push to /usr/ec800m_client.py
"""

import utime
import audio
import request
import ujson
from machine import Pin, ExtInt


# ── 配置 ─────────────────────────────────────

SERVER_URL = "https://www.u25204.nyat.app:33879"
SESSION_ID = "ec800m_01"

REC_NAME = "rec.amr"
REPLY_FILE_WRITE = "/usr/reply.mp3"     # open() 写入路径
REPLY_FILE_PLAY = "U:/reply.mp3"        # audio.play() 播放路径

AUDIO_CHANNEL = 0         # 0=听筒(接到PA再接喇叭)
VOLUME = 7                # 0-11, 7 适中
PA_PIN = Pin.GPIO33       # 板子 PA 功放 GPIO
TALK_KEY_GPIO = ExtInt.GPIO27      # 板上按键 GPIO


# ── URL 解码（QuecPython 没有 urllib）─────────

def _url_decode(s):
    if not s:
        return ""
    if isinstance(s, bytes):
        s = s.decode("utf-8", "ignore")
    # %XX -> bytes, then utf-8 decode
    out = bytearray()
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "%" and i + 2 < n:
            try:
                out.append(int(s[i+1:i+3], 16))
                i += 3
                continue
            except:
                pass
        if c == "+":
            out.append(0x20)
        else:
            out.extend(c.encode("utf-8"))
        i += 1
    return bytes(out).decode("utf-8", "ignore")


# ── 全局硬件 ──────────────────────────────────

_pa = None
_aud = None
_rec = None
_play_done = [False]


def _audio_cb(event):
    if event == 7:
        _play_done[0] = True


def _blog(msg):
    try:
        f = open("/usr/boot.log", "a")
        f.write("[C] " + str(msg) + "\n")
        f.close()
    except:
        pass


def init_hw():
    """初始化音频硬件（PA、Audio、Record）"""
    global _pa, _aud, _rec
    _blog("init_hw: start")
    if _pa is None:
        _blog("init_hw: create PA")
        _pa = Pin(PA_PIN, Pin.OUT, Pin.PULL_PU, 1)
    _blog("init_hw: PA done")
    if _aud is None:
        _blog("init_hw: create Audio")
        _aud = audio.Audio(AUDIO_CHANNEL)
        _blog("init_hw: setVolume")
        _aud.setVolume(VOLUME)
        _blog("init_hw: setCallback")
        _aud.setCallback(_audio_cb)
    if _rec is None:
        _blog("init_hw: create Record")
        _rec = audio.Record(AUDIO_CHANNEL)
        try:
            _rec.gain_set(4, 12)   # codec_gain max=4, dsp_gain max=12
            _blog("init_hw: mic gain=(4,12)")
        except Exception as e:
            _blog("init_hw: gain_set err: " + str(e))
    _blog("init_hw: done")


# ── 录音读取 ─────────────────────────────────

def read_recording():
    """读取录音文件（QuecPython 需要用 getData 分块读）"""
    size = _rec.getSize(REC_NAME)
    if size <= 0:
        return b""
    data = b""
    offset = 0
    chunk = 8192
    while offset < size:
        n = min(chunk, size - offset)
        part = _rec.getData(REC_NAME, offset, n)
        if isinstance(part, int):
            print("[AUDIO] getData err:", part)
            break
        data += bytes(part)
        offset += n
    return data


# ── HTTP 上传（手写 usocket+ussl，绕开 QPY request 模块污染 bug） ──

def _parse_url(url):
    """Split https://host:port/path → (host, port, path)"""
    assert url.startswith("https://"), "only https supported"
    rest = url[8:]
    slash = rest.find("/")
    if slash < 0:
        host_port, path = rest, "/"
    else:
        host_port, path = rest[:slash], rest[slash:]
    if ":" in host_port:
        host, port = host_port.rsplit(":", 1)
        port = int(port)
    else:
        host, port = host_port, 443
    return host, port, path


def _safe_read(ss, n):
    """Read up to n bytes; swallow OSError on connection close (QPY ussl raises on close)."""
    try:
        return ss.read(n) or b""
    except OSError:
        return b""
    except Exception:
        return b""


def _https_post_raw(url, body, extra_headers, body_sink, timeout=45):
    """Manual HTTPS POST bypassing QPY request module.
    body_sink: callable(bytes) to receive body (streaming to file).
    Returns (status_code, headers_dict) on success, raises on network error.
    """
    import usocket
    import ussl
    host, port, path = _parse_url(url)

    _blog("[RAW] resolve " + host + ":" + str(port))
    addr = usocket.getaddrinfo(host, port)[0][-1]
    _blog("[RAW] addr=" + str(addr))
    sock = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect(addr)
    _blog("[RAW] tcp connected")
    try:
        ss = ussl.wrap_socket(sock, server_hostname=host)
        _blog("[RAW] tls w/ SNI ok")
    except Exception as e:
        _blog("[RAW] SNI fail: " + type(e).__name__ + " " + str(e))
        try: sock.close()
        except: pass
        sock = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(addr)
        ss = ussl.wrap_socket(sock)
        _blog("[RAW] tls no-SNI ok")

    try:
        # Build + send request head
        head = ("POST " + path + " HTTP/1.1\r\n"
                "Host: " + host + "\r\n"
                "Content-Length: " + str(len(body)) + "\r\n"
                "Connection: close\r\n")
        for k, v in extra_headers.items():
            head += k + ": " + v + "\r\n"
        head += "\r\n"
        ss.write(head.encode())
        _blog("[RAW] head sent " + str(len(head)))

        # Send body in 4KB chunks
        off = 0
        while off < len(body):
            n = min(4096, len(body) - off)
            ss.write(body[off:off + n])
            off += n
        _blog("[RAW] body sent " + str(off))

        # Read until end-of-headers marker in a single accumulating buffer
        buf = b""
        sep = b"\r\n\r\n"
        while sep not in buf:
            chunk = _safe_read(ss, 2048)
            if not chunk:
                break
            buf += chunk
        idx = buf.find(sep)
        if idx < 0:
            _blog("[RAW] no header terminator, got " + str(len(buf)) + "B")
            raise OSError("incomplete headers")
        header_block = buf[:idx]
        body_start = buf[idx + len(sep):]

        # Parse status + headers
        header_lines = header_block.decode("ascii", "ignore").split("\r\n")
        status_line = header_lines[0] if header_lines else ""
        parts = status_line.split(" ", 2)
        status_code = int(parts[1]) if len(parts) >= 2 else 0

        headers = {}
        for line in header_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        _blog("[RAW] headers parsed, body_start=" + str(len(body_start)))

        # Body: use content-length (server always sets it via FastAPI Response)
        total = 0
        cl = headers.get("content-length")
        if body_start:
            body_sink(body_start)
            total += len(body_start)
        if cl is not None:
            want = int(cl)
            while total < want:
                chunk = _safe_read(ss, min(4096, want - total))
                if not chunk:
                    break
                body_sink(chunk)
                total += len(chunk)
        else:
            # Fallback: read to EOF
            while True:
                chunk = _safe_read(ss, 4096)
                if not chunk:
                    break
                body_sink(chunk)
                total += len(chunk)

        headers["_body_bytes"] = str(total)
        return status_code, headers
    finally:
        try: ss.close()
        except: pass
        try: sock.close()
        except: pass


def upload_chat(audio_data):
    """上传录音到 /chat，返回 ((user_said, reply, mp3_bytes), True) 或 (err, False)"""
    import uos
    boundary = "----EC800M-BND"

    body = b""
    body += ("--" + boundary + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="audio"; filename="r.amr"\r\n'
    body += b"Content-Type: audio/amr\r\n\r\n"
    body += audio_data
    body += b"\r\n"
    body += ("--" + boundary + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="session_id"\r\n\r\n'
    body += SESSION_ID.encode() + b"\r\n"
    body += ("--" + boundary + "--\r\n").encode()

    _blog("[UP] body=" + str(len(body)) + " bytes (raw https)")

    # Pre-clean stale reply.mp3 to avoid partition full
    try: uos.remove(REPLY_FILE_WRITE)
    except: pass

    # Open output file as streaming sink
    out_f = [None]
    try:
        out_f[0] = open(REPLY_FILE_WRITE, "wb")
    except Exception as e:
        return "打开 reply.mp3 失败: " + str(e), False

    def sink(chunk):
        try:
            out_f[0].write(chunk)
        except: pass

    try:
        status, headers = _https_post_raw(
            SERVER_URL + "/chat",
            body,
            {"Content-Type": "multipart/form-data; boundary=" + boundary},
            sink,
            timeout=45,
        )
    except Exception as e:
        try: out_f[0].close()
        except: pass
        try: uos.remove(REPLY_FILE_WRITE)
        except: pass
        _blog("[UP] raw err: " + type(e).__name__ + " " + str(e))
        return "网络失败(" + type(e).__name__ + "): " + str(e), False

    try: out_f[0].close()
    except: pass

    _blog("[UP] done status=" + str(status) + " body=" + headers.get("_body_bytes", "?"))

    if status != 200:
        try: uos.remove(REPLY_FILE_WRITE)
        except: pass
        return "HTTP " + str(status), False

    ct = headers.get("content-type", "")
    if "audio/" in ct:
        total = int(headers.get("_body_bytes", "0"))
        reply = headers.get("x-reply-text", "(无文本)")
        user_said = headers.get("x-user-text", "")
        return (user_said, reply, total), True

    # JSON error response - read from file
    try:
        f = open(REPLY_FILE_WRITE, "rb")
        c = f.read()
        f.close()
        uos.remove(REPLY_FILE_WRITE)
        d = ujson.loads(c)
        return d.get("error", "unknown"), False
    except:
        return "解析响应失败", False


_interrupted = [False]


def play_reply(_unused=None, abortable=True):
    """播放 MP3，按下按键可打断；完成或被打断后都删文件"""
    import uos
    _play_done[0] = False
    _interrupted[0] = False
    r = _aud.play(0, 1, REPLY_FILE_PLAY)
    if r not in (0, 1):
        _blog("[AUDIO] play failed ret=" + str(r))
        try: uos.remove(REPLY_FILE_WRITE)
        except: pass
        return False

    key_pin = None
    if abortable:
        try:
            key_pin = Pin(Pin.GPIO27, Pin.IN, Pin.PULL_PU)
        except:
            pass

    t0 = utime.ticks_ms()
    # Arm interrupt after 500ms so the button release from last press doesn't trigger
    arm_at = utime.ticks_add(t0, 500)
    armed = False
    while not _play_done[0]:
        utime.sleep_ms(30)
        now = utime.ticks_ms()
        if not armed and utime.ticks_diff(now, arm_at) >= 0:
            # Wait for release before arming (make sure button is up before we watch for press)
            try:
                if key_pin is None or key_pin.read() == 1:
                    armed = True
                    _blog("[AUDIO] interrupt armed")
            except:
                armed = True
        if armed and key_pin is not None:
            try:
                if key_pin.read() == 0:
                    _blog("[AUDIO] INTERRUPTED by key")
                    _interrupted[0] = True
                    _aud.stop()
                    break
            except:
                pass
        if utime.ticks_diff(now, t0) > 90000:
            _blog("[AUDIO] play timeout")
            _aud.stop()
            break
    try:
        uos.remove(REPLY_FILE_WRITE)
    except:
        pass
    return True


# ── 一次对话：录 N 秒 → 上传 → 播放 ───────────────

def chat(duration=5):
    """执行一次完整对话：录音 duration 秒 → ASR+LLM+TTS → 播放"""
    init_hw()

    print("[CHAT] 录音", duration, "秒，请说话...")
    r = _rec.start(REC_NAME, duration)
    if r != 0:
        print("[CHAT] 录音启动失败:", r)
        return
    utime.sleep(duration + 1)

    data = read_recording()
    print("[CHAT] 录音", len(data), "字节")
    if len(data) < 300:
        print("[CHAT] 录音太短，放弃")
        return

    print("[CHAT] 上传中...")
    t0 = utime.ticks_ms()
    result, ok = upload_chat(data)
    dt = utime.ticks_diff(utime.ticks_ms(), t0)
    print("[CHAT] 服务器响应:", dt, "ms")

    if not ok:
        print("[CHAT] 失败:", result)
        return

    user_said, reply, mp3_size = result
    user_said = _url_decode(user_said)
    reply = _url_decode(reply)
    print("[CHAT] 用户:", user_said)
    print("[CHAT] AI  :", reply)
    print("[CHAT] 播放...")
    play_reply()
    print("[CHAT] 完成")


# ── 按键模式 ──────────────────────────────────

_state = {"recording": False, "busy": False}


def _on_key(args):
    global _state
    _blog("KEY event: " + str(args))
    # 懒加载音频硬件
    init_hw()
    level = args[1]
    if level == 0:
        if _state["busy"]:
            _blog("KEY busy, skip")
            return
        print("[KEY] >>> 录音中...")
        _aud.stop()
        _rec.start(REC_NAME, 15)
        _state["recording"] = True
    else:
        if not _state["recording"]:
            return
        _state["recording"] = False
        _state["busy"] = True
        print("[KEY] <<< 录音结束")
        _rec.stop()
        utime.sleep_ms(200)

        data = read_recording()
        if len(data) < 500:
            print("[KEY] 录音太短")
            _state["busy"] = False
            return

        print("[KEY] 上传", len(data), "字节...")
        result, ok = upload_chat(data)
        if ok:
            user, reply, mp3_size = result
            print("[KEY] AI:", reply[:80])
            play_reply()
        else:
            print("[KEY] 错误:", result)
        _state["busy"] = False


_KEY_HANDLE = None


def _single_press_chat():
    """按键触发：分段录音 + 本地 VAD（AMR 大小法）
    - 每秒录一小段 AMR，算 bytes/sec
    - 高能量 = 有说话；连续 2 段低能量 = 说完了，停止
    - 最多 12 秒（防超时）"""
    _blog("[PRESS] start chat (VAD mode)")
    init_hw()
    _blog("[PRESS] audio inited")

    _aud.stop()
    all_data = b""
    silence_count = 0
    SPEECH_THRESHOLD = 800   # AMR 1 秒 > 800 字节 = 有声音（静音 AMR 约 400-500）
    MAX_SILENCE = 2          # 连续 2 秒静音即停
    MAX_SEGMENTS = 12        # 最多 12 秒
    has_spoken = False

    for i in range(MAX_SEGMENTS):
        seg_name = "seg.amr"
        r = _rec.start(seg_name, 1)   # 录 1 秒
        if r != 0:
            _blog("[VAD] rec.start err=" + str(r))
            break
        utime.sleep_ms(1100)
        size = _rec.getSize(seg_name)
        # 读取数据
        seg = b""
        offset = 0
        while offset < size:
            n = min(2048, size - offset)
            part = _rec.getData(seg_name, offset, n)
            if isinstance(part, int):
                break
            seg += bytes(part)
            offset += n
        all_data += seg

        if size > SPEECH_THRESHOLD:
            has_spoken = True
            silence_count = 0
            _blog("[VAD] seg " + str(i) + " sz=" + str(size) + " SPEECH")
        else:
            silence_count += 1
            _blog("[VAD] seg " + str(i) + " sz=" + str(size) + " silence=" + str(silence_count))
            if has_spoken and silence_count >= MAX_SILENCE:
                _blog("[VAD] speech ended, stop")
                break

    _blog("[PRESS] recorded " + str(len(all_data)) + " bytes total")
    if not has_spoken or len(all_data) < 500:
        _blog("[PRESS] no speech, skip")
        return
    data = all_data

    # 上传前先做个 GET 热身，确保 HTTPS/网络 ready
    try:
        import request as _req
        _r = _req.get(SERVER_URL + "/health")
        _blog("[PRESS] warmup GET status=" + str(_r.status_code))
    except Exception as _e:
        _blog("[PRESS] warmup fail: " + type(_e).__name__ + " | " + str(_e))

    _blog("[PRESS] uploading...")
    result, ok = upload_chat(data)
    if ok:
        user_said, reply, mp3_size = result
        _blog("[PRESS] user: " + _url_decode(user_said))
        _blog("[PRESS] ai: " + _url_decode(reply)[:80])
        _blog("[PRESS] mp3 bytes=" + str(mp3_size) + ", playing")
        play_reply()
        _blog("[PRESS] done")
    else:
        _blog("[PRESS] error: " + str(result))


_press_event = [False]


def _on_press(args):
    """ExtInt 回调：只设置标志位，不做阻塞操作"""
    _blog("[ISR] press detected: " + str(args))
    _press_event[0] = True


def app():
    """按键模式：ExtInt 设置标志 + 主循环处理"""
    _blog("app: enter (ExtInt + main loop handler)")
    global _KEY_HANDLE
    _KEY_HANDLE = ExtInt(
        TALK_KEY_GPIO, ExtInt.IRQ_FALLING, ExtInt.PULL_PU, _on_press, 100,
    )
    _KEY_HANDLE.enable()
    _blog("app: ExtInt enabled (falling edge)")
    print("[APP] 语音助手就绪，按一下按键，录 7 秒，自动回答")

    heartbeat = 0
    while True:
        if _press_event[0]:
            _press_event[0] = False
            try:
                _single_press_chat()
            except Exception as e:
                _blog("chat error: " + str(e))
        utime.sleep_ms(100)
        heartbeat += 1
        if heartbeat % 600 == 0:
            _blog("app: heartbeat " + str(heartbeat // 600) + "m")


# ── 流式模式：分段上传 + 服务端 VAD + 首句抢跑 ───────────

_BOUNDARY_STREAM = "----EC800M-STR"


def _post_chunk(sid, seq, end_flag, amr_bytes):
    """POST 一段 AMR 到 /stream/chunk，返回 (vad_end_bool, ok_bool)"""
    body = b""
    body += ("--" + _BOUNDARY_STREAM + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="session_id"\r\n\r\n'
    body += sid.encode() + b"\r\n"
    body += ("--" + _BOUNDARY_STREAM + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="seq"\r\n\r\n'
    body += str(seq).encode() + b"\r\n"
    body += ("--" + _BOUNDARY_STREAM + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="end"\r\n\r\n'
    body += end_flag.encode() + b"\r\n"
    body += ("--" + _BOUNDARY_STREAM + "\r\n").encode()
    body += b'Content-Disposition: form-data; name="audio"; filename="c.amr"\r\n'
    body += b"Content-Type: audio/amr\r\n\r\n"
    body += amr_bytes
    body += b"\r\n"
    body += ("--" + _BOUNDARY_STREAM + "--\r\n").encode()

    try:
        resp = request.post(
            SERVER_URL + "/stream/chunk",
            data=body,
            headers={"Content-Type": "multipart/form-data; boundary=" + _BOUNDARY_STREAM},
        )
    except Exception as e:
        _blog("[STR] post chunk err: " + type(e).__name__ + " | " + str(e))
        return False, False

    if resp.status_code != 200:
        _blog("[STR] chunk status=" + str(resp.status_code))
        return False, False

    buf = b""
    try:
        for ch in resp.content:
            buf += ch
    except Exception as e:
        _blog("[STR] chunk read err: " + str(e))
        return False, False

    try:
        d = ujson.loads(buf)
        return bool(d.get("vad_end", False)), True
    except Exception as e:
        _blog("[STR] chunk json err: " + str(e))
        return False, False


def _get_reply(sid, seq):
    """GET /stream/reply/{sid}/{seq}
    返回 (ok, user_said, reply_text, mp3_bytes_written)
      - ok=False 表示 204/404，停止循环
      - ok=True 表示 mp3 已写到 REPLY_FILE_WRITE
    """
    url = SERVER_URL + "/stream/reply/" + sid + "/" + str(seq)
    for attempt in range(3):
        try:
            resp = request.get(url)
        except Exception as e:
            _blog("[STR] get reply err: " + type(e).__name__ + " | " + str(e))
            return False, "", "", 0

        sc = resp.status_code
        if sc == 204 or sc == 404:
            return False, "", "", 0
        if sc == 504:
            _blog("[STR] reply 504 retry " + str(attempt))
            continue
        if sc != 200:
            _blog("[STR] reply status=" + str(sc))
            return False, "", "", 0

        user_said = resp.headers.get("X-User-Text", "") if seq == 0 else ""
        reply = resp.headers.get("X-Reply-Text", "") if seq == 0 else ""
        try:
            f = open(REPLY_FILE_WRITE, "wb")
            total = 0
            for chunk_data in resp.content:
                total += f.write(chunk_data)
            f.close()
        except Exception as e:
            _blog("[STR] reply write err: " + str(e))
            return False, "", "", 0
        return True, user_said, reply, total

    return False, "", "", 0


def _stream_chat():
    """一次完整对话：预热 → 分段录传 → 流式播放"""
    _blog("[STR] start")
    init_hw()
    _aud.stop()
    sid = "ec800m_" + str(utime.ticks_ms())

    # HTTPS 预热（只做一次；即便失败也继续）
    try:
        _wr = request.get(SERVER_URL + "/health")
        _blog("[STR] warmup status=" + str(_wr.status_code))
    except Exception as _e:
        _blog("[STR] warmup fail: " + type(_e).__name__)

    # 分段录传：每秒一段 AMR，最多 12 秒；由服务端 VAD 决定结束
    SEG_NAME = "seg.amr"
    vad_end = False
    total_size = 0
    for seq in range(12):
        r = _rec.start(SEG_NAME, 1)
        if r != 0:
            _blog("[STR] rec.start err=" + str(r))
            break
        utime.sleep_ms(1100)
        size = _rec.getSize(SEG_NAME)
        if size <= 0:
            continue
        seg = b""
        offset = 0
        while offset < size:
            n = min(2048, size - offset)
            part = _rec.getData(SEG_NAME, offset, n)
            if isinstance(part, int):
                break
            seg += bytes(part)
            offset += n
        total_size += size
        end_flag = "1" if seq == 11 else "0"
        vad_end, ok = _post_chunk(sid, seq, end_flag, seg)
        if not ok:
            _blog("[STR] chunk upload failed, abort")
            return
        _blog("[STR] seq=" + str(seq) + " sz=" + str(size) + " vad_end=" + str(vad_end))
        if vad_end:
            break

    if not vad_end:
        try:
            _post_chunk(sid, 99, "1", b"")
        except:
            pass

    _blog("[STR] recorded total " + str(total_size) + " bytes, wait ASR...")

    # 流式播放：seq=0 可能在服务器还在 ASR 时 long-poll 最长 15s
    for seq in range(20):
        ok, user_said, reply, mp3_size = _get_reply(sid, seq)
        if not ok:
            _blog("[STR] playback done at seq=" + str(seq))
            break
        if seq == 0:
            print("[USER]", _url_decode(user_said))
            print("[AI]", _url_decode(reply)[:100])
            _blog("[STR] user=" + _url_decode(user_said))
            _blog("[STR] ai=" + _url_decode(reply)[:80])
        _blog("[STR] play seq=" + str(seq) + " bytes=" + str(mp3_size))
        play_reply()
    _blog("[STR] done")


def _hold_to_talk():
    """按住说话：录音持续到松开键或到 12 秒，松开后上传 /chat 播放"""
    _blog("[HOLD] start")
    _aud.stop()
    key_pin = Pin(Pin.GPIO27, Pin.IN, Pin.PULL_PU)
    r = _rec.start(REC_NAME, 12)   # 最多 12 秒兜底
    if r != 0:
        _blog("[HOLD] rec.start err=" + str(r))
        return
    t0 = utime.ticks_ms()
    # 等松手
    while True:
        try:
            if key_pin.read() == 1:
                break
        except:
            break
        if utime.ticks_diff(utime.ticks_ms(), t0) > 12000:
            break
        utime.sleep_ms(30)
    _rec.stop()
    utime.sleep_ms(150)
    dur = utime.ticks_diff(utime.ticks_ms(), t0)
    _blog("[HOLD] released after " + str(dur) + "ms")

    data = read_recording()
    _blog("[HOLD] recorded " + str(len(data)) + " bytes")
    if len(data) < 200:
        _blog("[HOLD] too short, skip")
        return

    # Watchdog: run upload in a thread, reboot if no result in 30s
    result, ok = _upload_with_watchdog(data, timeout_ms=30000)
    if ok:
        user_said, reply, mp3_size = result
        _blog("[HOLD] user=" + _url_decode(user_said))
        _blog("[HOLD] ai=" + _url_decode(reply)[:80])
        print("[USER]", _url_decode(user_said))
        print("[AI]", _url_decode(reply)[:100])
        play_reply()
        _blog("[HOLD] done")
    else:
        _blog("[HOLD] err: " + str(result))


# ── Upload watchdog ─────────────────────────────────────

import _thread

_WD_result = [None, False, False]  # [result, ok, done]


def _wd_worker(data):
    try:
        r, ok = upload_chat(data)
        _WD_result[0] = r
        _WD_result[1] = ok
    except Exception as e:
        _WD_result[0] = "worker_err:" + str(e)
        _WD_result[1] = False
    finally:
        _WD_result[2] = True


def _upload_with_watchdog(data, timeout_ms=30000):
    """Run upload_chat in a thread; reboot board if it doesn't finish in time."""
    _WD_result[0] = None
    _WD_result[1] = False
    _WD_result[2] = False
    try:
        _thread.stack_size(32 * 1024)
    except:
        pass
    try:
        _thread.start_new_thread(_wd_worker, (data,))
    except Exception as e:
        _blog("[WD] spawn fail, sync fallback: " + str(e))
        return upload_chat(data)

    t0 = utime.ticks_ms()
    while not _WD_result[2]:
        utime.sleep_ms(100)
        if utime.ticks_diff(utime.ticks_ms(), t0) > timeout_ms:
            _blog("[WD] upload " + str(timeout_ms) + "ms timeout -> powerRestart")
            try:
                from misc import Power
                Power.powerRestart()
            except Exception as e:
                _blog("[WD] restart fail: " + str(e))
            return "watchdog_timeout", False
    return _WD_result[0], _WD_result[1]


def app_simple():
    """最简单版：按住说话（polling 按键），松开上传 /chat"""
    _blog("app_simple: enter (hold-to-talk)")
    init_hw()
    key_pin = Pin(Pin.GPIO27, Pin.IN, Pin.PULL_PU)
    _blog("app_simple: GPIO27 polling ready")
    print("[APP_SIMPLE] 按住按键说话，松开自动发送")
    last_level = 1
    heartbeat = 0
    while True:
        try:
            level = key_pin.read()
        except:
            level = 1
        if level == 0 and last_level == 1:
            utime.sleep_ms(30)
            try:
                if key_pin.read() == 0:
                    _blog("[POLL] pressed -> hold_to_talk")
                    try:
                        _hold_to_talk()
                    except Exception as e:
                        _blog("hold err: " + str(e))
                    # Chain: if playback was interrupted, user's press starts a new turn
                    while _interrupted[0]:
                        _interrupted[0] = False
                        _blog("[POLL] chain (interrupted) -> hold_to_talk")
                        try:
                            _hold_to_talk()
                        except Exception as e:
                            _blog("chain err: " + str(e))
                    # Reset last_level so we don't treat the same hold as a new press
                    level = 1
            except:
                pass
        last_level = level
        utime.sleep_ms(30)
        heartbeat += 1
        if heartbeat % 2000 == 0:
            _blog("app_simple: heartbeat " + str(heartbeat // 2000) + "m")


def app_stream():
    """单触发 + 分段上传 + 流式播放入口（轮询模式，避开 audio/ExtInt 冲突）"""
    _blog("app_stream: enter (polling mode)")
    key_pin = Pin(Pin.GPIO27, Pin.IN, Pin.PULL_PU)
    _blog("app_stream: GPIO27 polling ready")
    print("[APP_STREAM] 流式语音助手就绪，按一下按键说话")

    last_level = 1
    heartbeat = 0
    while True:
        try:
            level = key_pin.read()
        except:
            level = 1
        if level == 0 and last_level == 1:
            utime.sleep_ms(30)
            try:
                if key_pin.read() == 0:
                    _blog("[POLL] key pressed")
                    try:
                        _stream_chat()
                    except Exception as e:
                        _blog("stream err: " + str(e))
                    while True:
                        try:
                            if key_pin.read() == 1:
                                break
                        except:
                            break
                        utime.sleep_ms(50)
            except:
                pass
        last_level = level
        utime.sleep_ms(30)
        heartbeat += 1
        if heartbeat % 2000 == 0:
            _blog("app_stream: heartbeat " + str(heartbeat // 2000) + "m")


if __name__ == "__main__":
    app_stream()
