"""Self-loopback: TTS -> speaker -> air -> mic -> WAV file, then replay -> mic -> OVKWS.

Phase 1 (OVKWS off): record mic for 4s while TTS speaks the wake phrase.
   Saves /usr/kws_sample.wav capturing the TTS output acoustically via mic.

Phase 2 (OVKWS on): start OVKWS, replay kws_sample.wav through speaker.
   MIC picks up airborne playback. OVKWS should fire if full path works.
"""

import audio
import utime
import uos

CH = 0
WORDS = ["_xiao_yuan_tong_xue", "_kai_deng", "_shan_shuo"]
DIAG = "/usr/diag.log"
SAMPLE = "kws_sample.wav"


def dlog(s):
    try:
        f = open(DIAG, "a")
        f.write(s + "\n")
        f.close()
    except:
        pass
    try:
        print(s)
    except:
        pass


try:
    open(DIAG, "w").close()
except:
    pass

dlog("=== Phase 1: TTS + record (OVKWS off) ===")

tts = audio.TTS(CH)
try:
    tts.setVolume(9)
except Exception as e:
    dlog("tts vol err: " + repr(e))

rec = audio.Record(CH)
try:
    rec.gain_set(3, 9)
except Exception as e:
    dlog("gain err: " + repr(e))

dlog("start recording 5s...")
try:
    rr = rec.start(SAMPLE, 5)
    dlog("rec.start ret=" + str(rr))
except Exception as e:
    dlog("rec.start err: " + repr(e))

utime.sleep_ms(400)
dlog("TTS play phrase")
try:
    tr = tts.play(4, 1, 2, "小远同学 开灯 闪烁")
    dlog("tts.play ret=" + str(tr))
except Exception as e:
    dlog("tts.play err: " + repr(e))

utime.sleep(5)

try:
    sz = uos.stat("/usr/" + SAMPLE)[6]
    dlog("sample size=" + str(sz) + " bytes")
except Exception as e:
    dlog("stat err: " + repr(e))

dlog("=== Phase 2: OVKWS + playback ===")

hits = {"n": 0}


def kws_cb(para):
    hits["n"] += 1
    dlog("*** KWS HIT #{} idx={} t={}ms".format(
        hits["n"], para[0], utime.ticks_ms()))


try:
    rec.ovkws_set_callback(kws_cb)
    rec.ovkws_start(WORDS, 0.45)
    dlog("ovkws started thresh=0.45")
except Exception as e:
    dlog("ovkws err: " + repr(e))

utime.sleep(1)

aud = audio.Audio(CH)
try:
    aud.setVolume(11)
except:
    pass


def aud_cb(e):
    dlog("AUD ev=" + str(e))


try:
    aud.setCallback(aud_cb)
except:
    pass

dlog("play back sample...")
try:
    pr = aud.play(0, 1, "/usr/" + SAMPLE)
    dlog("aud.play ret=" + str(pr))
except Exception as e:
    dlog("play err: " + repr(e))

utime.sleep(8)

try:
    rec.ovkws_stop()
except:
    pass

dlog("=== final kws hits=" + str(hits["n"]) + " ===")
