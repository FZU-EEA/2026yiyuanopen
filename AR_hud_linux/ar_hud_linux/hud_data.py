"""HUD data model + ESP32 BLE protocol parser.

Protocol (UTF-8, one packet per line, fields separated by `;`, key:value):
    HR:72;SPD:35;DEST:公司;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n

TURN values: L / R / S / U / SL / SR / N
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum


class TurnDirection(Enum):
    NONE = "N"
    LEFT = "L"
    RIGHT = "R"
    STRAIGHT = "S"
    U_TURN = "U"
    SLIGHT_LEFT = "SL"
    SLIGHT_RIGHT = "SR"

    @classmethod
    def parse(cls, raw: str) -> "TurnDirection":
        raw = (raw or "").strip().upper()
        for d in cls:
            if d.value == raw:
                return d
        return cls.NONE

    @property
    def label(self) -> str:
        return {
            TurnDirection.LEFT: "左转",
            TurnDirection.RIGHT: "右转",
            TurnDirection.STRAIGHT: "直行",
            TurnDirection.U_TURN: "掉头",
            TurnDirection.SLIGHT_LEFT: "稍向左",
            TurnDirection.SLIGHT_RIGHT: "稍向右",
            TurnDirection.NONE: "",
        }[self]


@dataclass
class HudData:
    heart_rate: int = 0
    speed: int = 0
    destination: str = "--"
    remaining_time: str = "--:--"
    remaining_distance: str = "--"
    current_location: str = "--"
    next_turn_direction: TurnDirection = TurnDirection.NONE
    next_turn_distance: str = "--"
    left_signal: bool = False
    right_signal: bool = False

    # Linux-only additions: drive the tile-map viewport
    lat: float = 24.5005   # default centred on Jinjiang area (matches download_tiles.py)
    lon: float = 118.6400
    bearing: float = 0.0   # heading in degrees, 0 = north


class SharedState:
    """Thread-safe wrapper for HudData so multiple producers/consumers can share it."""

    def __init__(self) -> None:
        self._data = HudData()
        self._lock = threading.Lock()
        self._connected = False
        self._status = ""

    def snapshot(self) -> HudData:
        with self._lock:
            # dataclasses.replace would do a deeper copy than needed; manual copy is fine
            d = self._data
            return HudData(
                heart_rate=d.heart_rate,
                speed=d.speed,
                destination=d.destination,
                remaining_time=d.remaining_time,
                remaining_distance=d.remaining_distance,
                current_location=d.current_location,
                next_turn_direction=d.next_turn_direction,
                next_turn_distance=d.next_turn_distance,
                left_signal=d.left_signal,
                right_signal=d.right_signal,
                lat=d.lat,
                lon=d.lon,
                bearing=d.bearing,
            )

    def update(self, **kwargs) -> None:
        with self._lock:
            for k, v in kwargs.items():
                if hasattr(self._data, k):
                    setattr(self._data, k, v)

    def set_connected(self, ok: bool, msg: str = "") -> None:
        with self._lock:
            self._connected = ok
            self._status = msg

    def connection(self) -> tuple[bool, str]:
        with self._lock:
            return self._connected, self._status


def parse_packet(raw: str, state: SharedState) -> bool:
    """Parse one BLE protocol line and apply to state. Returns True if any field updated."""
    line = (raw or "").strip()
    if not line:
        return False
    updates: dict = {}
    for part in line.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip()
        v = v.strip()
        if k == "HR":
            try:
                updates["heart_rate"] = int(v)
            except ValueError:
                pass
        elif k == "SPD":
            try:
                updates["speed"] = int(v)
            except ValueError:
                pass
        elif k == "DEST":
            updates["destination"] = v
        elif k == "TIME":
            updates["remaining_time"] = v
        elif k == "DIST":
            updates["remaining_distance"] = v
        elif k == "LOC":
            updates["current_location"] = v
        elif k == "TURN":
            updates["next_turn_direction"] = TurnDirection.parse(v)
        elif k == "TDIST":
            updates["next_turn_distance"] = v
        elif k == "LS":
            updates["left_signal"] = v == "1"
        elif k == "RS":
            updates["right_signal"] = v == "1"
        elif k == "LAT":
            try:
                updates["lat"] = float(v)
            except ValueError:
                pass
        elif k == "LON":
            try:
                updates["lon"] = float(v)
            except ValueError:
                pass
        elif k == "BRG":
            try:
                updates["bearing"] = float(v)
            except ValueError:
                pass
    if updates:
        state.update(**updates)
        return True
    return False
