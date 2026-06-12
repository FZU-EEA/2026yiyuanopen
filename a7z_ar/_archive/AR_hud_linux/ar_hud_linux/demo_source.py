"""Demo data source — replays the ESP32 navigation script without needing
real hardware. Also interpolates lat/lon along each segment so the tile-map
viewport pans smoothly.

Same demo_steps as `esp32_hud_sender/main.py`, with per-step coordinates
sampled from the Jinjiang area covered by `tools/download_tiles.py`.
"""
from __future__ import annotations

import random
import threading
import time

from .hud_data import SharedState, TurnDirection

# (location_label, lat, lon) for each waypoint — coarse coordinates picked to
# trace a credible loop through the Jinjiang area covered by the tile cache.
DEMO_STEPS = [
    # 第一段: 福大科教园 -> 围头湾
    dict(dest="围头湾", time="00:12", dist="4.8km", spd=15, loc="福大科教园",
         turn="S", tdist="200m", ls=0, rs=0, hr=70, lat=24.5235, lon=118.6090),
    dict(dest="围头湾", time="00:11", dist="4.5km", spd=28, loc="科教园南门",
         turn="R", tdist="100m", ls=0, rs=1, hr=72, lat=24.5202, lon=118.6132),
    dict(dest="围头湾", time="00:10", dist="4.2km", spd=42, loc="围头路",
         turn="S", tdist="1.5km", ls=0, rs=0, hr=74, lat=24.5095, lon=118.6235),
    dict(dest="围头湾", time="00:08", dist="3.5km", spd=45, loc="围头路",
         turn="S", tdist="800m", ls=0, rs=0, hr=73, lat=24.4985, lon=118.6310),
    dict(dest="围头湾", time="00:06", dist="2.8km", spd=35, loc="围头路/金井大道",
         turn="L", tdist="300m", ls=1, rs=0, hr=76, lat=24.4860, lon=118.6380),
    dict(dest="围头湾", time="00:05", dist="2.3km", spd=48, loc="金井大道",
         turn="S", tdist="800m", ls=0, rs=0, hr=75, lat=24.4760, lon=118.6460),
    dict(dest="围头湾", time="00:04", dist="1.7km", spd=38, loc="金井大道/围头路",
         turn="SR", tdist="200m", ls=0, rs=0, hr=77, lat=24.4660, lon=118.6540),
    dict(dest="围头湾", time="00:03", dist="1.2km", spd=40, loc="围头村",
         turn="S", tdist="600m", ls=0, rs=0, hr=74, lat=24.4570, lon=118.6610),
    dict(dest="围头湾", time="00:01", dist="0.4km", spd=22, loc="围头海角",
         turn="R", tdist="100m", ls=0, rs=1, hr=78, lat=24.4490, lon=118.6660),
    dict(dest="围头湾", time="00:00", dist="0.0km", spd=0, loc="围头湾",
         turn="N", tdist="到达", ls=0, rs=0, hr=80, lat=24.4452, lon=118.6700),
    # 第二段: 围头湾 -> 塘东村
    dict(dest="塘东村", time="00:08", dist="3.2km", spd=12, loc="围头湾",
         turn="U", tdist="50m", ls=0, rs=0, hr=82, lat=24.4452, lon=118.6700),
    dict(dest="塘东村", time="00:07", dist="2.9km", spd=36, loc="围头路",
         turn="L", tdist="500m", ls=1, rs=0, hr=79, lat=24.4540, lon=118.6650),
    dict(dest="塘东村", time="00:06", dist="2.4km", spd=44, loc="围头路",
         turn="S", tdist="600m", ls=0, rs=0, hr=76, lat=24.4640, lon=118.6580),
    dict(dest="塘东村", time="00:04", dist="1.8km", spd=30, loc="围头路/塘东路",
         turn="R", tdist="200m", ls=0, rs=1, hr=78, lat=24.4750, lon=118.6520),
    dict(dest="塘东村", time="00:03", dist="1.3km", spd=42, loc="塘东路",
         turn="S", tdist="800m", ls=0, rs=0, hr=75, lat=24.4830, lon=118.6440),
    dict(dest="塘东村", time="00:01", dist="0.5km", spd=25, loc="塘东沙堤",
         turn="SL", tdist="200m", ls=0, rs=0, hr=80, lat=24.4892, lon=118.6360),
    dict(dest="塘东村", time="00:00", dist="0.0km", spd=0, loc="塘东村",
         turn="N", tdist="到达", ls=0, rs=0, hr=83, lat=24.4930, lon=118.6320),
    # 第三段: 塘东村 -> 福大科教园
    dict(dest="福大科教园", time="00:10", dist="4.0km", spd=10, loc="塘东村",
         turn="U", tdist="30m", ls=0, rs=0, hr=85, lat=24.4930, lon=118.6320),
    dict(dest="福大科教园", time="00:09", dist="3.6km", spd=38, loc="塘东路",
         turn="L", tdist="300m", ls=1, rs=0, hr=81, lat=24.4970, lon=118.6280),
    dict(dest="福大科教园", time="00:08", dist="3.2km", spd=32, loc="塘东路/围头路",
         turn="R", tdist="200m", ls=0, rs=1, hr=79, lat=24.5020, lon=118.6240),
    dict(dest="福大科教园", time="00:07", dist="2.8km", spd=46, loc="围头路",
         turn="S", tdist="1.2km", ls=0, rs=0, hr=76, lat=24.5070, lon=118.6200),
    dict(dest="福大科教园", time="00:05", dist="2.0km", spd=50, loc="围头路",
         turn="S", tdist="500m", ls=0, rs=0, hr=74, lat=24.5130, lon=118.6160),
    dict(dest="福大科教园", time="00:04", dist="1.5km", spd=35, loc="金井大道",
         turn="R", tdist="400m", ls=0, rs=1, hr=77, lat=24.5170, lon=118.6130),
    dict(dest="福大科教园", time="00:03", dist="1.0km", spd=40, loc="金井大道",
         turn="S", tdist="300m", ls=0, rs=0, hr=73, lat=24.5200, lon=118.6110),
    dict(dest="福大科教园", time="00:02", dist="0.6km", spd=28, loc="金井大道/围头路",
         turn="SL", tdist="200m", ls=0, rs=0, hr=75, lat=24.5215, lon=118.6100),
    dict(dest="福大科教园", time="00:01", dist="0.2km", spd=18, loc="科教园南门",
         turn="L", tdist="100m", ls=1, rs=0, hr=78, lat=24.5225, lon=118.6094),
    dict(dest="福大科教园", time="00:00", dist="0.0km", spd=0, loc="福大科教园",
         turn="N", tdist="到达", ls=0, rs=0, hr=82, lat=24.5235, lon=118.6090),
]


