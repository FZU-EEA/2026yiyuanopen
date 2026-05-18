import _thread
import utime
import audio
from machine import Pin


# ---- wake + command vocabulary (pinyin, no tones, '_' separated) ----
WORDS = [
    "_xiao_yuan_tong_xue", # 0 wake  - 小远同学
    "_kai_deng",           # 1 cmd   - 开灯
    "_shan_shuo",          # 2 cmd   - 闪烁
]
WAKE_IDX, CMD_LIGHT_IDX, CMD_BLINK_IDX = 0, 1, 2

# ---- tunables ----
KWS_THRESH = 0.7
LISTEN_WINDOW_MS = 6000          # wait-for-command window after wake
LED_ON_SECONDS = 5
BLINK_SECONDS = 5
BLINK_HALF_MS = 250
SAMPLE_RATE = 16000
CHANNEL = 0                      # earpiece/speaker channel for EC800M-Audio
PA_GPIO = 33
LED_GPIO_NUM = 29
AUDIO_VOLUME = 11                # audio.Audio range 0..11 (factory uses 11)
TTS_VOLUME = 9                   # audio.TTS  range 0..9  (factory uses 9)
TTS_PRIO = 4                     # 0..4; 4 = highest
TTS_BREAKIN = 1                  # 1 = interrupt current playback
TTS_MODE = 2                     # UTF-8 Chinese text; verified against factory tts_test.py

# ---- globals ----
_led = Pin(getattr(Pin, "GPIO{}".format(LED_GPIO_NUM)),
           Pin.OUT, Pin.PULL_DISABLE, 0)

_aud = None
_tts = None
_rec = None
_pcm = None

_listen_until = 0                # ticks_ms deadline; 0 = not in command window
_busy = False                    # True while running an action


def _listening_now():
    if _busy or _listen_until == 0:
        return False
    return utime.ticks_diff(_listen_until, utime.ticks_ms()) > 0


def speak(text):
    try:
        _tts.play(TTS_PRIO, TTS_BREAKIN, TTS_MODE, text)
    except Exception as e:
        print("tts err:", repr(e))


def _wait_tts(ms):
    # coarse block so TTS finishes before we toggle LED
    utime.sleep_ms(ms)


# ---- actions (run in worker thread to keep KWS callback non-blocking) ----

def _worker_wake(_):
    global _listen_until
    if _busy:
        return
    print(">> wake: 小爱同学")
    speak("在呢，请说")
    _wait_tts(1200)
    _listen_until = utime.ticks_add(utime.ticks_ms(), LISTEN_WINDOW_MS)


def _worker_light(_):
    global _listen_until, _busy
    if not _listening_now():
        return
    _listen_until = 0
    _busy = True
    try:
        print(">> cmd: 开灯 5s")
        speak("好的，开灯五秒")
        _wait_tts(1800)
        _led.write(1)
        utime.sleep(LED_ON_SECONDS)
        _led.write(0)
    finally:
        _busy = False


def _worker_blink(_):
    global _listen_until, _busy
    if not _listening_now():
        return
    _listen_until = 0
    _busy = True
    try:
        print(">> cmd: 闪烁 5s")
        speak("开始闪烁")
        _wait_tts(1200)
        end = utime.ticks_add(utime.ticks_ms(), BLINK_SECONDS * 1000)
        while utime.ticks_diff(end, utime.ticks_ms()) > 0:
            _led.write(1)
            utime.sleep_ms(BLINK_HALF_MS)
            _led.write(0)
            utime.sleep_ms(BLINK_HALF_MS)
    finally:
        _busy = False


# ---- KWS callback (must return fast; dispatch to worker thread) ----

def kws_cb(para):
    try:
        idx = para[0]
    except Exception:
        print("unexpected kws param:", para)
        return
    print("kws hit:", idx, para)
    if idx == WAKE_IDX:
        _thread.start_new_thread(_worker_wake, (1,))
    elif idx == CMD_LIGHT_IDX:
        _thread.start_new_thread(_worker_light, (1,))
    elif idx == CMD_BLINK_IDX:
        _thread.start_new_thread(_worker_blink, (1,))


def _pcm_pump(_):
    # OVKWS needs the PCM pipeline kept running
    while True:
        try:
            _pcm.read(640)
        except Exception:
            pass
        utime.sleep_ms(20)


def _listen_watchdog(_):
    # announce window closing so the user gets feedback on miss
    global _listen_until
    while True:
        if (not _busy) and _listen_until != 0:
            if utime.ticks_diff(_listen_until, utime.ticks_ms()) <= 0:
                _listen_until = 0
                print("-- listen window timeout")
                speak("没听清")
        utime.sleep_ms(250)


def main():
    global _aud, _tts, _rec, _pcm

    _aud = audio.Audio(CHANNEL)
    _aud.set_pa(PA_GPIO)
    _aud.setVolume(AUDIO_VOLUME)

    _tts = audio.TTS(CHANNEL)
    try:
        _tts.setVolume(TTS_VOLUME)
    except Exception as e:
        print("tts setVolume err:", repr(e))

    _rec = audio.Record(CHANNEL)
    _rec.gain_set(4, 9)

    _pcm = audio.Audio.PCM(CHANNEL, 1, SAMPLE_RATE, 2, 1)

    _rec.ovkws_set_callback(kws_cb)
    _rec.ovkws_start(WORDS, KWS_THRESH)

    _thread.start_new_thread(_pcm_pump, (1,))
    _thread.start_new_thread(_listen_watchdog, (1,))

    speak("语音助手就绪")
    print("ready: say 小爱同学")

    while True:
        utime.sleep(10)


if __name__ == "__main__":
    main()
