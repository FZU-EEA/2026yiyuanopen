"""Voice assistant. Plays a tone WAV first to verify speaker, then TTS, then OVKWS."""

import _thread
import utime
import ustruct
import uos
import audio
from machine import Pin

BOOT_LOG = "/usr/boot.log"
TONE_PATH = "/usr/tone.wav"

WORDS = [
    "_xiao_yuan_xiao_yuan",
    "_kai_deng",
    "_shan_shuo",
]
WAKE_IDX, CMD_LIGHT_IDX, CMD_BLINK_IDX = 0, 1, 2

KWS_THRESH = 0.6
COOLDOWN_AFTER_SPEAK_MS = 2500
LISTEN_WINDOW_MS = 6000
LED_ON_SECONDS = 5
BLINK_SECONDS = 5
BLINK_HALF_MS = 250
SAMPLE_RATE = 16000
OUT_CH = 0                       # EC800M-CN LE only supports earpiece (ch=0); SPK is wired through GPIO33 PA
MIC_CH = 0
PA_GPIO = 33
LED_GPIO_NUM = 29
AUDIO_VOLUME = 11
TTS_VOLUME = 9
TTS_PRIO = 4
TTS_BREAKIN = 1
TTS_MODE = 2


def _blog(msg):
    try:
        f = open(BOOT_LOG, "a")
        f.write("[app] " + msg + "\n")
        f.close()
    except:
        pass
    try:
        print("[VAPP]", msg)
    except:
        pass


_led = Pin(getattr(Pin, "GPIO{}".format(LED_GPIO_NUM)),
           Pin.OUT, Pin.PULL_DISABLE, 0)

_pa = Pin(getattr(Pin, "GPIO{}".format(PA_GPIO)),
          Pin.OUT, Pin.PULL_DISABLE, 1)

_aud = None
_tts = None
_rec = None
_listen_until = 0
_busy = False
_ovkws_on = False
_cooldown_until = 0

WAV_DIR = "/usr/cached/"
WAV_MAP = {
    "在呢，请说": "zai_na.wav",
    "好的，开灯五秒": "hao_de_kai_deng.wav",
    "开始闪烁": "kai_shi_shan_shuo.wav",
    "没听清": "mei_ting_qing.wav",
    "语音助手就绪": "ready.wav",
}


