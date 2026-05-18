import audio
try:
    import modem
    print("FW:", modem.getDevFwVersion())
    print("MODEL:", modem.getDevModel())
except Exception as e:
    print("modem err:", repr(e))
r = audio.Record(0)
attrs = [a for a in dir(r) if not a.startswith("__")]
print("Record attrs:", attrs)
print("has ovkws_set_callback:", hasattr(r, "ovkws_set_callback"))
print("has vad_set_callback:", hasattr(r, "vad_set_callback"))
print("audio module attrs:", [a for a in dir(audio) if not a.startswith("__")])
try:
    import Opus
    print("Opus ok")
except Exception as e:
    print("Opus err:", repr(e))
