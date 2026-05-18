"""Fast speaker bring-up. No external WAV file needed.
STEP A: write ~4KB square-wave WAV on device, play via audio.Audio.
STEP B: TTS via audio.TTS (AIBox dev.py style, breakin=0).
STEP C: PA GPIO state dump.
"""

import audio
import utime
import ustruct
import uos
from machine import Pin

CH = 0
PA_GPIO = 33
TONE_PATH = "/usr/tone.wav"
SR = 8000
DUR_MS = 1200
PERIOD_SAMPLES = 8   # 8000/8 = 1kHz square
AMP = 8000


def write_square_wav(path, sr, dur_ms, period, amp):
    n = int(sr * dur_ms / 1000)
    n = (n // period) * period
    data_len = n * 2
    # header
    hdr = (
        b"RIFF" + ustruct.pack("<I", 36 + data_len) + b"WAVE"
        + b"fmt " + ustruct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16)
        + b"data" + ustruct.pack("<I", data_len)
    )
    f = open(path, "wb")
    f.write(hdr)
    half = period // 2
    hi = ustruct.pack("<h", amp) * half
    lo = ustruct.pack("<h", -amp) * half
    cycle = hi + lo
    cycles = n // period
    # write in bulk
    for _ in range(cycles):
        f.write(cycle)
    f.close()
    return uos.stat(path)[6]


print("=== STEP A: tone ===")
try:
    sz = write_square_wav(TONE_PATH, SR, DUR_MS, PERIOD_SAMPLES, AMP)
    print("wav bytes:", sz)
except Exception as e:
    print("wav err:", repr(e))

aud = audio.Audio(CH)
aud.set_pa(PA_GPIO)
aud.setVolume(11)
print("aud vol:", aud.getVolume() if hasattr(aud, "getVolume") else "?")
try:
    aud.setCallback(lambda e: print("AUD ev:", e))
except Exception as e:
    print("AUD cb err:", repr(e))
r = aud.play(0, 1, TONE_PATH)
print("aud.play ret:", r)
utime.sleep(3)
print("--- A done ---")

print("=== STEP B: TTS ===")
tts = audio.TTS(CH)
try:
    tts.setVolume(9)
except Exception as e:
    print("tts vol err:", repr(e))
try:
    tts.setCallback(lambda e: print("TTS ev:", e))
except Exception as e:
    print("tts cb err:", repr(e))
r = tts.play(4, 0, 2, "喇叭测试")
print("tts.play(4,0,2) ret:", r)
utime.sleep(4)
r = tts.play(4, 1, 2, "再来一次")
print("tts.play(4,1,2) ret:", r)
utime.sleep(4)
print("--- B done ---")

print("=== STEP C: pa gpio ===")
pa = Pin(getattr(Pin, "GPIO{}".format(PA_GPIO)), Pin.OUT, Pin.PULL_DISABLE, 1)
print("GPIO33 level:", pa.read())
print("=== end ===")
