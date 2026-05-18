"""List /usr/cached and play WAVs to verify - logs to diag.log."""
import uos
import audio
import utime
from machine import Pin

# CRITICAL: PA must be held HIGH for SPK amp to pass through DAC signal
_pa = Pin(Pin.GPIO33, Pin.OUT, Pin.PULL_DISABLE, 1)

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

L("--- /usr/cached ---")
for e in uos.ilistdir("/usr/cached"):
    L("  " + e[0] + " sz=" + str(e[3]))
    p = "/usr/cached/" + e[0]
    try:
        with open(p, "rb") as fp:
            head = fp.read(64)
        L("    head hex=" + "".join("%02x" % b for b in head[:32]))
    except Exception as ex:
        L("    head err: " + repr(ex))

a = audio.Audio(0)
a.setVolume(11)


def cb(x):
    L("AEV " + str(x))


a.setCallback(cb)

for name in ["ready", "zai_na", "hao_de_kai_deng"]:
    p = "/usr/cached/" + name + ".wav"
    L(">>> playing " + p)
    r = a.play(0, 1, p)
    L("  ret=" + str(r))
    utime.sleep(5)

L("done")
