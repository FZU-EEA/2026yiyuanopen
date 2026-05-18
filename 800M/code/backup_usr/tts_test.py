# -*- coding: UTF-8 -*-
import audio
import utime

TEXT = "关注塔菲谢谢喵"

def _cb(e):
    if e == 2:
        print("TTS_START")
    elif e == 3:
        print("TTS_STOP")
    elif e == 4:
        print("TTS_DONE")

tts = audio.TTS(0)
tts.setCallback(_cb)
tts.setVolume(9)
try:
    aud = audio.Audio(0)
    aud.setVolume(11)
except Exception as e:
    print("AUD_VOL_SET_FAIL", e)

ret = tts.play(4, 1, 2, TEXT)
print("TTS_PLAY_RET", ret)
utime.sleep(7)
print("TTS_SCRIPT_END")
