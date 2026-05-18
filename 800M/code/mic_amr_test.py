"""Pure MIC test using AMR format (factory pattern).
Records 5s to /usr/miccheck.amr, then plays back.
If file size > ~100 bytes after speaking, MIC works.
"""

import audio
import utime
import uos

DIAG = "/usr/diag.log"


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


state = {"sta": None, "done": False}


def rec_end_cb(args):
    dlog("REC END args: name={} len={} sta={}".format(args[0], args[1], args[2]))
    state["sta"] = args[2]
    if args[2] == 3:
        state["done"] = True
        dlog("recording complete")
    elif args[2] == -1:
        dlog("recording ERROR")
    elif args[2] == 0:
        dlog("recording started (event 0)")


dlog("=== AMR record test ===")
rec = audio.Record()
rec.gain_set(3, 9)
rec.end_callback(rec_end_cb)

dlog(">>> SPEAK NOW for 5s (say 小远同学 xiao yuan tong xue) <<<")
r = rec.start("miccheck.amr", 5)
dlog("rec.start ret=" + str(r))

# wait for completion via callback, max 7s
waited = 0
while not state["done"] and waited < 7000:
    utime.sleep_ms(200)
    waited += 200
dlog("wait_done waited=" + str(waited) + "ms")

try:
    path = rec.getFilePath("miccheck.amr")
    dlog("file path=" + str(path))
    if path and path != -1 and path != -2:
        sz = uos.stat(path)[6]
        dlog("AMR file size=" + str(sz) + " bytes")
    else:
        dlog("getFilePath failed ret=" + str(path))
except Exception as e:
    dlog("stat err: " + repr(e))

dlog("=== playback ===")
aud = audio.Audio(0)
aud.setVolume(11)


def aud_cb(e):
    dlog("AUD ev=" + str(e))


try:
    aud.setCallback(aud_cb)
except:
    pass

try:
    p = rec.getFilePath("miccheck.amr")
    r = aud.play(0, 1, p)
    dlog("play ret=" + str(r))
except Exception as e:
    dlog("play err: " + repr(e))

utime.sleep(7)
dlog("=== end ===")
