#!/usr/bin/env python
"""
MaixCam Pro 1080p30 H.264 RTMP push using native maix.rtmp.

Target: rtmp://121.205.88.239:1935/live/maixcam

maix.rtmp constructor:
  Rtmp(host, port=1935, app, stream, bitrate)
  then bind_camera(cam) -> start()
"""

import os
import sys
import signal
import time as _time

from maix import camera, rtmp, err, app, image

HOST     = os.environ.get("STREAM_HOST", "121.205.88.239")
PORT     = int(os.environ.get("STREAM_PORT", "1935"))
APP_NAME = os.environ.get("STREAM_APP", "live")
STREAM   = os.environ.get("STREAM_NAME", "maixcam")
WIDTH    = int(os.environ.get("STREAM_W", "1920"))
HEIGHT   = int(os.environ.get("STREAM_H", "1080"))
FPS      = int(os.environ.get("STREAM_FPS", "30"))
BITRATE  = int(os.environ.get("STREAM_BITRATE", "4000000"))   # 4 Mbps


def main() -> int:
    print(f"[init] camera {WIDTH}x{HEIGHT}@{FPS} (FMT_YVU420SP)")
    cam = camera.Camera(WIDTH, HEIGHT, format=image.Format.FMT_YVU420SP, fps=FPS)

    print(f"[init] rtmp → rtmp://{HOST}:{PORT}/{APP_NAME}/{STREAM} (bitrate={BITRATE})")
    r = rtmp.Rtmp(host=HOST, port=PORT, app=APP_NAME, stream=STREAM, bitrate=BITRATE)

    rc = r.bind_camera(cam)
    if rc != err.Err.ERR_NONE:
        print(f"[fatal] bind_camera failed: {rc}")
        return 2

    rc = r.start()
    if rc != err.Err.ERR_NONE:
        print(f"[fatal] rtmp.start failed: {rc}")
        return 3

    print("[run] pushing… Ctrl-C to stop")
    stop = {"flag": False}

    def _bye(*_):
        stop["flag"] = True

    signal.signal(signal.SIGINT, _bye)
    signal.signal(signal.SIGTERM, _bye)

    t0 = _time.time()
    try:
        while not stop["flag"] and not app.need_exit():
            if not r.is_started():
                print("[warn] rtmp stopped unexpectedly, exiting")
                break
            _time.sleep(1)
            print(f"[stat] up {int(_time.time()-t0)}s, bitrate={r.bitrate()} bps")
    finally:
        print("[exit] stopping rtmp")
        try:
            r.stop()
        except Exception as e:
            print(f"stop error: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
