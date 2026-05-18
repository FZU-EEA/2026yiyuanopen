"""30s diagnostic: reads mic amplitude each second + reports OVKWS hits.
User should speak '小远同学' / '开灯' / '闪烁' into mic during the window.
If max_amp changes with voice but kws=0 -> OVKWS threshold/spelling issue.
If max_amp stays flat -> mic/pcm broken.
If kws fires -> full path works.
"""

import audio
import utime
import _thread
import ustruct

WORDS = ["_xiao_yuan_tong_xue", "_kai_deng", "_shan_shuo"]
THRESH = 0.5
DURATION_S = 30

DIAG = "/usr/diag.log"

hits = {"n": 0, "last": ""}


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


def kws_cb(para):
    hits["n"] += 1
    hits["last"] = "idx=" + str(para[0])
    dlog("*** KWS HIT #{} idx={} word={} t={}ms".format(
        hits["n"], para[0], WORDS[para[0]], utime.ticks_ms()))


rec = audio.Record(0)
rec.gain_set(3, 9)
pcm = audio.Audio.PCM(0, 1, 16000, 2, 1, 15)
rec.ovkws_set_callback(kws_cb)
rec.ovkws_start(WORDS, THRESH)
dlog("mic+kws diagnostic start thresh=" + str(THRESH))
dlog("SPEAK: xiao yuan tong xue / kai deng / shan shuo")


max_amp = 0


def _sampler(_):
    global max_amp
    while True:
        try:
            buf = pcm.read(640)
            if buf:
                n = len(buf)
                i = 0
                local_max = 0
                while i < n:
                    s = ustruct.unpack_from('<h', buf, i)[0]
                    a = -s if s < 0 else s
                    if a > local_max:
                        local_max = a
                    i += 2
                if local_max > max_amp:
                    max_amp = local_max
            utime.sleep_ms(20)
        except:
            utime.sleep_ms(20)


_thread.start_new_thread(_sampler, (1,))

end = utime.ticks_add(utime.ticks_ms(), DURATION_S * 1000)
sec = 0
while utime.ticks_diff(end, utime.ticks_ms()) > 0:
    utime.sleep(1)
    sec += 1
    dlog("[t={}s] max_amp={} kws_hits={}".format(sec, max_amp, hits["n"]))
    max_amp = 0

try:
    rec.ovkws_stop()
except:
    pass
dlog("=== end: total kws hits = " + str(hits["n"]) + " ===")
