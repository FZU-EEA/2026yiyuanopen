"""Generate 5 Chinese TTS WAVs via Windows SAPI (works on any Win10/11)."""

import os
import sys

OUT = r"E:\2026socchina\800M\code\cached"
os.makedirs(OUT, exist_ok=True)

PHRASES = [
    ("zai_na", "在呢，请说"),
    ("hao_de_kai_deng", "好的，开灯五秒"),
    ("kai_shi_shan_shuo", "开始闪烁"),
    ("mei_ting_qing", "没听清"),
    ("ready", "语音助手就绪"),
]

try:
    import comtypes.client
    sapi = comtypes.client.CreateObject("SAPI.SpVoice")
    # Try to pick a Chinese voice
    voices = sapi.GetVoices()
    chosen = None
    for i in range(voices.Count):
        v = voices.Item(i)
        desc = v.GetDescription()
        if "Chinese" in desc or "Huihui" in desc or "Yaoyao" in desc or "zh-" in desc.lower():
            chosen = v
            print("using voice:", desc)
            break
    if chosen is not None:
        sapi.Voice = chosen
    else:
        print("no zh voice found; using default:", voices.Item(0).GetDescription())

    sapi.Rate = -2  # slower

    fs = comtypes.client.CreateObject("SAPI.SpFileStream")
    SSFMCreateForWrite = 3
    SAFT8kHz16BitMono = 6   # const 22 was 22kHz! 6 = 8kHz 16-bit mono = Quectel-friendly

    fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
    fmt.Type = SAFT8kHz16BitMono

    for fn, txt in PHRASES:
        path = os.path.join(OUT, fn + ".wav")
        fs.Format = fmt
        fs.Open(path, SSFMCreateForWrite, False)
        sapi.AudioOutputStream = fs
        sapi.Speak(txt)
        fs.Close()
        size = os.path.getsize(path)
        print("  {} -> {} bytes  ({})".format(fn + ".wav", size, txt))
    print("DONE")

except ImportError:
    print("comtypes not installed. Try: pip install comtypes")
    sys.exit(1)
except Exception as e:
    print("ERROR:", repr(e))
    sys.exit(2)
