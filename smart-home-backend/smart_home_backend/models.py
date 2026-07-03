"""Pydantic models for the public API.

Kept deliberately small and JSON-friendly so the Flutter client can
deserialize them into Dart classes one-to-one.
"""
from __future__ import annotations
from typing import Any, List, Literal, Optional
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
    noise_db: float = Field(alias="noiseDb", default=35.0)  # dB SPL
    lux: float = 300.0  # ambient light, lux
    comfort_score: int = Field(alias="comfortScore", default=85)  # 0..100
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
    city: str = ""  # filled by the real_weather driver; empty = simulator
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


class TimeSeriesPoint(BaseModel):
    """One (t, value) pair. Used for 24h rolling charts."""
    t: float  # unix seconds (start of the 10-minute slot)
    v: float


class RoomTimeSeries(BaseModel):
    """24h rolling history for one room. 144 slots of 10 min each.

    Oldest-first. Points older than 24h are dropped so clients can
    blit the list straight into a chart widget without filtering.
    """
    room_id: str = Field(alias="roomId")
    power_w: List[TimeSeriesPoint] = Field(alias="powerW", default_factory=list)
    pm25: List[TimeSeriesPoint] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class CostSummary(BaseModel):
    """Today's electricity cost + carbon estimate. Recomputed on demand."""
    today_kwh: float = Field(alias="todayKwh")
    today_yuan: float = Field(alias="todayYuan")
    rate_yuan_per_kwh: float = Field(alias="rateYuanPerKwh")
    # China national grid factor (2022 figures): 0.5366 kg CO2 / kWh.
    co2_kg: float = Field(alias="co2Kg")

    model_config = {"populate_by_name": True}


class DeviceUsage(BaseModel):
    """How long a device has been on today. Reset at local midnight."""
    device_id: str = Field(alias="deviceId")
    on_seconds_today: float = Field(alias="onSecondsToday")

    model_config = {"populate_by_name": True}


class Timer(BaseModel):
    """A scheduled auto-off / auto-on timer for a device."""
    id: str
    device_id: str = Field(alias="deviceId")
    action: Literal["off", "on"]
    scheduled_at: float = Field(alias="scheduledAt")  # unix seconds
    created_at: float = Field(alias="createdAt")
    label: str = ""

    model_config = {"populate_by_name": True}


SecurityMode = Literal["disarm", "home", "away", "sleep"]


class FamilyMember(BaseModel):
    """Mock presence / profile info. In a real deploy this comes from
    geofencing (Life360) or a mmWave radar at the front door."""
    id: str
    name: str
    avatar_color: int = Field(alias="avatarColor")  # 0xAARRGGBB
    present: bool
    role: str = ""  # e.g. "家长" / "学生" / "老人" — free text

    model_config = {"populate_by_name": True}


class Todo(BaseModel):
    id: int
    text: str
    done: bool
    created_at: float = Field(alias="createdAt")

    model_config = {"populate_by_name": True}


class MotionEvent(BaseModel):
    """Fake motion/doorbell event fed into the security page + activity log."""
    id: int
    timestamp: float
    room: str  # room id (may be 'front_door' for doorbell events)
    zone: str  # free text: '客厅沙发区' / '门口' / ...
    kind: Literal["motion", "doorbell", "door_open"]
    # Deterministic 'thumbnail' seed so the client can draw a fake
    # preview. A real deploy would send a URL to an actual JPEG.
    preview_seed: int = Field(alias="previewSeed")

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
    # ---- Phase D additions ----
    time_series: List[RoomTimeSeries] = Field(alias="timeSeries", default_factory=list)
    cost: CostSummary
    device_usage: List[DeviceUsage] = Field(alias="deviceUsage", default_factory=list)
    timers: List[Timer] = Field(default_factory=list)
    security_mode: SecurityMode = Field(alias="securityMode", default="disarm")
    family: List[FamilyMember] = Field(default_factory=list)
    todos: List[Todo] = Field(default_factory=list)
    recent_motion: List[MotionEvent] = Field(alias="recentMotion", default_factory=list)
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


class CreateTimerRequest(BaseModel):
    device_id: str
    action: Literal["off", "on"]
    seconds_from_now: float  # must be positive; >0 schedules in the future
    label: str = ""