def _ensure_tone_wav():
    try:
        st = uos.stat(TONE_PATH)
        if st[6] > 1000:
            return True
    except:
        pass
    try:
        n = 8000
        hdr = (
            b"RIFF" + ustruct.pack("<I", 36 + n * 2) + b"WAVE"
            + b"fmt " + ustruct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
            + b"data" + ustruct.pack("<I", n * 2)
        )
        f = open(TONE_PATH, "wb")
        f.write(hdr)
        hi = ustruct.pack("<h", 8000) * 4
        lo = ustruct.pack("<h", -8000) * 4
        cycle = hi + lo
        for _ in range(n // 8):
            f.write(cycle)
        f.close()
        return True
    except Exception as e:
        _blog("tone gen err: " + repr(e))
        return False


def _listening_now():
    if _busy or _listen_until == 0:
        return False
    return utime.ticks_diff(_listen_until, utime.ticks_ms()) > 0


def _ovkws_pause():
    global _ovkws_on
    if _ovkws_on and _rec is not None:
        try:
            _rec.ovkws_stop()
            _ovkws_on = False
            _blog("ovkws paused")
        except Exception as e:
            _blog("ovkws pause err: " + repr(e))


def _ovkws_resume():
    global _ovkws_on
    if not _ovkws_on and _rec is not None:
        try:
            _rec.ovkws_start(WORDS, KWS_THRESH)
            _ovkws_on = True
            _blog("ovkws resumed")
        except Exception as e:
            _blog("ovkws resume err: " + repr(e))


def speak(text, estimated_ms=2500):
    global _cooldown_until
    _ovkws_pause()
    utime.sleep_ms(200)
    try:
        _pa.write(1)
    except:
        pass
    wav = WAV_MAP.get(text)
    if wav:
        path = WAV_DIR + wav
        try:
            r = _aud.play(0, 1, path)
            _blog("wav play ret={} {}".format(r, wav))
        except Exception as e:
            _blog("wav err: " + repr(e))
    else:
        try:
            r = _tts.play(TTS_PRIO, TTS_BREAKIN, TTS_MODE, text)
            _blog("tts ret={} text={}".format(r, text))
        except Exception as e:
            _blog("tts err: " + repr(e))
    utime.sleep_ms(estimated_ms)
    # cooldown: ignore KWS hits for COOLDOWN_AFTER_SPEAK_MS to avoid TTS-feedback
    _cooldown_until = utime.ticks_add(utime.ticks_ms(), COOLDOWN_AFTER_SPEAK_MS)
    _ovkws_resume()


def _worker_wake(_):
    global _listen_until, _busy
    if _busy:
        _blog("wake ignored (busy)")
        return
    _busy = True
    try:
        _blog("wake hit")
        speak("在呢，请说", 2500)
        _listen_until = utime.ticks_add(utime.ticks_ms(), LISTEN_WINDOW_MS)
    finally:
        _busy = False


def _worker_light(_):
    global _listen_until, _busy
    if not _listening_now():
        return
    _listen_until = 0
    _busy = True
    try:
        _blog("cmd light")
        speak("好的，开灯五秒", 2800)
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
        _blog("cmd blink")
        speak("开始闪烁", 2000)
        end = utime.ticks_add(utime.ticks_ms(), BLINK_SECONDS * 1000)
        while utime.ticks_diff(end, utime.ticks_ms()) > 0:
            _led.write(1)
            utime.sleep_ms(BLINK_HALF_MS)
            _led.write(0)
            utime.sleep_ms(BLINK_HALF_MS)
    finally:
        _busy = False


def kws_cb(para):
    try:
        idx = para[0]
    except:
        return
    if utime.ticks_diff(_cooldown_until, utime.ticks_ms()) > 0:
        _blog("kws ignored (cooldown) idx=" + str(idx))
        return
    _blog("kws idx=" + str(idx))
    if idx == WAKE_IDX:
        _thread.start_new_thread(_worker_wake, (1,))
    elif idx == CMD_LIGHT_IDX:
        _thread.start_new_thread(_worker_light, (1,))
    elif idx == CMD_BLINK_IDX:
        _thread.start_new_thread(_worker_blink, (1,))


def _listen_watchdog(_):
    global _listen_until
    while True:
        if (not _busy) and _listen_until != 0:
            if utime.ticks_diff(_listen_until, utime.ticks_ms()) <= 0:
                _listen_until = 0
                _blog("listen timeout")
                speak("没听清")
        utime.sleep_ms(250)


def run():
    global _aud, _tts, _rec
    _blog("run start")

    # TTS FIRST (matches factory tts_test.py order)
    try:
        _tts = audio.TTS(OUT_CH)
        try:
            _tts.setCallback(lambda e: _blog("tts ev=" + str(e)))
        except Exception as e:
            _blog("tts cb err: " + repr(e))
        try:
            _tts.setVolume(TTS_VOLUME)
        except Exception as e:
            _blog("tts vol err: " + repr(e))
        _blog("tts init ok ch=" + str(OUT_CH))
    except Exception as e:
        _blog("tts init err: " + repr(e))

    try:
        _aud = audio.Audio(OUT_CH)
        _aud.setVolume(AUDIO_VOLUME)
        try:
            _aud.setCallback(lambda e: _blog("aud ev=" + str(e)))
        except Exception as e:
            _blog("aud cb err: " + repr(e))
        _blog("aud init ok ch=" + str(OUT_CH))
    except Exception as e:
        _blog("aud init err: " + repr(e))

    # speak BEFORE any WAV playback so TTS owns the channel first
    speak("语音助手就绪")
    _blog("speak ready sent")
    utime.sleep(4)

    try:
        _rec = audio.Record(MIC_CH)
        # NOTE: do NOT call rec.gain_set on EC800M-CN-LE. Stub says it's only
        # supported on EC600N/EC800N. Calling it here MUTES the mic, which
        # breaks both file recording and OVKWS detection.
        _blog("rec init ok ch=" + str(MIC_CH))
    except Exception as e:
        _blog("rec init err: " + repr(e))
        return

    try:
        _rec.ovkws_set_callback(kws_cb)
        _rec.ovkws_start(WORDS, KWS_THRESH)
        global _ovkws_on
        _ovkws_on = True
        _blog("ovkws started")
    except Exception as e:
        _blog("ovkws err: " + repr(e))

    _thread.start_new_thread(_listen_watchdog, (1,))

    _blog("loop enter")
    while True:
        utime.sleep(10)
