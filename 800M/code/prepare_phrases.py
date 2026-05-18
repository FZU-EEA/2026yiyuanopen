"""One-shot: TTS each phrase + record simultaneously to /usr/cached/*.amr.

Run BEFORE OVKWS is started so codec is in clean state.
After this script, voice_app can play these AMRs via aud.play instead of TTS.
"""

import audio
import utime
import uos

PHRASES = [
    ("zai_na", "在呢，请说"),
    ("hao_de_kai_deng", "好的，开灯五秒"),
    ("kai_shi_shan_shuo", "开始闪烁"),
    ("mei_ting_qing", "没听清"),
    ("ready", "语音助手就绪"),
]

DIAG = "/usr/diag.log"


def L(s):
    try:
        f = open(DIAG, "a")
        f.write(s + "\n")
        f.close()
    except:
        pass
    print(s)


try:
    open(DIAG, "w").close()
except:
    pass

try:
    uos.mkdir("/usr/cached")
except:
    pass

L("=== prepare phrases ===")

tts = audio.TTS(0)
tts.setVolume(9)


for fn, txt in PHRASES:
    out_amr = "cached/" + fn + ".amr"
    L("---- " + fn + " : " + txt + " ----")

    # fresh Record per phrase to avoid state issues
    rec = audio.Record(0)
    state = {"done": False, "len": 0}

    def cb(args):
        state["done"] = True if args[2] == 3 else state["done"]
        state["len"] = args[1]
        L("  cb sta={} len={}".format(args[2], args[1]))

    rec.end_callback(cb)
    rr = rec.start(out_amr, 4)
    L("  rec.start ret=" + str(rr))
    utime.sleep_ms(300)
    tr = tts.play(4, 1, 2, txt)
    L("  tts.play ret=" + str(tr))
    waited = 0
    while not state["done"] and waited < 6000:
        utime.sleep_ms(200)
        waited += 200
    try:
        path = rec.getFilePath(out_amr)
        L("  path=" + str(path))
        try:
            sz = uos.stat(path)[6]
            L("  saved size=" + str(sz))
        except Exception as e:
            L("  stat err: " + repr(e))
    except Exception as e:
        L("  getpath err: " + repr(e))
    utime.sleep_ms(500)

L("=== done ===")
try:
    L("=== /usr/cached listing ===")
    for e in uos.ilistdir("/usr/cached"):
        L("  " + str(e[0]) + " sz=" + str(e[3]))
except Exception as e:
    L("ls err: " + repr(e))
