"""Xiaomi (米家 / MIoT) driver.

Direct port of smart-home-slint/src/xiaomi.rs (173 lines) PLUS the
in-memory mock from smart-home-slint/tools/fake-xiaomi-bridge.py.

Phase 8 absorbs both:
- The UI no longer talks to a separate bridge process on :8088.
- The :8088 fake bridge can be retired; this module IS the bridge.

A production MIoT client (cloud or LAN protocol) drops in behind the
same surface (`list_devices`, `get_prop`, `set_prop`, `action`)
without touching the REST API or the UI binary.

WS frame
--------
`{"type": "xiaomi_update", "devices": [...]}` whenever a device's
state mutates.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from . import Broadcast

log = logging.getLogger(__name__)


@dataclass
class XiaomiDevice:
    did: str
    name: str = ""
    kind: str = ""  # serialised as "type"
    on: bool = False
    value: float = 0.0
    value_label: str = ""
    remote: bool = False

    def to_dict(self) -> dict:
        # Keep the wire shape Rust expected: `type` not `kind`,
        # `valueLabel` not `value_label`.
        return {
            "did": self.did,
            "name": self.name,
            "type": self.kind,
            "on": self.on,
            "value": self.value,
            "valueLabel": self.value_label,
            "remote": self.remote,
        }


# Mock device table — the same set the old fake-xiaomi-bridge.py used,
# so the UI's 米家 tab behaves identically without any bridge process.
def _default_devices() -> dict[str, XiaomiDevice]:
    return {
        "lumi.light.001": XiaomiDevice(
            did="lumi.light.001",
            name="客厅吸顶灯",
            kind="light",
            on=True,
            value=80.0,
            value_label="亮度 80%",
        ),
        "zhimi.fan.002": XiaomiDevice(
            did="zhimi.fan.002",
            name="卧室风扇",
            kind="fan",
            on=False,
            value=0.0,
            value_label="",
        ),
        "xiaomi.tv.245": XiaomiDevice(
            did="xiaomi.tv.245",
            name="红米电视 (客厅)",
            kind="tv",
            on=True,
            value=25.0,
            value_label="音量 25%",
            remote=True,
        ),
        "chuangmi.plug.003": XiaomiDevice(
            did="chuangmi.plug.003",
            name="智能插座",
            kind="plug",
            on=True,
            value=0.0,
            value_label="12 W",
        ),
    }


# Allowed remote-key actions for `remote=True` devices.
REMOTE_KEYS = {
    "key_up", "key_down", "key_left", "key_right",
    "key_ok", "key_back", "key_power",
    "key_vol_up", "key_vol_down", "key_menu", "key_home",
}


class XiaomiDriver:
    def __init__(self):
        self._devices: dict[str, XiaomiDevice] = _default_devices()
        self._lock = asyncio.Lock()
        self._broadcast: Optional[Broadcast] = None

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        # No background task — driver is request-driven. A production
        # MIoT cloud client would spawn a websocket/poll task here.

    async def stop(self) -> None:
        pass

    # -- read surface ----------------------------------------------------

    def list_devices(self) -> list[dict]:
        return [d.to_dict() for d in self._devices.values()]

    def get_prop(self, did: str, prop: str) -> Any:
        dev = self._devices.get(did)
        if dev is None:
            return None
        if prop == "power":
            return dev.on
        if prop == "value":
            return dev.value
        if prop == "valueLabel" or prop == "value_label":
            return dev.value_label
        if prop == "name":
            return dev.name
        if prop == "type":
            return dev.kind
        # Unknown prop — surface None so callers handle it.
        return None

    # -- write surface ---------------------------------------------------

    async def set_prop(self, did: str, prop: str, value: Any) -> bool:
        async with self._lock:
            dev = self._devices.get(did)
            if dev is None:
                return False
            if prop == "power":
                dev.on = bool(value)
            elif prop == "value":
                try:
                    dev.value = float(value) if value is not None else 0.0
                except (TypeError, ValueError):
                    dev.value = 0.0
            elif prop == "valueLabel" or prop == "value_label":
                dev.value_label = str(value or "")
            else:
                log.warning("xiaomi: unknown prop %r on %s", prop, did)
                return False
        await self._push_update()
        return True

    async def toggle(self, did: str, on: bool) -> bool:
        return await self.set_prop(did, "power", bool(on))

    async def set_value(self, did: str, value: float) -> bool:
        return await self.set_prop(did, "value", value)

    async def action(self, did: str, key: str) -> bool:
        if did not in self._devices:
            return False
        if key not in REMOTE_KEYS:
            log.warning("xiaomi: unknown remote key %r", key)
            return False
        log.info("xiaomi remote %s %s", did, key)
        # Real bridge would forward this to the device. Mock logs only.
        return True

    # -- internals -------------------------------------------------------

    async def _push_update(self) -> None:
        if self._broadcast is None:
            return
        payload = {
            "type": "xiaomi_update",
            "devices": self.list_devices(),
        }
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi broadcast failed: %s", e)
