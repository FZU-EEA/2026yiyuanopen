"""Device driver abstraction.

Phase A is a pure in-memory mock — toggling a device just flips a bool
in a Python dict. Phase B real protocols (MQTT, Home Assistant REST,
Zigbee2MQTT, vendor SDKs, …) all implement the same `Driver` protocol
and can be slotted in per-device via `devices.yaml`.

The REST/WebSocket API does NOT touch state directly — it asks the
driver to apply a desired state and the driver reports back the
actual achieved state. For `InMemoryDriver` those are the same; for
real hardware they may differ (network errors, device offline, value
clamped by hardware, etc).
"""
from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable, Optional, Protocol

from ..models import DeviceState  # re-homed under drivers/ in Phase 8


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

class Driver(Protocol):
    """A device driver knows how to talk to one specific device."""

    async def apply_on(self, device: DeviceState, on: bool) -> bool:
        """Request power state. Return the actual achieved state."""
        ...

    async def apply_value(self, device: DeviceState, value: float) -> float:
        """Request a numeric value (brightness, temperature, ...).

        Return the actual value the hardware accepted (may be clamped).
        """
        ...


# ---------------------------------------------------------------------------
# Phase A — pure in-memory
# ---------------------------------------------------------------------------

class InMemoryDriver:
    """Default Phase A driver. State is purely whatever the API says."""

    async def apply_on(self, device: DeviceState, on: bool) -> bool:
        return on

    async def apply_value(self, device: DeviceState, value: float) -> float:
        if device.max > device.min:
            return max(device.min, min(device.max, value))
        return value


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clamp(device: DeviceState, value: float) -> float:
    if device.max > device.min:
        return max(device.min, min(device.max, value))
    return value


# ---------------------------------------------------------------------------
# Phase B — MQTT
# ---------------------------------------------------------------------------

class MqttDriver:
    """Publishes to a per-device MQTT topic and decodes state updates.

    Each device gets its own `set_topic` and optional `state_topic` so
    you can point different devices at different brokers, prefixes, or
    vendor schemas. The `protocol` enum picks the payload format:

      * "z2m"          — Zigbee2MQTT. JSON like `{"state":"ON","brightness":150}`.
      * "tasmota"      — bare string `ON`/`OFF` on cmnd topics.
      * "ha-discovery" — HA MQTT light schema: same as z2m for most fields.
      * "custom"       — treat the payload as an opaque JSON blob; only
        the "state" and "value" keys are encoded/decoded.

    Inbound state topic handling is done outside this class by
    `state.py` — it subscribes via the shared `_MqttBus` and calls
    `MqttDriver.decode_state(...)` to turn payloads back into
    `{"on": bool, "value": float}` updates.
    """

    def __init__(
        self,
        bus: "_MqttBus",
        set_topic: str,
        state_topic: Optional[str] = None,
        protocol: str = "z2m",
    ):
        self._bus = bus
        self.set_topic = set_topic
        self.state_topic = state_topic
        self.protocol = protocol

    # --- outbound ------------------------------------------------------
    async def apply_on(self, device: DeviceState, on: bool) -> bool:
        payload = self._encode_on(device, on)
        await self._bus.publish(self.set_topic, payload)
        return on

    async def apply_value(self, device: DeviceState, value: float) -> float:
        clamped = _clamp(device, value)
        payload = self._encode_value(device, clamped)
        await self._bus.publish(self.set_topic, payload)
        return clamped

    def _encode_on(self, device: DeviceState, on: bool) -> str:
        if self.protocol == "tasmota":
            return "ON" if on else "OFF"
        # z2m / ha-discovery / custom all accept the same JSON shape
        return json.dumps({"state": "ON" if on else "OFF"})

    def _encode_value(self, device: DeviceState, clamped: float) -> str:
        if self.protocol == "tasmota":
            # Tasmota dimmable lights accept `DIMMER 0..100` via the
            # cmnd/<host>/Dimmer topic; if the user wired Dimmer as the
            # set_topic, sending the integer works. For other device
            # types a plain integer is the safest default.
            return str(int(clamped))

        if device.type == "light":
            # HA MQTT light + Z2M both use 0..254 brightness.
            return json.dumps({
                "state": "ON" if device.on else "OFF",
                "brightness": int(round(clamped * 254 / max(1.0, device.max))),
            })
        if device.type == "ac":
            return json.dumps({
                "state": "ON" if device.on else "OFF",
                "temperature": clamped,
            })
        if device.type == "curtain":
            # Z2M covers use "position" 0..100
            return json.dumps({"position": int(clamped)})
        # Generic fallback
        return json.dumps({"value": clamped})

    # --- inbound -------------------------------------------------------
    @staticmethod
    def decode_state(
        protocol: str,
        payload: str,
        device: DeviceState,
    ) -> Optional[dict]:
        """Parse an inbound state-topic payload into a desired-state
        delta dict. Returns None if the message should be ignored.

        The return shape matches what `StateStore._apply_external_update`
        expects: any subset of `{"on": bool, "value": float}`.
        """
        try:
            if protocol == "tasmota":
                s = payload.strip().strip('"')
                if s.upper() in ("ON", "OFF"):
                    return {"on": s.upper() == "ON"}
                if s.upper().startswith("VOL:"):     # 设备回传音量 VOL:N → value
                    try:
                        return {"value": float(s[4:])}
                    except ValueError:
                        return None
                # Dimmer cmnd replies are integers
                try:
                    return {"value": float(s)}
                except ValueError:
                    return None

            # JSON-based protocols
            data = json.loads(payload)
            if not isinstance(data, dict):
                return None
            out: dict = {}
            state = data.get("state")
            if isinstance(state, str):
                out["on"] = state.upper() == "ON"
            elif isinstance(state, bool):
                out["on"] = state
            if device.type == "light" and "brightness" in data:
                try:
                    raw = float(data["brightness"])
                    out["value"] = raw * device.max / 254.0
                except (TypeError, ValueError):
                    pass
            elif device.type == "ac" and "temperature" in data:
                try:
                    out["value"] = float(data["temperature"])
                except (TypeError, ValueError):
                    pass
            elif device.type == "curtain" and "position" in data:
                try:
                    out["value"] = float(data["position"])
                except (TypeError, ValueError):
                    pass
            elif "value" in data:
                try:
                    out["value"] = float(data["value"])
                except (TypeError, ValueError):
                    pass
            return out or None
        except (json.JSONDecodeError, ValueError, KeyError):
            return None


