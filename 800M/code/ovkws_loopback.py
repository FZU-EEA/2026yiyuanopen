"""Pure OVKWS sanity test. No voice_app, no TTS, no Audio.
Starts OVKWS with all three keywords, prints every hit. Runs 60 seconds.
"""

import _thread
import utime
import audio

WORDS = [
    "_xiao_yuan_tong_xue",  # 0 = 小远同学
    "_kai_deng",            # 1 = 开灯
    "_shan_shuo",           # 2 = 闪烁
]
THRESH = 0.55               # lower than 0.7 for easier trigger
DURATION_S = 60

hits = {"n": 0}


def kws_cb(para):
    try:
        idx = para[0]
    except:
        print("*** kws cb bad para:", para)
        return
    hits["n"] += 1
    print("*** KWS HIT #{}  idx={}  word={}  ticks={}ms".format(
        hits["n"], idx, WORDS[idx], utime.ticks_ms()))


print("loopback test start, thresh=" + str(THRESH))
rec = audio.Record(0)
rec.gain_set(3, 9)
pcm = audio.Audio.PCM(0, 1, 16000, 2, 1, 15)
rec.ovkws_set_callback(kws_cb)
rec.ovkws_start(WORDS, THRESH)
print("ovkws started, say 小远同学 / 开灯 / 闪烁 within " + str(DURATION_S) + "s")


def _pump(_):
    while True:
        try:
            pcm.read(640)
        except:
            pass
        utime.sleep_ms(20)


_thread.start_new_thread(_pump, (1,))

end = utime.ticks_add(utime.ticks_ms(), DURATION_S * 1000)
while utime.ticks_diff(end, utime.ticks_ms()) > 0:
    utime.sleep(1)

try:
    rec.ovkws_stop()
except:
    pass
print("loopback test end, total hits=" + str(hits["n"]))
