"""Global status singleton for OPTIC BLE provisioning.

Holds the canonical {wifi, mqtt, host, fw, ...} dict, merging
partial updates from various sources (net_provision, mqtt_bridge,
hostname watcher). Subscribers receive deepcopy on each update.

Thread-safe; intended to be called from worker threads as well as
the GLib main loop.
"""
from __future__ import annotations
import copy, sys, threading, time, traceback
from typing import Callable

class StatusBus:
    def __init__(self):
        self._lock = threading.Lock()
        self._state: dict = {}
        self._subs: list[Callable[[dict], None]] = []

    def update(self, partial: dict) -> None:
        with self._lock:
            for k, v in partial.items():
                if isinstance(v, dict) and isinstance(self._state.get(k), dict):
                    self._state[k] = {**self._state[k], **v}
                else:
                    self._state[k] = v
            self._state["ts"] = int(time.time())
            snap = copy.deepcopy(self._state)
        for cb in list(self._subs):
            try:
                cb(snap)
            except Exception:
                print("StatusBus subscriber error:", file=sys.stderr)
                traceback.print_exc()

    def subscribe(self, cb: Callable[[dict], None]) -> None:
        with self._lock:
            self._subs.append(cb)

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._state)

# Module-level singleton instance for ease of import
STATUS = StatusBus()
