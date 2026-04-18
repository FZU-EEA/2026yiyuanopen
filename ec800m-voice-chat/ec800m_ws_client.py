"""
EC800M WebSocket streaming client v2 - 独立收发线程，仿小智
- 主线程：循环录 1 秒 AMR，发送
- RX 线程：阻塞接收服务器消息（控制+MP3）
"""

import utime
import audio
import uwebsocket as ws
import ujson
import _thread
import uos
from machine import Pin

WS_URL = "wss://www.u25204.nyat.app:33879/ws"
REC_NAME = "chunk.amr"
CHUNK_SEC = 1
REPLY_FILE_WRITE = "/usr/reply.mp3"
REPLY_FILE_PLAY = "U:/reply.mp3"

AUDIO_CHANNEL = 0
VOLUME = 7
PA_PIN = Pin.GPIO33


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
        f.write("[WS] " + str(msg) + "\n")
        f.close()
    except:
        pass


def init_hw():
    global _pa, _aud, _rec
    if _pa is None:
        _pa = Pin(PA_PIN, Pin.OUT, Pin.PULL_PU, 1)
    if _aud is None:
        _aud = audio.Audio(AUDIO_CHANNEL)
        _aud.setVolume(VOLUME)
        _aud.setCallback(_audio_cb)
    if _rec is None:
        _rec = audio.Record(AUDIO_CHANNEL)


def read_amr():
    size = _rec.getSize(REC_NAME)
    if size <= 0:
        return b""
    data = b""
    offset = 0
    while offset < size:
        n = min(4096, size - offset)
        part = _rec.getData(REC_NAME, offset, n)
        if isinstance(part, int):
            break
        data += bytes(part)
        offset += n
    return data


def play_mp3_file():
    import uos
    try:
        size = uos.stat(REPLY_FILE_WRITE)[6]
    except:
        size = -1
    _blog("play_mp3 file size=" + str(size))
    _play_done[0] = False
    r = _aud.play(0, 1, REPLY_FILE_PLAY)
    _blog("play ret=" + str(r))
    if r not in (0, 1):
        _blog("play failed")
        return
    t0 = utime.ticks_ms()
    while not _play_done[0]:
        utime.sleep_ms(50)
        if utime.ticks_diff(utime.ticks_ms(), t0) > 60000:
            _blog("play timeout")
            _aud.stop()
            return
    _blog("play complete")


# Shared state
_client = None
_playing = [False]
_mp3_file = [None]
_running = [True]
_ready_to_play = [False]     # rx 标记文件准备好，主线程播放


def _rx_thread():
    """专门接收服务器消息，阻塞在 client.recv()"""
    _blog("rx thread start")
    while _running[0]:
        try:
            data = _client.recv()
        except Exception as e:
            _blog("rx err: " + repr(e))
            break
        if data is None or data == "":
            _blog("rx empty, retry")
            utime.sleep_ms(100)
            continue
        _blog("rx got: " + str(type(data).__name__) + " len=" + str(len(data) if data else 0))
        if isinstance(data, bytes):
            # MP3 chunk
            if _mp3_file[0] is None:
                try: uos.remove(REPLY_FILE_WRITE)
                except: pass
                _mp3_file[0] = open(REPLY_FILE_WRITE, "wb")
            _mp3_file[0].write(data)
        else:
            try:
                d = ujson.loads(data)
            except:
                continue
            t = d.get("type", "")
            if t == "ping":
                continue     # keep-alive 忽略
            _blog("rx: " + t)
            if t == "vad":
                print("[VAD]", d.get("state"))
            elif t == "user":
                print("[USER]", d.get("text", ""))
            elif t == "partial":
                print("[AI]", d.get("text", ""))
            elif t == "tts_start":
                _playing[0] = True
                try: _rec.stop()
                except: pass
            elif t == "tts_end":
                if _mp3_file[0]:
                    _mp3_file[0].close()
                    _mp3_file[0] = None
                _blog("rx: mp3 ready, signal main")
                _ready_to_play[0] = True
    _running[0] = False   # 通知 main 退出重连
    _playing[0] = False
    _blog("rx thread exit -> running=False")


def _session():
    """一次 WS 会话：连接 → 收发 → 断开 → 返回。 让 app() 循环重连。"""
    global _client, _running
    _running[0] = True
    _ready_to_play[0] = False
    _playing[0] = False
    _mp3_file[0] = None

    _blog("connecting " + WS_URL)
    _client = ws.Client.connect(WS_URL, headers={}, debug=False)
    _blog("connected")
    print("[APP] WS连通，开始连续监听")

    try:
        _thread.stack_size(32 * 1024)
    except: pass
    _thread.start_new_thread(_rx_thread, ())
    _blog("main: rx thread spawned")

    _rec.start(REC_NAME, CHUNK_SEC)
    last_start = utime.ticks_ms()
    _blog("main: loop starting")

    try:
        chunks_sent = 0
        loop_count = 0
        while _running[0]:
            loop_count += 1
            if loop_count == 1:
                _blog("main: first iter")
            if loop_count % 500 == 0:
                _blog("main: loop " + str(loop_count))
            if not _playing[0]:
                elapsed = utime.ticks_diff(utime.ticks_ms(), last_start)
                if elapsed >= CHUNK_SEC * 1000 + 100:
                    _rec.stop()
                    utime.sleep_ms(100)
                    amr = read_amr()
                    if amr and len(amr) > 10:
                        try:
                            _client.send(amr)
                            chunks_sent += 1
                            if chunks_sent % 5 == 0:
                                _blog("sent " + str(chunks_sent) + " chunks")
                        except Exception as e:
                            _blog("send err: " + repr(e))
                            break
                    _rec.start(REC_NAME, CHUNK_SEC)
                    last_start = utime.ticks_ms()
            else:
                # 主线程负责播放（不要在 rx 线程里调 audio.play）
                if _ready_to_play[0]:
                    _ready_to_play[0] = False
                    _blog("main: playing mp3")
                    play_mp3_file()
                    _blog("main: play done")
                    _playing[0] = False
                    _rec.start(REC_NAME, CHUNK_SEC)
                    last_start = utime.ticks_ms()
                else:
                    utime.sleep_ms(100)
            utime.sleep_ms(20)
    except Exception as e:
        _blog("main err: " + str(e))

    _running[0] = False
    try: _client.close()
    except: pass
    _blog("session exit")


def app():
    """主入口：永久循环，断开自动重连"""
    init_hw()
    while True:
        try:
            _session()
        except Exception as e:
            _blog("session err: " + repr(e))
        _blog("reconnecting in 3s...")
        utime.sleep(3)


if __name__ == "__main__":
    app()
