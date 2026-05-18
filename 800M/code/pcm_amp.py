"""Bare PCM amplitude monitor. No OVKWS, no TTS, no Audio.
Reads mic via audio.Audio.PCM, prints peak each second."""

import audio
import utime
import ustruct
import _thread

DIAG = "/usr/diag.log"


def L(s):
    try:
        f = open(DIAG, "a")
        f.write(s + "\n")
        f.close()
    except:
        pass
    try:
        L(s)
    except:
        pass


try:
    open(DIAG, "w").close()
except:
    pass

L("=== PCM amp monitor ===")

rec = audio.Record(0)
pcm = audio.Audio.PCM(0, 1, 16000, 2, 1, 15)


def kcb(para):
    L("kws idx=" + str(para[0]))


rec.ovkws_set_callback(kcb)
r = rec.ovkws_start(["_xiao_yuan_tong_xue", "_kai_deng", "_shan_shuo"], 0.5)
L("ovkws_start ret=" + str(r))
L("rec+pcm+ovkws ready")
L(">>> SPEAK / make noise for 30s <<<")

peak_each_sec = []


def _pump(_):
    last = utime.ticks_ms()
    peak = 0
    err_n = 0
    sec = 0
    while sec < 30:
        try:
            buf = pcm.read(640)
            if buf:
                n = len(buf)
                i = 0
                while i < n:
                    s = ustruct.unpack_from('<h', buf, i)[0]
                    a = -s if s < 0 else s
                    if a > peak:
                        peak = a
                    i += 2
            else:
                err_n += 1
        except Exception as e:
            err_n += 1
            if err_n < 3:
                L("pcm read err: " + repr(e))
        if utime.ticks_diff(utime.ticks_ms(), last) > 1000:
            sec += 1
            L("[t={}s] peak={} err_count={}".format(sec, peak, err_n))
            peak = 0
            err_n = 0
            last = utime.ticks_ms()
        utime.sleep_ms(20)
    L("=== monitor done ===")


_pump(None)
