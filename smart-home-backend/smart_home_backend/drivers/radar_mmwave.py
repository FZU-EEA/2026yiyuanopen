"""E54-24LD12D 毫米波雷达 MQTT 驱动 —— 订阅云端中继 broker 的 `radar/+/frame`,
就近匹配给稳定 ID,再 broadcast `mmwave_update` 给前端渲染。

ESP32 每帧 publish `$M,x1,y1,v1,x2,y2,v2,x3,y3,v3`(米 / m·s⁻¹)到 `radar/<id>/frame`。
坐标系:传感器=走廊一侧墙上中点=原点;x=沿走廊(左右±)、y=离墙(>0)、v=速度(靠近为负)。

跟踪(就近匹配 associate + 平滑 + 短时保持)从 PC 端 `radar_view.py` 移植到这里做一次,
两个前端只渲染当前目标(带稳定 id)+ 各自攒短轨迹。

WS 帧(裸 dict,Phase 8 驱动惯例,不建 pydantic 模型):
  {"type":"mmwave_update","status":"online|offline|connecting","targets":[{id,x,y,v,inside}]}
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from typing import Optional

import aiomqtt

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_BROKER = "127.0.0.1:1883"
TOPIC_WILDCARD = "radar/+/frame"

# 手册图6-3 挂壁1.5m 有效探测范围(角度° -> 最大距离m),与 radar_view.py 一致
COVERAGE = [(-60, 3.3), (-45, 4.7), (-30, 5.8), (-15, 7.0), (0, 7.6),
            (15, 7.0), (30, 5.8), (45, 4.7), (60, 3.3)]

# 就近匹配跟踪参数(走廊人员移动)
GATE = 1.2      # m 关联门限
ALPHA = 0.4     # 位置平滑系数
HOLD = 0.6      # s 目标保持(单帧丢失不闪烁)


def _coverage_rmax(ang: float) -> float:
    if ang < COVERAGE[0][0] or ang > COVERAGE[-1][0]:
        return 0.0
    for (a0, r0), (a1, r1) in zip(COVERAGE, COVERAGE[1:]):
        if a0 <= ang <= a1:
            return r0 + (r1 - r0) * (ang - a0) / (a1 - a0)
    return 0.0


def _in_coverage(x: float, y: float) -> bool:
    if y <= 0:
        return False
    return math.hypot(x, y) <= _coverage_rmax(math.degrees(math.atan2(x, y)))


class RadarMmwaveDriver:
    def __init__(self, broker: str = DEFAULT_BROKER, username: str = "", password: str = ""):
        self._host, self._port = _parse_broker(broker)
        self._broker_str = f"{self._host}:{self._port}"
        self._username = username or None
        self._password = password or None
        self._status = "connecting"       # connecting | online | offline
        self._task: Optional[asyncio.Task] = None
        self._broadcast: Optional[Broadcast] = None
        self._tracks: dict[int, dict] = {}   # id -> {x, y, v, t(monotonic)}
        self._next_id = 1
        self._sim_until = 0.0                 # >now 时:用 App 手动模拟目标覆盖真实雷达
        self._sim_targets: list[dict] = []

    # -- read API (给 REST) ----------------------------------------------

    @property
    def broker(self) -> str:
        return self._broker_str

    @property
    def status(self) -> str:
        return self._status

    def _sim_active(self) -> bool:
        return time.monotonic() < self._sim_until

    def latest_targets(self) -> list[dict]:
        if self._sim_active():
            return list(self._sim_targets)
        now = time.monotonic()
        return [
            {"id": tid, "x": round(tr["x"], 2), "y": round(tr["y"], 2),
             "v": round(tr["v"], 2), "inside": _in_coverage(tr["x"], tr["y"])}
            for tid, tr in sorted(self._tracks.items())
            if now - tr["t"] <= HOLD
        ]

    # -- 手动模拟(App 在雷达图上放点拖拽 → 覆盖真实雷达并广播,web 同步) -------

    async def push_sim(self, targets: list[dict], ttl: float = 3.0) -> None:
        """收到 App 模拟目标:压制真实雷达 ttl 秒,归一化后广播 sim 帧(带 inside)。"""
        out: list[dict] = []
        for i, t in enumerate(targets[:3], start=1):
            try:
                x = float(t.get("x", 0.0)); y = float(t.get("y", 0.0)); v = float(t.get("v", 0.0))
            except (TypeError, ValueError):
                continue
            out.append({"id": int(t.get("id", i)), "x": round(x, 2), "y": round(y, 2),
                        "v": round(v, 2), "inside": _in_coverage(x, y)})
        self._sim_targets = out
        self._sim_until = time.monotonic() + ttl
        await self._push()

    async def clear_sim(self) -> None:
        self._sim_until = 0.0
        self._sim_targets = []
        await self._push()   # 恢复真实(或空)

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        if self._task is None:
            self._task = asyncio.create_task(self._run_listener(), name="radar-mmwave-listener")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception as e:  # noqa: BLE001
                log.warning("radar listener stop: %s", e)
            self._task = None

    # -- internals -------------------------------------------------------

    async def _run_listener(self) -> None:
        backoff = 0.5
        session = 0
        while True:
            session += 1
            client_id = f"radar-mmwave-{session}"   # 必须区别于 dslamp,否则共享 broker 互踢
            try:
                async with aiomqtt.Client(
                    self._host,
                    port=self._port,
                    identifier=client_id,
                    keepalive=60,
                    username=self._username,
                    password=self._password,
                ) as client:
                    await self._set_status("online")
                    backoff = 0.5
                    await client.subscribe(TOPIC_WILDCARD, qos=0)
                    log.info("radar mqtt: connected %s, sub %s", self._broker_str, TOPIC_WILDCARD)
                    async for msg in client.messages:
                        await self._ingest(bytes(msg.payload or b""))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("radar mqtt connection lost: %s", e)
            await self._set_status("offline")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10.0)
            await self._set_status("connecting")

    async def _ingest(self, payload: bytes) -> None:
        if self._sim_active():
            return                              # 模拟进行中,忽略真实雷达帧
        s = payload.decode("utf-8", "ignore").strip()
        if s.startswith("$M,"):
            body = s[3:]
        else:
            return
        parts = [p for p in body.split(",") if p != ""]
        try:
            v = [float(x) for x in parts]
        except ValueError:
            return
        if len(v) < 9:
            return
        dets = []
        for k in range(3):
            x, y, sp = v[k * 3], v[k * 3 + 1], v[k * 3 + 2]
            if x == 0 and y == 0:
                continue
            dets.append((x, y, sp))
        self._associate(dets)
        await self._push()

    def _associate(self, dets: list[tuple]) -> None:
        """就近匹配跟踪(移植 radar_view.associate,不存 hist):稳定 id + 平滑 + 保持。"""
        now = time.monotonic()
        pairs = []
        for tid, tr in self._tracks.items():
            for di, d in enumerate(dets):
                pairs.append((math.hypot(d[0] - tr["x"], d[1] - tr["y"]), tid, di))
        pairs.sort(key=lambda p: p[0])
        matched_t, matched_d = set(), set()
        for dist, tid, di in pairs:
            if dist > GATE:
                break                       # 已排序,后面只会更大
            if tid in matched_t or di in matched_d:
                continue
            d = dets[di]
            tr = self._tracks[tid]
            tr["x"] += ALPHA * (d[0] - tr["x"])
            tr["y"] += ALPHA * (d[1] - tr["y"])
            tr["v"] = d[2]
            tr["t"] = now
            matched_t.add(tid)
            matched_d.add(di)
        for di, d in enumerate(dets):
            if di in matched_d:
                continue
            tid = self._next_id
            self._next_id += 1
            self._tracks[tid] = {"x": d[0], "y": d[1], "v": d[2], "t": now}
        for tid in list(self._tracks):
            if now - self._tracks[tid]["t"] > HOLD:
                del self._tracks[tid]

    async def _set_status(self, status: str) -> None:
        if self._status == status:
            return
        self._status = status
        await self._push()

    async def _push(self) -> None:
        if self._broadcast is None:
            return
        sim = self._sim_active()
        payload = {
            "type": "mmwave_update",
            "status": "online" if sim else self._status,
            "targets": self.latest_targets(),
            "sim": sim,
        }
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("radar broadcast failed: %s", e)


def _parse_broker(broker: str) -> tuple[str, int]:
    s = broker.strip()
    if ":" in s:
        host, _, port_str = s.rpartition(":")
        try:
            return host, int(port_str.strip())
        except ValueError:
            return host, 1883
    return s, 1883


def driver_from_env() -> RadarMmwaveDriver:
    broker = os.environ.get("MQTT_BROKER", DEFAULT_BROKER)
    username = os.environ.get("MQTT_USER", "")
    password = os.environ.get("MQTT_PASS", "")
    log.info("radar MQTT broker: %s (auth=%s)", broker, "yes" if username else "no")
    return RadarMmwaveDriver(broker, username, password)
