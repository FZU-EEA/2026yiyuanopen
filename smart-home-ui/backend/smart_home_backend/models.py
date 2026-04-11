"""Pydantic models for the public API.

Kept deliberately small and JSON-friendly so the Flutter client can
deserialize them into Dart classes one-to-one.
"""
from __future__ import annotations
from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class DeviceState(BaseModel):
    """Mutable runtime state of a single device.

    Mirrors Dart's `Device` class in lib/data.dart.
    """
    id: str
    name: str
    type: str  # light | ac | tv | curtain | robot | humi | fan | water | speaker | ...
    on: bool
    value: float
    min: float
    max: float
    unit: str
    value_label: str = Field(alias="valueLabel")

    model_config = {"populate_by_name": True}


class Room(BaseModel):
    id: str
    name: str
    devices: List[DeviceState]


class Scene(BaseModel):
    id: str
    name: str
    color: int  # 0xAARRGGBB packed argb


class RoomTelemetry(BaseModel):
    """Time-varying measurements scoped to a single room.

    Updated by the backend simulator every ~5 s and pushed over the
    WebSocket so clients can draw live gauges.
    """
    room_id: str = Field(alias="roomId")
    temperature: float  # °C
    humidity: float  # %
    power_w: float = Field(alias="powerW")  # current instantaneous draw
    daily_kwh: float = Field(alias="dailyKwh")  # running total since midnight
    pm25: float  # µg/m³
    co2: float  # ppm
    voc: float  # TVOC index 0..500
    updated_at: float = Field(alias="updatedAt")  # unix seconds

    model_config = {"populate_by_name": True}


class WeatherDay(BaseModel):
    """One day of a short-term forecast."""
    label: str  # '今天' / '明天' / '后天' / '周六'
    condition: str  # same vocabulary as Weather.condition
    high: float  # °C
    low: float  # °C
    pop: int  # precipitation probability 0..100


class Weather(BaseModel):
    """Outdoor weather shown on the sidebar. Slow drift, ~30 s tick."""
    temperature: float  # °C
    humidity: float  # %
    aqi: int  # AQI raw number (0-500 scale)
    aqi_label: str = Field(alias="aqiLabel")  # 优 / 良 / 轻度污染 / ...
    condition: str  # 晴 / 多云 / 阴 / 雨 / 雪 / ...
    forecast: List[WeatherDay] = Field(default_factory=list)
    updated_at: float = Field(alias="updatedAt")

    model_config = {"populate_by_name": True}


class Telemetry(BaseModel):
    """Bundle of time-varying data. Separate from Snapshot so clients
    that only care about device state can ignore it."""
    rooms: List[RoomTelemetry]
    weather: Weather


class Automation(BaseModel):
    """A user-configured automation rule.

    Phase A: the rule is just metadata shown in the UI; the backend
    doesn't actually trigger anything yet. Phase B will add a rules
    engine that listens for events and fires the action_scene_id.
    """
    id: str
    name: str
    description: str
    trigger: str  # short human-readable like '每天 07:00' or '检测到运动'
    action_scene_id: str = Field(alias="actionSceneId")
    enabled: bool
    icon: str  # 'alarm' | 'motion' | 'sunset' | 'sunrise' | 'door' | 'temp'

    model_config = {"populate_by_name": True}


class ActivityEvent(BaseModel):
    """One entry in the system-wide activity log.

    Appended to whenever a mutation happens (device toggled, scene
    activated, automation enabled/disabled, etc). Bounded ring buffer
    on the server — clients get the most recent N.
    """
    id: int
    timestamp: float  # unix seconds
    category: Literal["device", "scene", "automation", "system"]
    title: str  # e.g. '主灯 已开启'
    subtitle: str  # e.g. '客厅 · 亮度 80%'
    icon: str  # material icon hint: 'light' | 'power' | 'scene' | 'auto' | 'info'


class NowPlaying(BaseModel):
    """Mock music player state for the sidebar mini-widget.

    Phase B will replace this with a real Spotify / MPD / HA media_player
    integration.
    """
    title: str
    artist: str
    album: str
    # Packed 0xAARRGGBB for a solid "album art" placeholder until we
    # have real album art URLs.
    cover_color: int = Field(alias="coverColor")
    playing: bool
    position_s: float = Field(alias="positionS")
    duration_s: float = Field(alias="durationS")

    model_config = {"populate_by_name": True}


class Favorite(BaseModel):
    """A pinned device shown in the Home page's quick-access row."""
    device_id: str = Field(alias="deviceId")
    label: str

    model_config = {"populate_by_name": True}


class Snapshot(BaseModel):
    """Full system state. Returned by GET /api/state."""
    rooms: List[Room]
    scenes: List[Scene]
    telemetry: Telemetry
    automations: List[Automation]
    favorites: List[Favorite]
    now_playing: NowPlaying = Field(alias="nowPlaying")
    recent_activity: List[ActivityEvent] = Field(alias="recentActivity")
    revision: int  # bumps on every change so clients can detect drift

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# Action payloads
# ---------------------------------------------------------------------------

class SetValueRequest(BaseModel):
    value: float
    turn_on_if_needed: bool = False


class SetAutomationEnabledRequest(BaseModel):
    enabled: bool


class MusicCommandRequest(BaseModel):
    command: Literal["play", "pause", "toggle", "next", "prev"]


# ---------------------------------------------------------------------------
# WebSocket frames
# ---------------------------------------------------------------------------

class WsHello(BaseModel):
    """First frame the server sends after a client connects."""
    kind: Literal["hello"] = "hello"
    snapshot: Snapshot


class WsDeviceUpdate(BaseModel):
    """Sent whenever a single device changes."""
    kind: Literal["device_update"] = "device_update"
    revision: int
    device: DeviceState
    room_id: str


class WsSceneActivated(BaseModel):
    kind: Literal["scene_activated"] = "scene_activated"
    revision: int
    scene_id: str


class WsTelemetryUpdate(BaseModel):
    """Sent every simulator tick with the fresh readings."""
    kind: Literal["telemetry_update"] = "telemetry_update"
    telemetry: Telemetry


class WsAutomationUpdate(BaseModel):
    """Sent when an automation rule's enabled flag changes."""
    kind: Literal["automation_update"] = "automation_update"
    revision: int
    automation: Automation


class WsActivityAppend(BaseModel):
    """Sent whenever a new ActivityEvent is appended to the log."""
    kind: Literal["activity_append"] = "activity_append"
    event: ActivityEvent


class WsMusicUpdate(BaseModel):
    """Sent when the mock music player changes (play/pause/next)."""
    kind: Literal["music_update"] = "music_update"
    now_playing: NowPlaying = Field(alias="nowPlaying")

    model_config = {"populate_by_name": True}


# Discriminated union helper for parsing inbound frames if we add any
WsFrame = (
    WsHello
    | WsDeviceUpdate
    | WsSceneActivated
    | WsTelemetryUpdate
    | WsAutomationUpdate
    | WsActivityAppend
    | WsMusicUpdate
)
