"""Minimal record test - factory pattern exactly.
No gain_set, no PA, no OVKWS, no audio.Audio init before record.
Records 5s of mic into AMR. Reports file size.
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


state = {"done": False, "sta": None, "len": 0, "name": ""}


def rec_cb(args):
    state["name"] = args[0]
    state["len"] = args[1]
    state["sta"] = args[2]
    dlog("CB name={} len={} sta={}".format(args[0], args[1], args[2]))
    if args[2] == 3 or args[2] == -1:
        state["done"] = True


dlog("=== min record test (factory pattern) ===")

rec = audio.Record()           # no channel arg per factory
rec.end_callback(rec_cb)
dlog(">>> SPEAK NOW 5 seconds <<<")
r = rec.start("recordfile.amr", 5)
dlog("rec.start ret=" + str(r))

waited = 0
while not state["done"] and waited < 8000:
    utime.sleep_ms(200)
    waited += 200
dlog("done waited=" + str(waited) + "ms")

try:
    p = rec.getFilePath("recordfile.amr")
    dlog("path=" + str(p))
    if p and p != -1 and p != -2:
        sz = uos.stat(p)[6]
        dlog("AMR size=" + str(sz) + " bytes (>>6 = got audio)")
        # read first 32 bytes to verify header
        with open(p, "rb") as f:
            head = f.read(32)
        dlog("head hex=" + "".join("%02x" % b for b in head))
except Exception as e:
    dlog("stat err: " + repr(e))

dlog("=== try WAV format too ===")
rec2 = audio.Record()
state["done"] = False
rec2.end_callback(rec_cb)
dlog(">>> SPEAK NOW 3 seconds for WAV <<<")
r = rec2.start("recordfile.wav", 3)
dlog("wav rec.start ret=" + str(r))
waited = 0
while not state["done"] and waited < 5000:
    utime.sleep_ms(200)
    waited += 200
try:
    p = rec2.getFilePath("recordfile.wav")
    sz = uos.stat(p)[6]
    dlog("WAV size=" + str(sz))
except Exception as e:
    dlog("wav stat err: " + repr(e))

dlog("=== end ===")