class SetSecurityModeRequest(BaseModel):
    mode: SecurityMode


class CreateTodoRequest(BaseModel):
    text: str


class SetTodoDoneRequest(BaseModel):
    done: bool


class SetFamilyPresenceRequest(BaseModel):
    present: bool


# ---------------------------------------------------------------------------
# Phase 8: DSLamp / Xiaomi / WiFi / Bluetooth request bodies
# ---------------------------------------------------------------------------

class LampSetPowerRequest(BaseModel):
    on: bool


class LampSetBrightnessRequest(BaseModel):
    value: float  # 0.0..=1.0


class LampSetColorRequest(BaseModel):
    rgb: list[int]  # exactly 3 ints, 0..=255


class LampSetEffectRequest(BaseModel):
    effect: str  # static | rainbow_cycle | rainbow_chase | breath | off


class StripCmdRequest(BaseModel):
    """Per-strip command. `strip` is the 0..=4 strip index. Fields are
    optional — only the set ones apply, matching the wire protocol."""
    strip: int
    power: Optional[bool] = None
    brightness: Optional[float] = None
    rgb: Optional[list[int]] = None
    effect: Optional[str] = None


class XiaomiPropRequest(BaseModel):
    prop: str
    value: Optional[Any] = None


class XiaomiActionRequest(BaseModel):
    action: str  # key_up / key_down / ... see drivers.xiaomi.REMOTE_KEYS


class WifiConnectRequest(BaseModel):
    ssid: str
    password: str = ""   # empty for open networks


class WifiRadioRequest(BaseModel):
    on: bool


class BluetoothPowerRequest(BaseModel):
    on: bool


class BleProvisionRequest(BaseModel):
    ssid: str
    password: str = ""   # empty for open networks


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


class WsTimeSeriesPoint(BaseModel):
    """One slot update for the 24h rolling chart. Sent every simulator
    tick per room so clients can append without re-downloading the full
    history."""
    kind: Literal["time_series_point"] = "time_series_point"
    room_id: str = Field(alias="roomId")
    t: float
    power_w: float = Field(alias="powerW")
    pm25: float

    model_config = {"populate_by_name": True}


class WsCostUpdate(BaseModel):
    """Fresh cost/carbon summary. Rate-limited to once per minute."""
    kind: Literal["cost_update"] = "cost_update"
    cost: CostSummary


class WsDeviceUsageUpdate(BaseModel):
    """Periodic replay of per-device on-time counters (every ~30 s)."""
    kind: Literal["device_usage_update"] = "device_usage_update"
    usage: List[DeviceUsage]


class WsSecurityModeChanged(BaseModel):
    kind: Literal["security_mode_changed"] = "security_mode_changed"
    mode: SecurityMode


class WsTimerUpdate(BaseModel):
    """Full timer list replay on every create/cancel/fire. Simpler than
    shipping individual create/delete frames."""
    kind: Literal["timer_update"] = "timer_update"
    timers: List[Timer]


class WsMotionEvent(BaseModel):
    kind: Literal["motion_event"] = "motion_event"
    event: MotionEvent


class WsTodoUpdate(BaseModel):
    kind: Literal["todo_update"] = "todo_update"
    todos: List[Todo]


class WsFamilyUpdate(BaseModel):
    kind: Literal["family_update"] = "family_update"
    family: List[FamilyMember]


# Discriminated union helper for parsing inbound frames if we add any
WsFrame = (
    WsHello
    | WsDeviceUpdate
    | WsSceneActivated
    | WsTelemetryUpdate
    | WsAutomationUpdate
    | WsActivityAppend
    | WsMusicUpdate
    | WsTimeSeriesPoint
    | WsCostUpdate
    | WsDeviceUsageUpdate
    | WsSecurityModeChanged
    | WsTimerUpdate
    | WsMotionEvent
    | WsTodoUpdate
    | WsFamilyUpdate
)


# ---------------------------------------------------------------------------
# Phase 9: AR remote terminal — projected/slim schemas for the A7Z eyewear.
#
# The glasses are a wearable remote-control surface, not a dashboard: they
# render a thin slice of state (room temp/humidity, device on/off, scene
# list, current alert, ASR line, security mode) and post simple control
# ops back. The full Snapshot above is ~10 KB; the projected ArSnapshot
# stays under ~2 KB so updates are cheap on the eyewear's WiFi/BLE links.
# Backend keeps a single source of truth — these models are *views* over
# the existing StateStore, not separate state.
# ---------------------------------------------------------------------------

