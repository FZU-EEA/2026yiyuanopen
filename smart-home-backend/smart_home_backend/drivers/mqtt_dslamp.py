"""DSLamp MQTT driver.

Direct port of the old `smart-home-slint/src/mqtt.rs` (498 lines of
Rust) — the UI binary used to subscribe to `lamp/+/state` and publish
`lamp/{suffix}/cmd` itself.  Phase 8 moves that logic here so the
JSON protocol parser is no longer baked into the Slint binary.

The DSLamp protocol (§4/§5 of `Death Stranding Table Lamp/PROTOCOL.md`)
is unchanged:

  • Subscribed:  `lamp/+/state`  — retained JSON published by the device
  • Published:   `lamp/{SUFFIX}/cmd` — fire-and-forget JSON command

`{SUFFIX}` is the last 6 hex chars of the lamp's MAC, e.g. `FFFE14`.

Broker
------
By default `127.0.0.1:1883` (local mosquitto, see `mosquitto.conf`).
Override with the `MQTT_BROKER` environment variable as `host:port`,
matching the old Rust env var name.  Anonymous auth.

WS frame
--------
The driver pushes `{"type": "lamps_update", "lamps": [...]}` through
the StateStore's broadcast helper whenever the discovered-lamp set or
broker status changes.  See `models.WsLampsUpdate`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Optional

import aiomqtt

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_BROKER = "127.0.0.1:1883"
STATE_WILDCARD = "lamp/+/state"
# 下发命令后,压制设备回传 state 的窗口(秒)。设备的 state 回声常滞后于命令
# (或因固件/板子 broker 不一致而陈旧),不压制会把刚设的值又冲回旧值 → UI"改了又跳回"。
CMD_HOLD_S = 2.0


# ---------------------------------------------------------------------------
# Dataclasses (wire-shape mirrors models.LampState / StripState).
# ---------------------------------------------------------------------------

@dataclass
class StripState:
    power: bool = False
    color: list[int] = field(default_factory=lambda: [0, 0, 0])
    brightness: float = 0.0
    effect: str = ""

    @classmethod
    def parse(cls, raw: dict) -> "StripState":
        c = raw.get("color") or [0, 0, 0]
        # Defensive: clip to 3 ints in 0..=255
        color = [int(c[i]) & 0xFF for i in range(min(3, len(c)))]
        while len(color) < 3:
            color.append(0)
        return cls(
            power=bool(raw.get("power", False)),
            color=color,
            brightness=float(raw.get("brightness", 0.0)),
            effect=str(raw.get("effect", "")),
        )

    def to_dict(self) -> dict:
        return {
            "power": self.power,
            "color": self.color,
            "brightness": self.brightness,
            "effect": self.effect,
        }


@dataclass
class LampState:
    online: bool = True
    name: str = ""
    power: bool = False
    color: list[int] = field(default_factory=lambda: [0, 0, 0])
    brightness: float = 0.0
    effect: str = ""
    wifi: bool = False
    mqtt: bool = False
    strips: list[StripState] = field(default_factory=list)

    @classmethod
    def parse(cls, raw: dict) -> "LampState":
        c = raw.get("color") or [0, 0, 0]
        color = [int(c[i]) & 0xFF for i in range(min(3, len(c)))]
        while len(color) < 3:
            color.append(0)
        strips = [StripState.parse(s) for s in (raw.get("strips") or [])]
        return cls(
            online=bool(raw.get("online", True)),
            name=str(raw.get("name", "")),
            power=bool(raw.get("power", False)),
            color=color,
            brightness=float(raw.get("brightness", 0.0)),
            effect=str(raw.get("effect", "")),
            wifi=bool(raw.get("wifi", False)),
            mqtt=bool(raw.get("mqtt", False)),
            strips=strips,
        )

    def to_dict(self) -> dict:
        return {
            "online": self.online,
            "name": self.name,
            "power": self.power,
            "color": self.color,
            "brightness": self.brightness,
            "effect": self.effect,
            "wifi": self.wifi,
            "mqtt": self.mqtt,
            "strips": [s.to_dict() for s in self.strips],
        }


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

class DslampDriver:
    """Holds the broker connection, the discovered-lamp map, and the
    UI-facing publish surface."""

    def __init__(self, broker: str = DEFAULT_BROKER, username: str = "", password: str = ""):
        self._host, self._port = _parse_broker(broker)
        self._broker_str = f"{self._host}:{self._port}"
        self._username = username or None
        self._password = password or None
        self._lamps: dict[str, LampState] = {}
        self._cmd_until: dict[str, float] = {}  # suffix -> monotonic 截止:此前忽略设备 state 回声
        self._status: str = "connecting"  # "connecting" | "online" | "offline"
        self._client: Optional[aiomqtt.Client] = None
        self._task: Optional[asyncio.Task] = None
        self._broadcast: Optional[Broadcast] = None
        self._lock = asyncio.Lock()

    # -- public read API used by HTTP handlers ---------------------------

    @property
    def broker(self) -> str:
        return self._broker_str

    @property
    def status(self) -> str:
        return self._status

    def lamps(self) -> list[dict]:
        """Sorted-by-suffix snapshot for `/api/lamps`."""
        return [
            {"suffix": s, "state": st.to_dict()}
            for s, st in sorted(self._lamps.items())
        ]

    # -- public command API used by HTTP handlers ------------------------

    async def set_power(self, suffix: str, on: bool) -> None:
        await self._command(suffix, {"power": bool(on)})

    async def set_brightness(self, suffix: str, brightness: float) -> None:
        await self._command(suffix, {"brightness": _clamp(brightness, 0.0, 1.0)})

    async def set_color(self, suffix: str, rgb: list[int]) -> None:
        await self._command(suffix, {"color": _clip_rgb(rgb), "effect": "static"})

    async def set_effect(self, suffix: str, effect: str) -> None:
        await self._command(suffix, {"effect": str(effect)})

    async def set_strip_power(self, suffix: str, strip: int, on: bool) -> None:
        await self._command(suffix, {"strip": int(strip), "power": bool(on)})

    async def set_strip_brightness(
        self, suffix: str, strip: int, brightness: float,
    ) -> None:
        await self._command(
            suffix,
            {"strip": int(strip), "brightness": _clamp(brightness, 0.0, 1.0)},
        )

    async def set_strip_color(
        self, suffix: str, strip: int, rgb: list[int],
    ) -> None:
        await self._command(
            suffix,
            {"strip": int(strip), "color": _clip_rgb(rgb), "effect": "static"},
        )

    async def set_strip_effect(
        self, suffix: str, strip: int, effect: str,
    ) -> None:
        await self._command(suffix, {"strip": int(strip), "effect": str(effect)})

    async def _command(self, suffix: str, changes: dict) -> None:
        """下发命令 + 立即乐观更新本地缓存并广播 + 开压制窗口。
        这样刚设的值马上生效并"粘住",设备滞后/陈旧的 state 回声在窗口内被忽略,
        不会把 UI 冲回旧值。窗口过后恢复以设备 state 为准(命令真没生效时才会回退)。"""
        await self._publish_cmd(suffix, changes)
        async with self._lock:
            self._cmd_until[suffix] = time.monotonic() + CMD_HOLD_S
            lamp = self._lamps.get(suffix)
            if lamp is not None:
                _merge_changes(lamp, changes)
        await self._push_lamps_update()

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        if self._task is None:
            self._task = asyncio.create_task(
                self._run_listener(), name="dslamp-listener"
            )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception as e:
                log.warning("dslamp listener stop: %s", e)
            self._task = None
        self._client = None

    # -- internals -------------------------------------------------------

    async def _publish_cmd(self, suffix: str, payload: dict) -> None:
        client = self._client
        if client is None:
            log.warning("mqtt publish skipped — broker not connected")
            return
        topic = f"lamp/{suffix}/cmd"
        try:
            await client.publish(
                topic, payload=json.dumps(payload).encode("utf-8"), qos=0,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("mqtt publish to %s failed: %s", topic, e)

    async def _run_listener(self) -> None:
        backoff = 0.5
        session = 0
        while True:
            session += 1
            client_id = f"smart-home-backend-{session}"
            try:
                async with aiomqtt.Client(
                    self._host,
                    port=self._port,
                    identifier=client_id,
                    keepalive=60,
                    username=self._username,
                    password=self._password,
                ) as client:
                    self._client = client
                    await self._set_status("online")
                    backoff = 0.5
                    await client.subscribe(STATE_WILDCARD, qos=0)
                    log.info("mqtt: connected to %s", self._broker_str)
                    async for msg in client.messages:
                        await self._ingest_state(
                            str(msg.topic), bytes(msg.payload or b"")
                        )
            except asyncio.CancelledError:
                self._client = None
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("mqtt connection lost: %s", e)
            self._client = None
            await self._set_status("offline")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10.0)
            await self._set_status("connecting")

    async def _ingest_state(self, topic: str, payload: bytes) -> None:
        suffix = _suffix_from_state_topic(topic)
        if suffix is None:
            return
        if time.monotonic() < self._cmd_until.get(suffix, 0.0):
            return  # 命令压制窗口内:忽略设备(滞后/陈旧)state 回声,防止"改了又跳回"
        changed = False
        async with self._lock:
            if not payload:
                # Retained-cleared — drop the lamp.
                if suffix in self._lamps:
                    del self._lamps[suffix]
                    changed = True
            else:
                try:
                    raw = json.loads(payload.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError) as e:
                    log.warning("mqtt: bad state JSON on %s: %s", topic, e)
                    return
                self._lamps[suffix] = LampState.parse(raw)
                changed = True
        if changed:
            await self._push_lamps_update()

    async def _set_status(self, status: str) -> None:
        if self._status == status:
            return
        self._status = status
        await self._push_lamps_update()

    async def _push_lamps_update(self) -> None:
        if self._broadcast is None:
            return
        payload = {
            "type": "lamps_update",
            "broker": self._broker_str,
            "status": self._status,
            "lamps": self.lamps(),
        }
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("dslamp broadcast failed: %s", e)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _parse_broker(broker: str) -> tuple[str, int]:
    s = broker.strip()
    if ":" in s:
        host, _, port_str = s.rpartition(":")
        try:
            return host, int(port_str.strip())
        except ValueError:
            return host, 1883
    return s, 1883


def _suffix_from_state_topic(topic: str) -> Optional[str]:
    parts = topic.split("/")
    if len(parts) == 3 and parts[0] == "lamp" and parts[2] == "state" and parts[1]:
        return parts[1]
    return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _clip_rgb(rgb: list[int]) -> list[int]:
    out = [0, 0, 0]
    for i in range(min(3, len(rgb))):
        out[i] = max(0, min(255, int(rgb[i])))
    return out


def _merge_changes(lamp: "LampState", changes: dict) -> None:
    """把一条命令的字段乐观地并进本地灯状态(镜像 UI 的乐观语义:设亮度/颜色即开灯)。"""
    if "strip" in changes:
        idx = int(changes["strip"])
        if 0 <= idx < len(lamp.strips):
            st = lamp.strips[idx]
            if "power" in changes:
                st.power = bool(changes["power"])
            if "brightness" in changes:
                st.brightness = float(changes["brightness"]); st.power = True
            if "color" in changes:
                st.color = _clip_rgb(changes["color"]); st.power = True
            if "effect" in changes:
                st.effect = str(changes["effect"])
        return
    if "power" in changes:
        lamp.power = bool(changes["power"])
    if "brightness" in changes:
        lamp.brightness = float(changes["brightness"]); lamp.power = True
    if "color" in changes:
        lamp.color = _clip_rgb(changes["color"]); lamp.power = True
    if "effect" in changes:
        lamp.effect = str(changes["effect"])


def driver_from_env() -> DslampDriver:
    """Convenience factory mirroring `mqtt::Mqtt::from_env` in Rust."""
    broker = os.environ.get("MQTT_BROKER", DEFAULT_BROKER)
    username = os.environ.get("MQTT_USER", "")
    password = os.environ.get("MQTT_PASS", "")
    log.info("MQTT broker: %s (auth=%s)", broker, "yes" if username else "no")
    return DslampDriver(broker, username, password)
