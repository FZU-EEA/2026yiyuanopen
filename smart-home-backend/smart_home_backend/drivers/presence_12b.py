"""E54-24LD12B 人体存在传感器 MQTT 驱动 —— 订阅云端中继 broker 的 `presence/+/state`,
维护每个传感器的最新状态,再 broadcast `presence_update` 给前端渲染。

XIAO ESP32-S3 桥以 ~5Hz publish JSON 到 `presence/<id>/state`:
  {"present":true,"state":3,"mv_cm":400,"mv_e":100,"st_cm":150,"st_e":100}
state: 0=无人 1=运动 2=静止 3=运动+静止;距离单位 cm(0.2~4.5m),能量 0~100。

WS 帧(裸 dict,Phase 8 驱动惯例,不建 pydantic 模型):
  {"type":"presence_update","status":"online|offline|connecting",
   "sensors":[{"id","present","state","mv_cm","mv_e","st_cm","st_e","age"}]}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Optional

import aiomqtt

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_BROKER = "127.0.0.1:1883"
TOPIC_WILDCARD = "presence/+/state"

STALE_S = 5.0     # 超过此秒数没新帧就当传感器掉线(不再进 sensors 列表)


class Presence12BDriver:
    def __init__(self, broker: str = DEFAULT_BROKER, username: str = "", password: str = ""):
        self._host, self._port = _parse_broker(broker)
        self._broker_str = f"{self._host}:{self._port}"
        self._username = username or None
        self._password = password or None
        self._status = "connecting"       # connecting | online | offline
        self._task: Optional[asyncio.Task] = None
        self._broadcast: Optional[Broadcast] = None
        self._sensors: dict[str, dict] = {}   # devid -> {state..., t(monotonic)}

    # -- read API (给 REST) ----------------------------------------------

    @property
    def broker(self) -> str:
        return self._broker_str

    @property
    def status(self) -> str:
        return self._status

    def latest_sensors(self) -> list[dict]:
        now = time.monotonic()
        out = []
        for devid, s in sorted(self._sensors.items()):
            age = now - s["t"]
            if age > STALE_S:
                continue
            out.append({
                "id": devid,
                "present": s["present"],
                "state": s["state"],
                "mv_cm": s["mv_cm"],
                "mv_e": s["mv_e"],
                "st_cm": s["st_cm"],
                "st_e": s["st_e"],
                "age": round(age, 2),
            })
        return out

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        if self._task is None:
            self._task = asyncio.create_task(self._run_listener(), name="presence-12b-listener")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception as e:  # noqa: BLE001
                log.warning("presence listener stop: %s", e)
            self._task = None

    # -- internals -------------------------------------------------------

    async def _run_listener(self) -> None:
        backoff = 0.5
        session = 0
        while True:
            session += 1
            client_id = f"presence-12b-{session}"   # 必须区别于 dslamp/radar,否则共享 broker 互踢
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
                    log.info("presence mqtt: connected %s, sub %s", self._broker_str, TOPIC_WILDCARD)
                    async for msg in client.messages:
                        self._ingest(str(msg.topic), bytes(msg.payload or b""))
                        await self._push()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("presence mqtt connection lost: %s", e)
            await self._set_status("offline")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10.0)
            await self._set_status("connecting")

    def _ingest(self, topic: str, payload: bytes) -> None:
        # topic: presence/<devid>/state
        parts = topic.split("/")
        if len(parts) != 3 or parts[0] != "presence" or parts[2] != "state":
            return
        devid = parts[1]
        try:
            d = json.loads(payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if not isinstance(d, dict):
            return
        self._sensors[devid] = {
            "present": bool(d.get("present", False)),
            "state": int(d.get("state", 0)),
            "mv_cm": int(d.get("mv_cm", 0)),
            "mv_e": int(d.get("mv_e", 0)),
            "st_cm": int(d.get("st_cm", 0)),
            "st_e": int(d.get("st_e", 0)),
            "t": time.monotonic(),
        }

    async def _set_status(self, status: str) -> None:
        if self._status == status:
            return
        self._status = status
        await self._push()

    async def _push(self) -> None:
        if self._broadcast is None:
            return
        payload = {
            "type": "presence_update",
            "status": self._status,
            "sensors": self.latest_sensors(),
        }
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("presence broadcast failed: %s", e)


def _parse_broker(broker: str) -> tuple[str, int]:
    s = broker.strip()
    if ":" in s:
        host, _, port_str = s.rpartition(":")
        try:
            return host, int(port_str.strip())
        except ValueError:
            return host, 1883
    return s, 1883


def driver_from_env() -> Presence12BDriver:
    broker = os.environ.get("MQTT_BROKER", DEFAULT_BROKER)
    username = os.environ.get("MQTT_USER", "")
    password = os.environ.get("MQTT_PASS", "")
    log.info("presence MQTT broker: %s (auth=%s)", broker, "yes" if username else "no")
    return Presence12BDriver(broker, username, password)
