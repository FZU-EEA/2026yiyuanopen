"""Hardware / cloud integrations owned by the backend (Phase 8).

Each driver here used to live in the Slint UI binary; pulling them
back into Python means the UI no longer needs a recompile to change
an MQTT topic name, an nmcli flag, or a MIoT property mapping.

Every driver exposes the same minimal lifecycle:

    drv = SomeDriver(...)
    await drv.start(broadcast)   # spawn long-lived task(s)
    ...                          # FastAPI endpoints call drv.foo()
    await drv.stop()             # cancel tasks, close sockets

`broadcast` is the StateStore's `_broadcast(payload: str) -> Awaitable`
callback — drivers serialise their own WS frame types (see
`smart_home_backend.models` for the schema) and push them through it
so every connected UI client receives state updates over the existing
`/api/ws` channel.
"""
from __future__ import annotations

from typing import Awaitable, Callable

Broadcast = Callable[[str], Awaitable[None]]

# ---------------------------------------------------------------------------
# Phase A driver protocol + reference impls (the original `drivers.py`
# single-file module — re-homed under `drivers/_legacy.py` so the new
# Phase 8 sibling modules can coexist).  `state.py` still imports these
# from `smart_home_backend.drivers`, so we re-export them unchanged.
# ---------------------------------------------------------------------------
from ._legacy import Driver, HassDriver, InMemoryDriver, MqttDriver, _MqttBus  # noqa: F401

__all__ = [
    "Broadcast",
    "Driver",
    "HassDriver",
    "InMemoryDriver",
    "MqttDriver",
    "_MqttBus",
]
