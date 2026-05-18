"""Record 3s via mic, then play back the WAV. Verifies mic -> WAV -> speaker round trip."""

import audio
import utime
import uos

REC_PATH = "mic_test.wav"   # audio.Record stores under /usr automatically
PLAY_PATH = "/usr/mic_test.wav"
DURATION = 3


def rec_end_cb(msg):
    print("REC_END msg:", msg)


rec = audio.Record(0)
rec.gain_set(3, 9)
rec.end_callback(rec_end_cb)

print("=== PHASE 1: recording 3s ===")
print(">>> SPEAK NOW (say 小远同学 or whatever) <<<")
r = rec.start(REC_PATH, DURATION)
print("rec.start ret:", r)
utime.sleep(DURATION + 1)
try:
    sz = uos.stat(PLAY_PATH)[6]
    print("rec size:", sz, "bytes")
except Exception as e:
    print("stat err:", repr(e))

print("=== PHASE 2: playback ===")
aud = audio.Audio(0)
aud.setVolume(11)


def play_cb(ev):
    print("PLAY ev:", ev)


try:
    aud.setCallback(play_cb)
except Exception as e:
    print("cb err:", repr(e))
ret = aud.play(0, 1, PLAY_PATH)
print("aud.play ret:", ret)
utime.sleep(DURATION + 2)
print("=== done ===")