class DemoSource:
    """Cycles through DEMO_STEPS, interpolates between waypoints, updates state."""

    def __init__(self, state: SharedState, step_seconds: float = 3.0) -> None:
        self.state = state
        self.step_seconds = step_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="demo-source", daemon=True)

    def start(self) -> None:
        self.state.set_connected(True, "演示模式")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        idx = 0
        n = len(DEMO_STEPS)
        t0 = time.monotonic()
        last_step = idx

        while not self._stop.is_set():
            now = time.monotonic()
            elapsed = now - t0
            seg_progress = (elapsed / self.step_seconds) % 1.0
            idx = int(elapsed / self.step_seconds) % n

            cur = DEMO_STEPS[idx]
            nxt = DEMO_STEPS[(idx + 1) % n]

            # Interpolate coordinates between waypoints
            lat = cur["lat"] + (nxt["lat"] - cur["lat"]) * seg_progress
            lon = cur["lon"] + (nxt["lon"] - cur["lon"]) * seg_progress

            # Add small heart-rate / speed jitter so the UI feels alive
            hr = max(0, cur["hr"] + random.randint(-3, 3))
            spd = max(0, cur["spd"] + random.randint(-2, 2)) if cur["spd"] > 0 else 0

            self.state.update(
                heart_rate=hr,
                speed=spd,
                destination=cur["dest"],
                remaining_time=cur["time"],
                remaining_distance=cur["dist"],
                current_location=cur["loc"],
                next_turn_direction=TurnDirection.parse(cur["turn"]),
                next_turn_distance=cur["tdist"],
                left_signal=bool(cur["ls"]),
                right_signal=bool(cur["rs"]),
                lat=lat,
                lon=lon,
            )

            if idx != last_step:
                last_step = idx
            time.sleep(0.5)
