"""Direct SenseVoice test — bypasses all protocol layer.
Run on the server with the venv to verify ASR works on clean Chinese audio.
"""
import sys
import os

# load WAV file, extract PCM
import wave
import numpy as np

def load_wav_as_pcm(path):
    with wave.open(path, "rb") as w:
        rate = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        n = w.getnframes()
        raw = w.readframes(n)
    print(f"  rate={rate}Hz ch={ch} sampwidth={sw}B frames={n} duration={n/rate:.2f}s")
    samples = np.frombuffer(raw, dtype=np.int16)
    if ch == 2:
        samples = samples.reshape(-1, 2).mean(axis=1).astype(np.int16)
    if rate != 16000:
        # resample with simple linear (good enough for SenseVoice testing)
        idx = np.arange(0, len(samples), rate / 16000)
        samples = samples[np.clip(idx.astype(int), 0, len(samples) - 1)]
    return samples.tobytes()


def main():
    print("loading SenseVoice...")
    sys.path.insert(0, "/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server")
    from funasr import AutoModel
    model = AutoModel(
        model="models/SenseVoiceSmall",
        vad_kwargs={"max_single_segment_time": 30000},
        disable_update=True,
        hub="hf",
    )
    print("model loaded")

    test_files = [
        "/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server/tmp/tts-2026-05-01@8a1b6e2666024d0b98046827ce4e5d9d.mp3",
    ]
    # find any tts mp3 if specific not present
    import glob
    mp3s = sorted(glob.glob("/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server/tmp/tts-*.mp3"))
    if mp3s:
        test_files = mp3s[-3:]

    for f in test_files:
        if f.endswith(".mp3"):
            wav_path = f.replace(".mp3", "_test16.wav")
            os.system(f'ffmpeg -y -hide_banner -loglevel error -i "{f}" -ar 16000 -ac 1 -sample_fmt s16 "{wav_path}"')
            f = wav_path
        print(f"\n=== {f} ===")
        try:
            pcm = load_wav_as_pcm(f)
            print(f"  pcm bytes: {len(pcm)}")
            result = model.generate(
                input=pcm,
                cache={},
                language="auto",
                use_itn=True,
                batch_size_s=60,
            )
            text = result[0].get("text", "<no text>")
            print(f"  ASR raw: {text}")
        except Exception as e:
            print(f"  ERROR: {e}")


if __name__ == "__main__":
    main()
