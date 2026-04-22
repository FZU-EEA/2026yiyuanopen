"""
Cloud Push — MaixCam Pro app that publishes the camera as H.264 RTMP.

Defaults live in config.json next to this script. The on-screen HUD shows
state (INIT / LIVE / RETRY / ERROR), elapsed uptime, and current bitrate.
Tap the screen to exit; MaixCam home gesture also works. When launched
without a display (e.g. via SSH), falls back to console-only mode.
"""

import json
import os
import sys
import time as _t
import traceback

import struct
import threading

from maix import camera, rtmp, err, app, image

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

DEFAULT_CFG = {
    "host": "121.205.88.239",
    "port": 1935,
    "app": "live",
    "stream": "maixcam",
    "width": 1920,
    "height": 1080,
    "fps": 30,
    "bitrate": 8000000,
}


def load_cfg() -> dict:
    c = dict(DEFAULT_CFG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as f:
                c.update(json.load(f))
        except Exception as e:
            print(f"[cfg] ignoring broken config.json: {e}", flush=True)
    c["host"]    = os.environ.get("STREAM_HOST", c["host"])
    c["port"]    = int(os.environ.get("STREAM_PORT", c["port"]))
    c["app"]     = os.environ.get("STREAM_APP", c["app"])
    c["stream"]  = os.environ.get("STREAM_NAME", c["stream"])
    c["width"]   = int(os.environ.get("STREAM_W", c["width"]))
    c["height"]  = int(os.environ.get("STREAM_H", c["height"]))
    c["fps"]     = int(os.environ.get("STREAM_FPS", c["fps"]))
    c["bitrate"] = int(os.environ.get("STREAM_BITRATE", c["bitrate"]))
    return c


class UI:
    """On-screen status HUD + input listeners. Exits on physical key OR screen tap."""

    def __init__(self):
        self.disp = None
        self.ts = None
        self.img = None
        self._exit_flag = False
        if os.environ.get("HEADLESS") == "1":
            print("[ui] HEADLESS=1 → display skipped", flush=True)
        else:
            try:
                from maix import display, touchscreen
                self.disp = display.Display()
                self.ts = touchscreen.TouchScreen()
                self.img = image.Image(self.disp.width(), self.disp.height())
            except Exception as e:
                print(f"[ui] no display, running headless: {e}", flush=True)
        self._key_thread = None  # started lazily after rtmp is live

    def enable_key(self, device: str = "/dev/input/event0"):
        """Launch a daemon thread that reads evdev events from `device`
        and sets the exit flag on any key press. Called after rtmp.start()
        to avoid contention with media init."""
        if self._key_thread is not None:
            return

        def loop():
            # Linux input_event on 64-bit: 2×s64 (timeval) + u16 + u16 + s32 + 4B pad = 24 bytes
            fmt = "llHHi"
            size = struct.calcsize(fmt)
            try:
                fd = open(device, "rb", buffering=0)
            except Exception as e:
                print(f"[key] cannot open {device}: {e}", flush=True)
                return
            EV_KEY = 0x01
            print(f"[key] listening on {device}", flush=True)
            try:
                while not self._exit_flag:
                    data = fd.read(size)
                    if not data or len(data) < size:
                        break
                    _sec, _us, etype, code, value = struct.unpack(fmt, data)
                    if etype == EV_KEY and value == 1:  # key-down
                        print(f"[key] pressed code={code} → exit", flush=True)
                        self._exit_flag = True
                        break
            finally:
                try:
                    fd.close()
                except Exception:
                    pass

        self._key_thread = threading.Thread(target=loop, daemon=True)
        self._key_thread.start()

    def _color(self, r, g, b):
        try:
            return image.Color.from_rgb(r, g, b)
        except Exception:
            return image.COLOR_WHITE

    def draw(self, state: str, lines: list, accent=(60, 90, 180)):
        print(f"[{state}] " + " | ".join(lines), flush=True)
        if self.img is None:
            return
        try:
            self.img.clear()
            self.img.draw_rect(0, 0, self.img.width(), 50,
                               self._color(*accent), thickness=-1)
            self.img.draw_string(12, 14, state, color=self._color(255, 255, 255),
                                 scale=1.5)
            y = 70
            for line in lines:
                self.img.draw_string(12, y, line[:48],
                                     color=self._color(230, 230, 230), scale=1.2)
                y += 26
            self.img.draw_string(12, self.img.height() - 28,
                                 "press button or tap to exit",
                                 color=self._color(120, 120, 120))
            self.disp.show(self.img)
        except Exception as e:
            print(f"[ui] draw err: {e}", flush=True)

    def user_exit(self) -> bool:
        if self._exit_flag or app.need_exit():
            return True
        if self.ts is None:
            return False
        try:
            x, y, pressed = self.ts.read()
            return bool(pressed)
        except Exception:
            return False


def run_once(cfg, ui) -> int:
    url = f"rtmp://{cfg['host']}:{cfg['port']}/{cfg['app']}/{cfg['stream']}"
    res = f"{cfg['width']}x{cfg['height']}@{cfg['fps']}  target {cfg['bitrate']//1000} kbps"

    ui.draw("INIT", ["opening camera…", url, res], accent=(60, 90, 180))
    cam = camera.Camera(cfg["width"], cfg["height"],
                        format=image.Format.FMT_YVU420SP, fps=cfg["fps"])

    ui.draw("INIT", ["binding rtmp…", url, res], accent=(60, 90, 180))
    r = rtmp.Rtmp(host=cfg["host"], port=cfg["port"],
                  app=cfg["app"], stream=cfg["stream"],
                  bitrate=cfg["bitrate"])
    if r.bind_camera(cam) != err.Err.ERR_NONE:
        ui.draw("ERROR", ["bind_camera failed"], accent=(200, 40, 40))
        return 2
    if r.start() != err.Err.ERR_NONE:
        ui.draw("ERROR", ["rtmp.start failed"], accent=(200, 40, 40))
        return 3

    # rtmp is live — now safe to attach the physical key listener
    ui.enable_key()

    t0 = _t.time()
    try:
        while True:
            if ui.user_exit():
                return 0
            if not r.is_started():
                return 4
            up = int(_t.time() - t0)
            ui.draw("LIVE", [
                url, res,
                f"uptime  {up//60:02d}:{up%60:02d}",
                f"bitrate {r.bitrate()//1000} kbps",
            ], accent=(40, 150, 70))
            _t.sleep(1)
    finally:
        try:
            r.stop()
        except Exception:
            pass


def main():
    ui = UI()
    backoff = 1
    last_crash = 0.0

    while not app.need_exit():
        try:
            cfg = load_cfg()
        except Exception as e:
            ui.draw("ERROR", ["config.json read failed:", str(e)], accent=(200, 40, 40))
            _t.sleep(3)
            continue

        try:
            rc = run_once(cfg, ui)
        except Exception:
            rc = 99
            ui.draw("CRASH", traceback.format_exc().splitlines()[-4:], accent=(200, 40, 40))

        if rc == 0:
            break

        now = _t.time()
        if now - last_crash > 60:
            backoff = 1
        last_crash = now
        for remaining in range(backoff, 0, -1):
            if ui.user_exit():
                return
            ui.draw("RETRY", [f"rtmp died rc={rc}", f"retry in {remaining}s…"],
                    accent=(200, 140, 40))
            _t.sleep(1)
        backoff = min(backoff * 2, 16)


if __name__ == "__main__":
    sys.exit(main() or 0)