# Callback signature used by `_MqttBus.subscribe`.
# Arguments: (topic, payload). Both are strings.
MqttCallback = Callable[[str, str], Awaitable[None]]


class _MqttBus:
    """Long-lived aiomqtt connection with a fan-out subscribe() API.

    Only one instance per (host, port) pair — `StateStore` builds one
    shared bus from the config file and hands it to every `MqttDriver`
    it creates. A single background task reads `client.messages` and
    dispatches each incoming message to any subscriber whose topic
    pattern matches (supports `+` and `#` wildcards).

    Reconnects are automatic: if the connection drops, the listener
    re-establishes it on the next tick and resubscribes to every
    registered pattern.
    """

    def __init__(
        self,
        host: str,
        port: int = 1883,
        username: Optional[str] = None,
        password: Optional[str] = None,
        client_id: str = "smart-home-backend",
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client_id = client_id
        self._client = None
        self._lock = asyncio.Lock()
        self._subscriptions: dict[str, list[MqttCallback]] = {}
        self._listener_task: Optional[asyncio.Task] = None
        self._stopping = False

    # --- lifecycle -----------------------------------------------------
    async def _ensure(self) -> None:
        if self._client is not None:
            return
        import aiomqtt  # lazy so Phase A doesn't need the dep

        client = aiomqtt.Client(
            hostname=self.host,
            port=self.port,
            username=self.username,
            password=self.password,
            identifier=self.client_id,
        )
        await client.__aenter__()
        self._client = client
        # Re-subscribe every registered pattern after a reconnect.
        for topic in self._subscriptions:
            try:
                await client.subscribe(topic)
            except Exception as e:  # noqa: BLE001
                print(f"[mqtt] resubscribe {topic} failed: {e}")

    async def aclose(self) -> None:
        """Shutdown hook — called from StateStore.stop_simulator."""
        self._stopping = True
        if self._listener_task is not None and not self._listener_task.done():
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
        async with self._lock:
            if self._client is not None:
                try:
                    await self._client.__aexit__(None, None, None)
                except Exception:  # noqa: BLE001
                    pass
                self._client = None

    # --- outbound ------------------------------------------------------
    async def publish(self, topic: str, payload: str) -> None:
        async with self._lock:
            try:
                await self._ensure()
                assert self._client is not None
                await self._client.publish(topic, payload=payload, qos=1)
            except Exception as e:  # noqa: BLE001
                print(f"[mqtt] publish to {topic} failed: {e}; will reconnect")
                self._client = None
                raise

    # --- inbound -------------------------------------------------------
    async def subscribe(self, topic: str, callback: MqttCallback) -> None:
        """Register a callback for every message matching `topic`.

        Multiple callbacks on the same topic all fire. The actual
        MQTT SUBSCRIBE is sent on first registration per topic; on
        reconnect every topic gets re-sent automatically. The shared
        listener task is started on first subscribe.
        """
        first_time = topic not in self._subscriptions
        self._subscriptions.setdefault(topic, []).append(callback)
        if first_time:
            async with self._lock:
                try:
                    await self._ensure()
                    assert self._client is not None
                    await self._client.subscribe(topic)
                except Exception as e:  # noqa: BLE001
                    print(f"[mqtt] subscribe {topic} failed: {e}")
        if self._listener_task is None or self._listener_task.done():
            self._listener_task = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        """Long-running task that reads `client.messages` and dispatches
        each one to every subscriber whose topic pattern matches.

        On error it waits 5 s and reconnects. The outer loop also
        re-subscribes via `_ensure`.
        """
        while not self._stopping:
            try:
                async with self._lock:
                    await self._ensure()
                    client = self._client
                if client is None:
                    await asyncio.sleep(1.0)
                    continue
                async for message in client.messages:
                    topic = str(message.topic)
                    try:
                        payload = (
                            message.payload.decode("utf-8", errors="replace")
                            if isinstance(message.payload, (bytes, bytearray))
                            else str(message.payload)
                        )
                    except Exception:  # noqa: BLE001
                        payload = ""
                    for pattern, callbacks in list(self._subscriptions.items()):
                        if _mqtt_topic_match(pattern, topic):
                            for cb in list(callbacks):
                                try:
                                    await cb(topic, payload)
                                except Exception as e:  # noqa: BLE001
                                    print(
                                        f"[mqtt] subscriber callback "
                                        f"error for {topic}: {e}"
                                    )
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"[mqtt] listener error: {e}; reconnecting in 5s")
                self._client = None
                try:
                    await asyncio.sleep(5.0)
                except asyncio.CancelledError:
                    raise


