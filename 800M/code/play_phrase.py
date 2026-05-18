"""Play back the recorded AMR to verify it has actual speech."""

import audio
import utime

aud = audio.Audio(0)
aud.setVolume(11)


def cb(e):
    print("AUD ev=" + str(e))


aud.setCallback(cb)


for fn in ["zai_na", "hao_de_kai_deng", "kai_shi_shan_shuo"]:
    path = "/usr/cached/" + fn + ".amr"
    print(">>> playing " + path)
    r = aud.play(0, 1, path)
    print("  play ret=" + str(r))
    utime.sleep(5)
print("done")