class ArDevice(BaseModel):
    """Slim device view — drops numeric value/min/max/unit, keeps only
    what the eyewear renders (on/off + display label)."""
    id: str
    room_id: str = Field(alias="roomId")
    name: str
    type: str
    on: bool
    value_label: str = Field(alias="valueLabel")

    model_config = {"populate_by_name": True}


class ArRoomTelemetry(BaseModel):
    """Slim telemetry view — temperature + humidity only.

    Room name is denormalised in here so the eyewear can render a card
    without needing the rooms[] array for lookup."""
    room_id: str = Field(alias="roomId")
    name: str
    temperature: float  # °C
    humidity: float  # %

    model_config = {"populate_by_name": True}


class ArScene(BaseModel):
    """Scene quick-pick entry — id + name only (color/icon dropped)."""
    id: str
    name: str


class ArAlert(BaseModel):
    """Promoted alert for the eyewear. Synthesised from ActivityEvent /
    MotionEvent at projection time; the backend keeps no separate alert
    table yet (Phase 9.1)."""
    id: int
    timestamp: float
    severity: Literal["info", "warn", "critical"]
    title: str
    subtitle: str = ""


class ArSnapshot(BaseModel):
    """Initial-load payload for the AR client.

    Returned by GET /api/ar/snapshot and embedded inside the first WS
    `hello` frame so a fresh client never needs a second round-trip."""
    rooms: List[ArRoomTelemetry]
    devices: List[ArDevice]
    scenes: List[ArScene]
    security_mode: SecurityMode = Field(alias="securityMode")
    recent_alerts: List[ArAlert] = Field(alias="recentAlerts", default_factory=list)
    asr: str = ""
    revision: int

    model_config = {"populate_by_name": True}


# ---- AR WS frames (slimmed projections of WsHello/WsDeviceUpdate/etc) ----

class ArWsHello(BaseModel):
    kind: Literal["hello"] = "hello"
    snapshot: ArSnapshot


class ArWsDeviceUpdate(BaseModel):
    kind: Literal["device_update"] = "device_update"
    device: ArDevice


class ArWsTelemetryBrief(BaseModel):
    """Whole-rooms tick at telemetry-update cadence (~5 s).

    Cheaper than streaming per-field deltas; the AR view just rebinds
    the list each tick."""
    kind: Literal["telemetry_brief"] = "telemetry_brief"
    rooms: List[ArRoomTelemetry]


class ArWsAlert(BaseModel):
    kind: Literal["alert"] = "alert"
    alert: ArAlert


class ArWsAsr(BaseModel):
    kind: Literal["asr"] = "asr"
    text: str


class ArWsSecurityMode(BaseModel):
    kind: Literal["security_mode"] = "security_mode"
    mode: SecurityMode


class ArWsSceneActivated(BaseModel):
    """Echo for optimistic UI — the glasses unhighlight the pending
    scene tile when this lands."""
    kind: Literal["scene_activated"] = "scene_activated"
    scene_id: str = Field(alias="sceneId")

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# Phase 10: Dynamic device protocol — A7Z Steam-Big-Picture UI.
#
# Phase 9's ArDevice is a slim view (on/off + label) suited to the
# eyewear's overlay HUD.  The A7Z Big-Picture surface renders a full
# device-tile grid that the user can browse with a gamepad, so it also
# needs value range, capabilities, and unit so it can draw sliders and
# color pickers without an extra round-trip.
#
# Four new WS event kinds are added on top of the Phase 9 channel:
#   inventory      — full device list with metadata; sent on connect and
#                    after any device-set membership change.
#   device_added   — single new device (full metadata).
#   device_removed — id of a removed device.
#   device_changed — id + mutable fields only (on/value/label); no layout
#                    change; ≤10 Hz per device.
#
# The existing ArWsDeviceUpdate / ArWsHello / ArWsTelemetryBrief / etc.
# frames are untouched — the Phase 9 overlay consumes them and ignores
# the new kinds, so backward compat is preserved.
# ---------------------------------------------------------------------------