def _mqtt_topic_match(pattern: str, topic: str) -> bool:
    """Match a concrete topic against an MQTT subscribe pattern.

    `+` matches exactly one level. `#` matches zero or more trailing
    levels and must be the final element.
    """
    p = pattern.split("/")
    t = topic.split("/")
    i = 0
    while i < len(p):
        if p[i] == "#":
            return True
        if i >= len(t):
            return False
        if p[i] == "+" or p[i] == t[i]:
            i += 1
            continue
        return False
    return i == len(t)


# ---------------------------------------------------------------------------
# Phase B — Home Assistant REST
# ---------------------------------------------------------------------------

class HassDriver:
    """Calls Home Assistant's REST API to drive a single entity.

    Setup:
      1. Create a long-lived access token in HA: Profile → Long-Lived Tokens
      2. Find the entity_id you want to control (Settings → Devices)
      3. Wire up in devices.yaml:
            home_assistant:
              base_url: http://192.168.6.10:8123
              token: ${HASS_TOKEN}
            devices:
              - id: living.main_light
                driver: hass
                entity: light.living_room_main

    Mapping:
      apply_on(True)  → POST /api/services/{domain}/turn_on
      apply_on(False) → POST /api/services/{domain}/turn_off
      apply_value     → POST /api/services/{domain}/turn_on  with attribute
    """

    def __init__(self, base_url: str, token: str, entity_id: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.entity_id = entity_id
        self.domain = entity_id.split(".", 1)[0]
        self._client = None

    async def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=5.0,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    async def apply_on(self, device: DeviceState, on: bool) -> bool:
        client = await self._http()
        path = f"/api/services/{self.domain}/{'turn_on' if on else 'turn_off'}"
        try:
            r = await client.post(path, json={"entity_id": self.entity_id})
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            print(f"[hass] {self.entity_id} apply_on failed: {e}")
            raise
        return on

    async def apply_value(self, device: DeviceState, value: float) -> float:
        client = await self._http()
        clamped = _clamp(device, value)
        body: dict = {"entity_id": self.entity_id}
        if device.type == "light":
            body["brightness_pct"] = int(round(clamped))
        elif device.type == "ac":
            body["temperature"] = clamped
        elif device.type == "curtain":
            body["position"] = int(clamped)
        else:
            body["value"] = clamped
        try:
            r = await client.post(f"/api/services/{self.domain}/turn_on", json=body)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            print(f"[hass] {self.entity_id} apply_value failed: {e}")
            raise
        return clamped
