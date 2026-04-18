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


# ── HTTP 上传 ─────────────────────────────────

def upload_chat(audio_data):
    """上传录音到 /chat，返回 ((user_said, reply, mp3_bytes), True) 或 (err, False)"""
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

    try:
        resp = request.post(
            SERVER_URL + "/chat",
            data=body,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
    except Exception as e:
        return "网络失败(" + type(e).__name__ + "): " + str(e), False

    if resp.status_code != 200:
        return "HTTP " + str(resp.status_code), False

    ct = resp.headers.get("Content-Type", "")
    if "audio/" in ct:
        # 流式写文件（避免累积大 buffer 爆内存）
        try:
            f = open(REPLY_FILE_WRITE, "wb")
            total = 0
            for chunk_data in resp.content:
                total += f.write(chunk_data)
            f.close()
        except Exception as e:
            return "写文件失败: " + str(e), False
        reply = resp.headers.get("X-Reply-Text", "(无文本)")
        user_said = resp.headers.get("X-User-Text", "")
        return (user_said, reply, total), True

    # JSON 错误响应
    c = b""
    for chunk_data in resp.content:
        c += chunk_data
    try:
        d = ujson.loads(c)
        return d.get("error", "unknown"), False
    except:
        return "解析响应失败", False


def play_reply(_unused=None):
    """播放已经写好的 MP3 文件，完成后删除"""
    import uos
    _play_done[0] = False
    r = _aud.play(0, 1, REPLY_FILE_PLAY)
    if r not in (0, 1):
        _blog("[AUDIO] play failed ret=" + str(r))
        try: uos.remove(REPLY_FILE_WRITE)
        except: pass
        return False
    t0 = utime.ticks_ms()
    while not _play_done[0]:
        utime.sleep_ms(50)
        if utime.ticks_diff(utime.ticks_ms(), t0) > 90000:
            _blog("[AUDIO] play timeout")
            _aud.stop()
            break
    # 播放完立即删除，释放存储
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


if __name__ == "__main__":
    app()
