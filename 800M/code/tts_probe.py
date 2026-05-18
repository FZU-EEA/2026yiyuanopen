import audio, utime

CH = 0
PA = 33

aud = audio.Audio(CH)
aud.set_pa(PA)
aud.setVolume(9)
print("audio vol:", aud.getVolume() if hasattr(aud, "getVolume") else "?")

tts = audio.TTS(CH)
try:
    tts.setVolume(9)
    print("tts vol set 9, get:", tts.getVolume() if hasattr(tts, "getVolume") else "?")
except Exception as e:
    print("tts setVolume err:", repr(e))

done = {"v": False}
def cb(event):
    print("TTS event:", event)
    if event == 4:
        done["v"] = True
try:
    tts.setCallback(cb)
    print("tts cb registered")
except Exception as e:
    print("tts setCallback err:", repr(e))

for mode in (0, 1, 2, 3):
    print("--- trying mode =", mode, "---")
    done["v"] = False
    try:
        r = tts.play(4, 1, mode, "在呢请说")
        print("play ret:", r)
    except Exception as e:
        print("play exc:", repr(e))
        continue
    t = 0
    while not done["v"] and t < 5000:
        utime.sleep_ms(100)
        t += 100
    print("mode", mode, "done in", t, "ms")
    utime.sleep_ms(500)

print("probe end")
