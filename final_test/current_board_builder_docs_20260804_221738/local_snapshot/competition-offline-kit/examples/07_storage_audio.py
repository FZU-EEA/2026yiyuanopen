"""TF/SD 存储、麦克风和扬声器示例。"""

import config
from lib.kit.audio_storage import StorageProbe, AudioProbe

if config.FEATURES.get("storage"):
    ok, detail = StorageProbe(config.STORAGE_TEST_DIR).run()
    print("[STORAGE] ok={} {}".format(ok, detail))
else:
    print("[STORAGE] disabled")

if config.FEATURES.get("audio"):
    audio = AudioProbe(config.AUDIO_RECORD_FILE)
    ok, detail = audio.record_and_play(1500)
    print("[AUDIO_RECORD_PLAY] ok={} {}".format(ok, detail))
    ok, detail = AudioProbe(config.AUDIO_RECORD_FILE).tts("移远比赛测试")
    print("[AUDIO_TTS] ok={} {}".format(ok, detail))
else:
    print("[AUDIO] disabled; set FEATURES['audio']=True after speaker/mic are connected")

