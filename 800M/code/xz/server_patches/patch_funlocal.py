p = "/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server/core/providers/asr/fun_local.py"
src = open(p).read()

helper = """

import numpy as np

def _amplify_pcm(pcm_bytes, gain=12.0):
    arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.int32)
    arr = (arr * int(gain)).clip(-32768, 32767).astype(np.int16)
    return arr.tobytes()
"""

if "_amplify_pcm" not in src:
    src = src.replace("import psutil", "import psutil" + helper, 1)
    src = src.replace(
        "input=artifacts.pcm_bytes",
        "input=_amplify_pcm(artifacts.pcm_bytes, 12.0)",
        1,
    )
    open(p, "w").write(src)
    print("PATCHED")
else:
    print("ALREADY_PATCHED")