class ArDeviceMeta(BaseModel):
    """Full device metadata for the A7Z tile grid.

    Extends the slim ArDevice with value range, capabilities list, and
    unit so the client can render sliders, color pickers, and range labels
    without knowing device type ahead of time.

    `capabilities` is a free list of string tokens the client uses to
    decide which controls to show.  Current vocabulary:
        toggle      — has an on/off switch
        brightness  — value is a brightness level (value_min..value_max)
        color       — device supports RGB color (future Phase 10.1)
        temperature — value is a setpoint in °C
        volume      — value is a volume level
    """
    id: str
    name: str
    room_id: str = Field(alias="roomId")
    type: str  # light | ac | tv | curtain | fan | ...
    capabilities: List[str] = Field(default_factory=list)
    value_min: float = Field(alias="valueMin", default=0.0)
    value_max: float = Field(alias="valueMax", default=100.0)
    unit: str = ""
    # Mutable state — refreshed by device_changed frames, not re-inventory
    value_label: str = Field(alias="valueLabel", default="")
    on: bool = False
    value: float = 0.0

    model_config = {"populate_by_name": True}


class ArInventory(BaseModel):
    """Versioned snapshot of the full device roster.

    `revision` matches the StateStore's snapshot revision at the moment
    of projection.  Clients that cache the inventory should store the
    revision and skip re-render if they receive the same value again
    (e.g. after a transient reconnect without intervening device changes).
    """
    devices: List[ArDeviceMeta]
    revision: int
    ts: float  # unix seconds when this inventory was projected


class ArWsInventory(BaseModel):
    """Full inventory push — sent on connect (before hello) and after any
    device-set membership change (add/remove burst)."""
    kind: Literal["inventory"] = "inventory"
    inventory: ArInventory


class ArWsDeviceAdded(BaseModel):
    """Single device added to the roster.

    The client should append the device to its in-memory list and
    trigger a tile-grid relayout."""
    kind: Literal["device_added"] = "device_added"
    device: ArDeviceMeta


class ArWsDeviceRemoved(BaseModel):
    """Single device removed from the roster.

    The client should drop the device by id, relayout the grid, and
    collapse focus to the nearest neighbour tile."""
    kind: Literal["device_removed"] = "device_removed"
    device_id: str = Field(alias="deviceId")

    model_config = {"populate_by_name": True}


class ArWsDeviceChanged(BaseModel):
    """Slim mutable-state update — id + on/value/label only.

    No layout change; the client mutates the tile in-place.  Sent in
    parallel with the legacy ArWsDeviceUpdate frame so clients that have
    migrated to the Phase 10 contract can use this one and discard the
    older frame if both arrive for the same id in the same tick."""
    kind: Literal["device_changed"] = "device_changed"
    device_id: str = Field(alias="deviceId")
    on: bool
    value: float
    value_label: str = Field(alias="valueLabel", default="")

    model_config = {"populate_by_name": True}


# Discriminated union — includes all Phase 9 variants plus the four new
# Phase 10 kinds.  Code that already annotates with ArWsFrame picks up
# the new variants automatically.
ArWsFrame = (
    ArWsHello
    | ArWsDeviceUpdate
    | ArWsTelemetryBrief
    | ArWsAlert
    | ArWsAsr
    | ArWsSecurityMode
    | ArWsSceneActivated
    | ArWsInventory       # Phase 10
    | ArWsDeviceAdded     # Phase 10
    | ArWsDeviceRemoved   # Phase 10
    | ArWsDeviceChanged   # Phase 10
)


# ---- Control request (unified inbound op from the AR glasses) ----

class ArControlRequest(BaseModel):
    """Single inbound control op from the eyewear.

    The glasses post one of these to /api/ar/control rather than knowing
    every per-domain route — keeps the wire surface tiny and lets the
    backend evolve internal endpoints without re-flashing the AR side.
    """
    op: Literal[
        "scene",          # id = scene_id
        "device_toggle",  # id = device_id
        "device_value",   # id = device_id; value required
        "security_mode",  # mode required (id ignored)
        "alert_ack",      # id = str(alert_id); advisory in Phase 9
    ]
    id: str = ""
    value: Optional[float] = None
    mode: Optional[SecurityMode] = None
