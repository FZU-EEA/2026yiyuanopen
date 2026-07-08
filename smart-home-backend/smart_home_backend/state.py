"""Central state store: rooms + devices + scenes, with JSON persistence
and a tiny pub-sub for WebSocket broadcasting.

Single source of truth: this module owns the canonical Room / DeviceState
objects. The REST handlers ask it to mutate; it routes the mutation
through the device's Driver, then notifies all WebSocket subscribers.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from .config import BackendConfig, SensorBinding, load_config
from .drivers import Driver, HassDriver, InMemoryDriver, MqttDriver
from .models import (
    ActivityEvent,
    Automation,
    CostSummary,
    DeviceState,
    DeviceUsage,
    FamilyMember,
    Favorite,
    MotionEvent,
    NowPlaying,
    Room,
    RoomTelemetry,
    RoomTimeSeries,
    Scene,
    SecurityMode,
    Snapshot,
    Telemetry,
    TimeSeriesPoint,
    Timer,
    Todo,
    Weather,
    WsActivityAppend,
    WsAutomationUpdate,
    WsCostUpdate,
    WsDeviceUpdate,
    WsDeviceUsageUpdate,
    WsFamilyUpdate,
    WsHello,
    WsMotionEvent,
    WsMusicUpdate,
    WsSceneActivated,
    WsSecurityModeChanged,
    WsTelemetryUpdate,
    WsTimerUpdate,
    WsTodoUpdate,
)
from . import seed


# A Subscriber callback receives a JSON-serialised string ready to send.
Subscriber = Callable[[str], Awaitable[None]]


# ---------------------------------------------------------------------------
# Time-series ring buffer
# ---------------------------------------------------------------------------

class _TimeSeriesBuffer:
    """Fixed-size wall-clock-indexed ring buffer.

    Every `slot_seconds` window gets exactly one slot. `append()` at
    time `t` overwrites the slot for window `int(t / slot_seconds) %
    slots`, so a steady stream of appends naturally rolls forward
    without any compaction logic.

    Default configuration: 144 slots × 600 s = 24 hours at 10-minute
    resolution. That's plenty for a smooth chart and keeps the JSON
    payload small.
    """

    def __init__(self, slots: int = 144, slot_seconds: float = 600.0):
        self.slots = slots
        self.slot_seconds = slot_seconds
        self.points: list[Optional[tuple[float, float]]] = [None] * slots

    def append(self, t: float, v: float) -> None:
        idx = int(t // self.slot_seconds) % self.slots
        # Quantize t to the slot start so the chart x-axis aligns.
        slot_start = (int(t // self.slot_seconds)) * self.slot_seconds
        self.points[idx] = (slot_start, v)

    def chronological(self) -> list[TimeSeriesPoint]:
        """Return points ordered oldest-first, stripping Nones and any
        entry older than `slots * slot_seconds` seconds."""
        now = time.time()
        cutoff = now - self.slots * self.slot_seconds
        out = [
            TimeSeriesPoint(t=p[0], v=p[1])
            for p in self.points
            if p is not None and p[0] >= cutoff
        ]
        out.sort(key=lambda pt: pt.t)
        return out


class StateStore:
    def __init__(self, persist_path: Path):
        self.persist_path = persist_path
        self._rooms: list[Room] = []
        self._scenes: list[Scene] = []
        self._automations: list[Automation] = []
        self._automation_index: dict[str, Automation] = {}
        self._device_index: dict[str, tuple[Room, DeviceState]] = {}
        self._scene_index: dict[str, Scene] = {}
        self._drivers: dict[str, Driver] = {}
        self._scene_actions: dict[str, dict] = {}
        self._revision: int = 0
        self._lock = asyncio.Lock()
        self._subscribers: set[Subscriber] = set()
        self._telemetry: Telemetry = seed.default_telemetry()
        self._simulator_task: asyncio.Task | None = None
        # ---- new in Phase C: activity log, music player, favorites ----
        self._favorites: list[Favorite] = []
        self._now_playing: NowPlaying = seed.default_now_playing()
        self._music_catalog: list[NowPlaying] = seed.music_catalog()
        self._music_index: int = 0
        # Bounded ring buffer of most recent events. 50 is plenty to
        # fill a sidebar timeline without blowing up the snapshot size.
        self._activity: deque[ActivityEvent] = deque(maxlen=50)
        self._next_activity_id: int = 1
        # Drives the music_update ticker while `playing` is true.
        self._music_task: asyncio.Task | None = None
        # Dedupe noisy slider events: maps device_id -> last value we
        # wrote into the activity log.
        self._last_logged_value: dict[str, float] = {}
        # ---- Phase B: real-device bindings (optional) ----
        # `_config` is empty by default; populated by `load()` if a
        # `devices.yaml` is found. `_mqtt_bus` stays None when the
        # config has no MQTT section. `_real_metrics` lists which
        # (room_id, metric) pairs are being fed by real MQTT sensors
        # so the simulator skips drifting them.
        self._config: BackendConfig = BackendConfig()
        self._mqtt_bus: Any = None  # _MqttBus | None
        self._real_metrics: dict[str, set[str]] = {}
        self._sensor_bindings: list[SensorBinding] = []
        self._mqtt_inbound_started: bool = False
        # ---- Phase D state ----
        # 24h rolling history per room, one buffer per (room, metric).
        self._power_history: dict[str, _TimeSeriesBuffer] = {}
        self._pm25_history: dict[str, _TimeSeriesBuffer] = {}
        # Per-device on-time accounting: device_id → seconds accumulated
        # since midnight. `_device_on_since` tracks when each currently-on
        # device went on, so we can flush partial segments into the
        # accumulator.
        self._device_on_seconds: dict[str, float] = {}
        self._device_on_since: dict[str, float] = {}
        # Electricity tariff rate (¥ / kWh). Flat rate for now; tiered
        # / TOU would go here too.
        self._rate_yuan_per_kwh: float = 0.56
        # Security arm/disarm mode.
        self._security_mode: SecurityMode = "disarm"
        # Active auto-off/auto-on timers.
        self._timers: dict[str, Timer] = {}
        self._next_timer_id: int = 1
        self._timer_task: asyncio.Task | None = None
        # Family presence (seeded from seed.default_family()).
        self._family: list[FamilyMember] = []
        # TODO list.
        self._todos: list[Todo] = []
        self._next_todo_id: int = 1
        # Motion / doorbell event ring buffer (bounded).
        self._recent_motion: deque[MotionEvent] = deque(maxlen=20)
        self._next_motion_id: int = 1
        # Midnight rollover: stored YYYYMMDD of the last rollover so
        # we only reset daily counters once per local day.
        self._last_midnight_day: int = 0
        # Track the last cost-update broadcast so we can rate-limit
        # to ~1 frame/minute.
        self._last_cost_broadcast: float = 0.0
        self._last_usage_broadcast: float = 0.0

    # -----------------------------------------------------------------
    # Lifecycle
    # -----------------------------------------------------------------
    def load(self) -> None:
        """Load state from disk if present, otherwise seed defaults."""
        if self.persist_path.exists():
            try:
                data = json.loads(self.persist_path.read_text())
                self._rooms = [Room.model_validate(r) for r in data["rooms"]]
                self._scenes = [Scene.model_validate(s) for s in data["scenes"]]
                # Automations may be missing from old-format state.json
                self._automations = [
                    Automation.model_validate(a)
                    for a in data.get("automations", [])
                ] or seed.default_automations()
                self._revision = int(data.get("revision", 0))
            except Exception as e:  # noqa: BLE001
                print(f"[state] failed to load {self.persist_path}: {e}; seeding")
                self._rooms = seed.default_rooms()
                self._scenes = seed.default_scenes()
                self._automations = seed.default_automations()
        else:
            self._rooms = seed.default_rooms()
            self._scenes = seed.default_scenes()
            self._automations = seed.default_automations()

        self._reindex()
        self._scene_actions = seed.scene_actions()
        # Phase D — per-room time-series buffers, one per tracked metric.
        for r in self._rooms:
            self._power_history[r.id] = _TimeSeriesBuffer()
            self._pm25_history[r.id] = _TimeSeriesBuffer()
        # Phase D — family presence + TODO list seeds.
        self._family = seed.default_family()
        self._todos = seed.default_todos()
        self._next_todo_id = max((t.id for t in self._todos), default=0) + 1
        # Phase D — start on-time tracking for devices that are already on.
        now = time.time()
        for dev_id, (_room, dev) in self._device_index.items():
            self._device_on_seconds[dev_id] = 0.0
            if dev.on:
                self._device_on_since[dev_id] = now
        self._last_midnight_day = time.localtime(now).tm_yday
        # Favorites are hard-coded seed for now (no UI to edit them yet).
        # They reference device ids that must exist in _device_index;
        # unknown ones are silently dropped to stay robust across
        # seed refactors.
        self._favorites = [
            f for f in seed.default_favorites()
            if f.device_id in self._device_index
        ]
        self._append_activity(
            category="system",
            title="系统启动",
            subtitle=f"加载 {len(self._device_index)} 台设备 · {len(self._scenes)} 个场景",
            icon="info",
            broadcast=False,
        )

        # Phase B: per-device driver routing from devices.yaml.
        #
        # Default is always the in-memory simulator (Phase A behavior).
        # If devices.yaml is present, we walk the binding list and
        # swap individual devices to MqttDriver / HassDriver. Anything
        # not mentioned in the config stays on InMemoryDriver, and the
        # simulator continues to own its state — real + simulated
        # devices coexist in the same snapshot.
        self._config = load_config()
        # Merge `extra_rooms` / `extra_devices` from the config into
        # the in-memory seed so the user can add completely new rooms
        # and devices without touching seed.py. This must happen
        # BEFORE the driver-assignment loop below so the extras can
        # also be pointed at real hardware in the same config.
        self._merge_extras_from_config()
        self._sensor_bindings = list(self._config.sensors)
        # (room_id, metric) pairs that are being fed by real MQTT
        # sensors. The room simulator checks this set before drifting
        # each individual field.
        self._real_metrics = {}
        for s in self._sensor_bindings:
            self._real_metrics.setdefault(s.room, set()).add(s.metric)

        # Build one shared _MqttBus up front if anything needs MQTT.
        # Lazy import so Phase A boots even without aiomqtt installed.
        if self._config.needs_mqtt():
            from .drivers import _MqttBus
            m = self._config.mqtt
            assert m is not None  # guaranteed by needs_mqtt()
            self._mqtt_bus = _MqttBus(
                host=m.host,
                port=m.port,
                username=m.username,
                password=m.password,
                client_id=m.client_id,
            )
        else:
            self._mqtt_bus = None

        binding_by_id = {b.id: b for b in self._config.devices}
        n_memory = n_mqtt = n_hass = 0
        for dev_id in self._device_index:
            binding = binding_by_id.get(dev_id)
            if binding is None or binding.driver == "memory":
                self._drivers[dev_id] = InMemoryDriver()
                n_memory += 1
                continue
            if binding.driver == "mqtt":
                if self._mqtt_bus is None or not binding.set_topic:
                    print(
                        f"[state] {dev_id}: mqtt binding missing bus/set_topic;"
                        " falling back to simulator"
                    )
                    self._drivers[dev_id] = InMemoryDriver()
                    n_memory += 1
                    continue
                self._drivers[dev_id] = MqttDriver(
                    bus=self._mqtt_bus,
                    set_topic=binding.set_topic,
                    state_topic=binding.state_topic,
                    protocol=binding.protocol,
                )
                n_mqtt += 1
                continue
            if binding.driver == "hass":
                if self._config.hass is None or not binding.entity:
                    print(
                        f"[state] {dev_id}: hass binding missing config/entity;"
                        " falling back to simulator"
                    )
                    self._drivers[dev_id] = InMemoryDriver()
                    n_memory += 1
                    continue
                self._drivers[dev_id] = HassDriver(
                    base_url=self._config.hass.base_url,
                    token=self._config.hass.token,
                    entity_id=binding.entity,
                )
                n_hass += 1
                continue
            # Unknown driver string — safest default
            self._drivers[dev_id] = InMemoryDriver()
            n_memory += 1

        print(
            f"[state] drivers: memory={n_memory} mqtt={n_mqtt} hass={n_hass}"
            f" · real sensor metrics: {self._real_metrics or '(none, simulator drives all)'}"
        )

    def _reindex(self) -> None:
        self._device_index.clear()
        for room in self._rooms:
            for dev in room.devices:
                self._device_index[dev.id] = (room, dev)
        self._scene_index = {s.id: s for s in self._scenes}
        self._automation_index = {a.id: a for a in self._automations}

    def _merge_extras_from_config(self) -> None:
        """Inject `extra_rooms` and `extra_devices` from devices.yaml
        into the live room/device lists.

        Called once during `load()` after the seed has been reindexed.
        Extras that collide with existing seed ids are skipped with a
        warning so a config-file typo never wipes out a real device.
        """
        # Extra rooms first — they may be targets of extra_devices.
        now = time.time()
        for extra_room in self._config.extra_rooms:
            if extra_room.id in (r.id for r in self._rooms):
                print(f"[state] extra_room {extra_room.id!r}: id already exists, skipping")
                continue
            self._rooms.append(Room(
                id=extra_room.id,
                name=extra_room.name,
                devices=[],
            ))
            # Also seed a neutral RoomTelemetry record so the simulator
            # picks the new room up on its next tick. Without this,
            # `_tick_rooms` would never produce values for the new room.
            self._telemetry = Telemetry(
                rooms=[*self._telemetry.rooms, RoomTelemetry(
                    roomId=extra_room.id,
                    temperature=24.0,
                    humidity=55.0,
                    powerW=0.0,
                    dailyKwh=0.0,
                    pm25=15.0,
                    co2=600.0,
                    voc=70.0,
                    updatedAt=now,
                )],
                weather=self._telemetry.weather,
            )
            print(f"[state] extra_room added: {extra_room.id} ({extra_room.name})")

        # Extra devices
        for extra in self._config.extra_devices:
            if extra.id in self._device_index:
                print(f"[state] extra_device {extra.id!r}: id already exists, skipping")
                continue
            room = next((r for r in self._rooms if r.id == extra.room), None)
            if room is None:
                print(
                    f"[state] extra_device {extra.id!r}: unknown room "
                    f"{extra.room!r} — add it to extra_rooms first"
                )
                continue
            new_dev = DeviceState(
                id=extra.id,
                name=extra.name,
                type=extra.type,
                on=extra.on,
                value=extra.value,
                min=extra.min,
                max=extra.max,
                unit=extra.unit,
                valueLabel=extra.value_label,
            )
            room.devices.append(new_dev)
            print(f"[state] extra_device added: {extra.id} → {extra.room}")

        # Reindex so the new rooms/devices are findable by the driver
        # loop below.
        if self._config.extra_rooms or self._config.extra_devices:
            self._reindex()

    def _persist(self) -> None:
        """Atomically write rooms+scenes+revision to disk.

        Telemetry is intentionally NOT persisted — it's live simulator
        output that gets regenerated on process start.
        """
        payload = {
            "rooms": [r.model_dump(by_alias=True) for r in self._rooms],
            "scenes": [s.model_dump(by_alias=True) for s in self._scenes],
            "automations": [a.model_dump(by_alias=True) for a in self._automations],
            "revision": self._revision,
        }
        # Atomic rename so a crash mid-write never leaves a half file.
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=self.persist_path.parent,
            prefix=".state-",
            suffix=".json.tmp",
            delete=False,
        ) as tf:
            json.dump(payload, tf, ensure_ascii=False, indent=2)
            tmp_name = tf.name
        os.replace(tmp_name, self.persist_path)

    # -----------------------------------------------------------------
    # Read API
    # -----------------------------------------------------------------
    def snapshot(self) -> Snapshot:
        return Snapshot(
            rooms=self._rooms,
            scenes=self._scenes,
            telemetry=self._telemetry,
            automations=self._automations,
            favorites=self._favorites,
            nowPlaying=self._now_playing,
            recentActivity=list(self._activity),
            timeSeries=self._build_time_series(),
            cost=self._compute_cost(),
            deviceUsage=self._compute_device_usage(),
            timers=list(self._timers.values()),
            securityMode=self._security_mode,
            family=list(self._family),
            todos=list(self._todos),
            recentMotion=list(self._recent_motion),
            revision=self._revision,
        )

    # -----------------------------------------------------------------
    # Phase D read helpers
    # -----------------------------------------------------------------
    def _build_time_series(self) -> list[RoomTimeSeries]:
        out: list[RoomTimeSeries] = []
        for r in self._rooms:
            out.append(RoomTimeSeries(
                roomId=r.id,
                powerW=self._power_history[r.id].chronological()
                    if r.id in self._power_history else [],
                pm25=self._pm25_history[r.id].chronological()
                    if r.id in self._pm25_history else [],
            ))
        return out

    def _compute_cost(self) -> CostSummary:
        total_kwh = sum(rt.daily_kwh for rt in self._telemetry.rooms)
        yuan = total_kwh * self._rate_yuan_per_kwh
        # 0.5366 kg CO₂/kWh — 2022 China national grid emission factor.
        co2 = total_kwh * 0.5366
        return CostSummary(
            todayKwh=round(total_kwh, 3),
            todayYuan=round(yuan, 2),
            rateYuanPerKwh=self._rate_yuan_per_kwh,
            co2Kg=round(co2, 3),
        )

    def _compute_device_usage(self) -> list[DeviceUsage]:
        """Snapshot-time read: for currently-on devices, add the
        partial segment since they last went on so the numbers
        reflect live on-time without waiting for the next toggle.
        """
        now = time.time()
        out: list[DeviceUsage] = []
        for dev_id, secs in self._device_on_seconds.items():
            live = secs
            start = self._device_on_since.get(dev_id)
            if start is not None:
                live += max(0.0, now - start)
            out.append(DeviceUsage(
                deviceId=dev_id,
                onSecondsToday=round(live, 1),
            ))
        return out

    def telemetry(self) -> Telemetry:
        return self._telemetry

    def find_device(self, device_id: str) -> tuple[Room, DeviceState]:
        if device_id not in self._device_index:
            raise KeyError(device_id)
        return self._device_index[device_id]

    def find_scene(self, scene_id: str) -> Scene:
        if scene_id not in self._scene_index:
            raise KeyError(scene_id)
        return self._scene_index[scene_id]

    def favorites(self) -> list[Favorite]:
        return list(self._favorites)

    def now_playing(self) -> NowPlaying:
        return self._now_playing

    def recent_activity(self) -> list[ActivityEvent]:
        return list(self._activity)

    # -----------------------------------------------------------------
    # Activity log
    # -----------------------------------------------------------------
    def _append_activity(
        self,
        *,
        category: str,
        title: str,
        subtitle: str,
        icon: str,
        broadcast: bool = True,
    ) -> ActivityEvent:
        """Append one event to the bounded ring buffer.

        Called from every mutation path so the Timeline view in the
        UI always reflects what just happened. `broadcast` is accepted
        only for API symmetry with callers that can't await; the actual
        websocket push is done by `_broadcast_activity` which mutation
        methods await explicitly. During `load()` there is no running
        loop, so we simply skip pushing (no subscribers exist yet).
        """
        ev = ActivityEvent(
            id=self._next_activity_id,
            timestamp=time.time(),
            category=category,  # type: ignore[arg-type]
            title=title,
            subtitle=subtitle,
            icon=icon,
        )
        self._next_activity_id += 1
        self._activity.appendleft(ev)  # newest first
        return ev

    async def _broadcast_activity(self, ev: ActivityEvent) -> None:
        await self._broadcast(
            WsActivityAppend(event=ev).model_dump_json(by_alias=True)
        )

    # -----------------------------------------------------------------
    # Phase D: per-device on-time accounting
    # -----------------------------------------------------------------
    def _account_on_time_transition(
        self, device_id: str, prev_on: bool, new_on: bool,
    ) -> None:
        """Flush a partial on-segment when a device toggles.

        Called inside the StateStore lock by every mutation path that
        can change a device's power state (`toggle_device`,
        `set_value` with `turn_on_if_needed`, `activate_scene`, and
        the Phase B MQTT state-topic listener).

        The accounting model is simple:
          * when a device goes off, compute `now - on_since` and add
            to `_device_on_seconds`.
          * when a device goes on, stamp `on_since = now`.
          * when prev and new agree, do nothing (no-op path).
        """
        if prev_on == new_on:
            return
        now = time.time()
        if prev_on and not new_on:
            start = self._device_on_since.pop(device_id, None)
            if start is not None:
                self._device_on_seconds[device_id] = \
                    self._device_on_seconds.get(device_id, 0.0) + max(0.0, now - start)
        elif new_on and not prev_on:
            self._device_on_since[device_id] = now

    # -----------------------------------------------------------------
    # Phase D: security mode
    # -----------------------------------------------------------------
    async def set_security_mode(self, mode: SecurityMode) -> SecurityMode:
        async with self._lock:
            if self._security_mode == mode:
                return mode
            self._security_mode = mode
            await self._broadcast(
                WsSecurityModeChanged(mode=mode).model_dump_json(by_alias=True)
            )
            ev = self._append_activity(
                category="system",
                title=f"安防模式：{_SECURITY_MODE_LABEL.get(mode, mode)}",
                subtitle="已全局生效",
                icon="shield",
            )
            await self._broadcast_activity(ev)
            return mode

    # -----------------------------------------------------------------
    # Phase D: timers
    # -----------------------------------------------------------------
    async def create_timer(
        self,
        device_id: str,
        action: str,
        seconds_from_now: float,
        label: str = "",
    ) -> Timer:
        if device_id not in self._device_index:
            raise KeyError(device_id)
        if action not in ("on", "off"):
            raise ValueError(f"bad action: {action}")
        if seconds_from_now <= 0:
            raise ValueError("seconds_from_now must be > 0")
        async with self._lock:
            now = time.time()
            tid = f"t{self._next_timer_id}"
            self._next_timer_id += 1
            timer = Timer(
                id=tid,
                deviceId=device_id,
                action=action,  # type: ignore[arg-type]
                scheduledAt=now + seconds_from_now,
                createdAt=now,
                label=label,
            )
            self._timers[tid] = timer
            await self._broadcast(
                WsTimerUpdate(timers=list(self._timers.values()))
                .model_dump_json(by_alias=True)
            )
            _room, dev = self._device_index[device_id]
            ev = self._append_activity(
                category="system",
                title=f"定时 {action}：{dev.name}",
                subtitle=f"{int(seconds_from_now)} 秒后生效",
                icon="timer",
            )
            await self._broadcast_activity(ev)
            self._ensure_timer_task()
            return timer

    async def cancel_timer(self, timer_id: str) -> None:
        async with self._lock:
            if timer_id not in self._timers:
                raise KeyError(timer_id)
            self._timers.pop(timer_id)
            await self._broadcast(
                WsTimerUpdate(timers=list(self._timers.values()))
                .model_dump_json(by_alias=True)
            )

    def _ensure_timer_task(self) -> None:
        if self._timer_task is None or self._timer_task.done():
            self._timer_task = asyncio.create_task(self._timer_loop())

    async def _timer_loop(self) -> None:
        """Wake every second and fire any timer whose scheduled_at has
        passed. Uses toggle_device / set_value indirectly by calling
        apply_on directly on the driver.
        """
        while True:
            try:
                await asyncio.sleep(1.0)
                now = time.time()
                fired: list[Timer] = []
                for tid, timer in list(self._timers.items()):
                    if timer.scheduled_at <= now:
                        fired.append(timer)
                for timer in fired:
                    try:
                        await self._fire_timer(timer)
                    except Exception as e:  # noqa: BLE001
                        print(f"[timer] {timer.id} fire error: {e}")
                    finally:
                        async with self._lock:
                            self._timers.pop(timer.id, None)
                if fired:
                    await self._broadcast(
                        WsTimerUpdate(timers=list(self._timers.values()))
                        .model_dump_json(by_alias=True)
                    )
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"[timer] loop error: {e}")

    async def _fire_timer(self, timer: Timer) -> None:
        """Apply a timer's action and record an activity event."""
        if timer.device_id not in self._device_index:
            return
        room, dev = self._device_index[timer.device_id]
        driver = self._drivers[timer.device_id]
        target_on = timer.action == "on"
        async with self._lock:
            prev_on = dev.on
            if prev_on != target_on:
                dev.on = await driver.apply_on(dev, target_on)
                self._account_on_time_transition(timer.device_id, prev_on, dev.on)
                self._revision += 1
                await self._broadcast_device(room, dev)
            ev = self._append_activity(
                category="automation",
                title=f"定时触发：{dev.name} {'开启' if target_on else '关闭'}",
                subtitle=f"{room.name}",
                icon="timer",
            )
            await self._broadcast_activity(ev)

    # -----------------------------------------------------------------
    # Phase D: todos
    # -----------------------------------------------------------------
    async def add_todo(self, text: str) -> Todo:
        async with self._lock:
            now = time.time()
            todo = Todo(
                id=self._next_todo_id,
                text=text,
                done=False,
                createdAt=now,
            )
            self._next_todo_id += 1
            self._todos.append(todo)
            await self._broadcast(
                WsTodoUpdate(todos=list(self._todos))
                .model_dump_json(by_alias=True)
            )
            return todo

    async def set_todo_done(self, todo_id: int, done: bool) -> Todo:
        async with self._lock:
            for i, t in enumerate(self._todos):
                if t.id == todo_id:
                    new_t = t.model_copy(update={"done": done})
                    self._todos[i] = new_t
                    await self._broadcast(
                        WsTodoUpdate(todos=list(self._todos))
                        .model_dump_json(by_alias=True)
                    )
                    return new_t
            raise KeyError(todo_id)

    async def delete_todo(self, todo_id: int) -> None:
        async with self._lock:
            new_list = [t for t in self._todos if t.id != todo_id]
            if len(new_list) == len(self._todos):
                raise KeyError(todo_id)
            self._todos = new_list
            await self._broadcast(
                WsTodoUpdate(todos=list(self._todos))
                .model_dump_json(by_alias=True)
            )

    # -----------------------------------------------------------------
    # Phase D: family presence
    # -----------------------------------------------------------------
    async def set_family_presence(
        self, member_id: str, present: bool,
    ) -> FamilyMember:
        fire_scene: str | None = None       # 全家进/出翻转时联动的场景(锁外执行,避免自锁)
        result: FamilyMember | None = None
        async with self._lock:
            for i, m in enumerate(self._family):
                if m.id == member_id:
                    before_any = any(fm.present for fm in self._family)
                    new_m = m.model_copy(update={"present": present})
                    self._family[i] = new_m
                    after_any = any(fm.present for fm in self._family)
                    await self._broadcast(
                        WsFamilyUpdate(family=list(self._family))
                        .model_dump_json(by_alias=True)
                    )
                    ev = self._append_activity(
                        category="system",
                        title=f"{m.name} {'已回家' if present else '已离开'}",
                        subtitle=m.role or "家人",
                        icon="person",
                    )
                    await self._broadcast_activity(ev)
                    # 摄像头识别进/出 → 全家在场翻转时联动场景(受自动化开关控制):
                    #   没人→有人(第一个人回家):回家场景 arrive_home
                    #   有人→没人(最后一个人出门):离家场景 leave_home
                    if not before_any and after_any and self._auto_on("arrive_home", True):
                        fire_scene = "home"
                    elif before_any and not after_any and self._auto_on("leave_home", True):
                        fire_scene = "away"
                    result = new_m
                    break
            if result is None:
                raise KeyError(member_id)
        if fire_scene:
            try:
                await self.activate_scene(fire_scene)
            except Exception:  # noqa: BLE001  home/away 恒存在,防御性兜底
                pass
        return result

    def _auto_on(self, auto_id: str, default: bool) -> bool:
        """自动化开关状态;不存在则用 default(便于新逻辑在旧 state 上也生效)。"""
        a = self._automation_index.get(auto_id)
        return a.enabled if a is not None else default

    # -----------------------------------------------------------------
    # Mutations
    # -----------------------------------------------------------------
    async def toggle_device(self, device_id: str) -> DeviceState:
        async with self._lock:
            room, dev = self.find_device(device_id)
            driver = self._drivers[device_id]
            prev_on = dev.on
            new_on = await driver.apply_on(dev, not dev.on)
            dev.on = new_on
            self._account_on_time_transition(device_id, prev_on, new_on)
            self._revision += 1
            self._persist()
            await self._broadcast_device(room, dev)
            ev = self._append_activity(
                category="device",
                title=f"{dev.name} 已{'开启' if dev.on else '关闭'}",
                subtitle=f"{room.name}",
                icon=_device_icon(dev.type),
            )
            await self._broadcast_activity(ev)
            return dev

    async def set_value(
        self,
        device_id: str,
        value: float,
        turn_on_if_needed: bool = False,
    ) -> DeviceState:
        async with self._lock:
            room, dev = self.find_device(device_id)
            driver = self._drivers[device_id]
            new_value = await driver.apply_value(dev, value)
            dev.value = new_value
            if turn_on_if_needed and not dev.on:
                prev_on = dev.on
                dev.on = await driver.apply_on(dev, True)
                self._account_on_time_transition(device_id, prev_on, dev.on)
            self._revision += 1
            self._persist()
            await self._broadcast_device(room, dev)
            # Only log value changes when they're 'meaningful' — skip
            # the dense stream when a slider is being dragged. UI calls
            # set_value many times per second, so we dedupe: only record
            # when >= 5 units away from the previous logged value.
            last = self._last_logged_value.get(device_id)
            if last is None or abs(dev.value - last) >= 5.0:
                self._last_logged_value[device_id] = dev.value
                pretty = _format_device_value(dev)
                ev = self._append_activity(
                    category="device",
                    title=f"{dev.name} {pretty}",
                    subtitle=f"{room.name}",
                    icon=_device_icon(dev.type),
                )
                await self._broadcast_activity(ev)
            return dev

    async def set_automation_enabled(
        self, automation_id: str, enabled: bool
    ) -> Automation:
        async with self._lock:
            if automation_id not in self._automation_index:
                raise KeyError(automation_id)
            auto = self._automation_index[automation_id]
            if auto.enabled == enabled:
                return auto
            auto.enabled = enabled
            self._revision += 1
            self._persist()
            await self._broadcast_automation(auto)
            ev = self._append_activity(
                category="automation",
                title=f"自动化 {'启用' if enabled else '停用'}：{auto.name}",
                subtitle=auto.trigger,
                icon="auto",
            )
            await self._broadcast_activity(ev)
            return auto

    async def activate_scene(self, scene_id: str) -> Scene:
        """Run the scene's action map: for each (device_id, action),
        push the requested on/value through that device's driver and
        broadcast a per-device update so any connected client sees
        the chain reaction live.
        """
        async with self._lock:
            scene = self.find_scene(scene_id)
            actions = self._scene_actions.get(scene_id, {})

            for device_id, action in actions.items():
                if device_id not in self._device_index:
                    print(f"[scene {scene_id}] unknown device {device_id}, skipping")
                    continue
                room, dev = self._device_index[device_id]
                driver = self._drivers[device_id]

                if "value" in action:
                    new_value = await driver.apply_value(dev, float(action["value"]))
                    dev.value = new_value
                if "on" in action:
                    prev_on = dev.on
                    new_on = await driver.apply_on(dev, bool(action["on"]))
                    dev.on = new_on
                    self._account_on_time_transition(device_id, prev_on, new_on)

                self._revision += 1
                await self._broadcast_device(room, dev)

            self._revision += 1
            self._persist()
            await self._broadcast_scene(scene)
            ev = self._append_activity(
                category="scene",
                title=f"场景已激活：{scene.name}",
                subtitle=f"{len(actions)} 台设备响应",
                icon="scene",
            )
            await self._broadcast_activity(ev)
            return scene

    # -----------------------------------------------------------------
    # WebSocket pub-sub
    # -----------------------------------------------------------------
    def subscribe(self, callback: Subscriber) -> None:
        self._subscribers.add(callback)

    def unsubscribe(self, callback: Subscriber) -> None:
        self._subscribers.discard(callback)

    async def hello_payload(self) -> str:
        frame = WsHello(snapshot=self.snapshot())
        return frame.model_dump_json(by_alias=True)

    async def _broadcast_device(self, room: Room, dev: DeviceState) -> None:
        frame = WsDeviceUpdate(
            revision=self._revision,
            device=dev,
            room_id=room.id,
        )
        await self._broadcast(frame.model_dump_json(by_alias=True))

    async def _broadcast_scene(self, scene: Scene) -> None:
        frame = WsSceneActivated(
            revision=self._revision,
            scene_id=scene.id,
        )
        await self._broadcast(frame.model_dump_json(by_alias=True))

    async def _broadcast_automation(self, automation: Automation) -> None:
        frame = WsAutomationUpdate(
            revision=self._revision,
            automation=automation,
        )
        await self._broadcast(frame.model_dump_json(by_alias=True))

    async def _broadcast(self, payload: str) -> None:
        # Snapshot the subscriber set so unsubscribe-during-iteration
        # doesn't trip us up.
        for sub in list(self._subscribers):
            try:
                await sub(payload)
            except Exception as e:  # noqa: BLE001
                print(f"[state] subscriber error: {e}")
                self._subscribers.discard(sub)

    # -----------------------------------------------------------------
    # Telemetry simulator — a background asyncio task that drifts the
    # sensor readings on a regular tick so the UI has live, moving
    # values. In Phase B these will be replaced by real sensor inputs
    # (e.g. MQTT subscriptions on sensor topics, 1-Wire readings,
    # smart-plug energy metering) and the simulator just gets switched
    # off by not calling start_simulator().
    # -----------------------------------------------------------------
    async def _simulator_loop(self) -> None:
        """Tick room sensors every 5 s, outdoor weather every 30 s.

        Phase D additions:
          * append latest (power, pm25) reading to each room's 24h
            time-series buffer, broadcast a per-room `time_series_point`
            frame.
          * every ~30 s, broadcast the current per-device usage totals.
          * every ~60 s, broadcast a cost_update frame.
          * check for local-midnight rollover and reset daily_kwh +
            device on-time counters.
          * with a low probability per tick, synthesize a fake motion
            or doorbell event.
        """
        weather_tick = 0
        usage_tick = 0
        cost_tick = 0
        motion_tick = 0
        while True:
            try:
                await asyncio.sleep(5.0)
                self._check_midnight_rollover()
                self._tick_rooms()
                self._tick_time_series()
                weather_tick += 1
                usage_tick += 1
                cost_tick += 1
                motion_tick += 1
                if weather_tick >= 6:
                    self._tick_weather()
                    weather_tick = 0
                # One telemetry_update per 5 s carries all the data
                # the client needs — including enough info to append
                # one time-series point per room. Phase D used to
                # additionally emit 4× WsTimeSeriesPoint frames per
                # tick, but that was 45 % extra frames of pure
                # duplication. Clients now derive time-series points
                # from telemetry_update in data.dart.
                await self._broadcast(
                    WsTelemetryUpdate(telemetry=self._telemetry)
                    .model_dump_json(by_alias=True)
                )
                # Usage totals every ~30 s.
                if usage_tick >= 6:
                    usage_tick = 0
                    await self._broadcast(
                        WsDeviceUsageUpdate(usage=self._compute_device_usage())
                        .model_dump_json(by_alias=True)
                    )
                # Cost every ~60 s.
                if cost_tick >= 12:
                    cost_tick = 0
                    await self._broadcast(
                        WsCostUpdate(cost=self._compute_cost())
                        .model_dump_json(by_alias=True)
                    )
                # Motion event: ~5% chance per 5-s tick.
                if motion_tick >= 2 and random.random() < 0.08:
                    motion_tick = 0
                    await self._maybe_fire_motion_event()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"[simulator] tick error: {e}")

    def _tick_time_series(self) -> None:
        """Append the current power + pm25 reading to each room's
        rolling 24h buffer."""
        now = time.time()
        for rt in self._telemetry.rooms:
            buf_power = self._power_history.get(rt.room_id)
            if buf_power is not None:
                buf_power.append(now, rt.power_w)
            buf_pm25 = self._pm25_history.get(rt.room_id)
            if buf_pm25 is not None:
                buf_pm25.append(now, rt.pm25)

    def _check_midnight_rollover(self) -> None:
        """Reset daily_kwh + device on-time if we crossed local midnight.

        Flush currently-on devices' partial segments first so nothing
        is lost across the boundary — the next accounting window
        starts at `now`.
        """
        now = time.time()
        today = time.localtime(now).tm_yday
        if today == self._last_midnight_day:
            return
        self._last_midnight_day = today
        # Reset per-room daily kWh to 0.
        self._telemetry = Telemetry(
            rooms=[
                rt.model_copy(update={"daily_kwh": 0.0})
                for rt in self._telemetry.rooms
            ],
            weather=self._telemetry.weather,
        )
        # Flush partial segments into yesterday (discarded), then
        # restart today's counters.
        for dev_id, start in list(self._device_on_since.items()):
            # Give credit for any seconds between start and midnight
            # would be nice but is fiddly to compute; we just zero out.
            self._device_on_since[dev_id] = now
        self._device_on_seconds = {k: 0.0 for k in self._device_on_seconds}
        print(f"[state] midnight rollover complete, day={today}")

    async def _maybe_fire_motion_event(self) -> None:
        """Pick a random room + zone and broadcast a fake motion event.

        If the security mode is 'away' or 'sleep', also append a
        high-priority activity-log entry so the UI flashes a banner.
        """
        if not self._rooms:
            return
        # Doorbell ~20% of the time; otherwise generic motion.
        kind = "doorbell" if random.random() < 0.2 else "motion"
        if kind == "doorbell":
            room_id = "living"
            zone = "入户门"
            icon = "doorbell"
            title = "门铃响起"
        else:
            room = random.choice(self._rooms)
            room_id = room.id
            zone_pool = {
                "living": ["沙发区", "玄关", "阳台门"],
                "bedroom": ["床头", "衣柜前"],
                "kitchen": ["操作台", "冰箱前"],
                "study": ["书桌", "门口"],
            }
            zone = random.choice(zone_pool.get(room_id, ["主区"]))
            icon = "motion"
            room_name = next((r.name for r in self._rooms if r.id == room_id), room_id)
            title = f"检测到移动：{room_name}"

        ev_id = self._next_motion_id
        self._next_motion_id += 1
        mev = MotionEvent(
            id=ev_id,
            timestamp=time.time(),
            room=room_id,
            zone=zone,
            kind=kind,  # type: ignore[arg-type]
            previewSeed=random.randint(0, 10_000),
        )
        self._recent_motion.appendleft(mev)
        await self._broadcast(
            WsMotionEvent(event=mev).model_dump_json(by_alias=True)
        )
        # Also append a row to the activity timeline.
        activity = self._append_activity(
            category="system",
            title=title,
            subtitle=zone,
            icon=icon,
        )
        await self._broadcast_activity(activity)

    def _tick_rooms(self) -> None:
        """Drift each room's temperature/humidity/power slightly and
        accumulate daily kWh.

        Per-metric Phase-B override: if a metric for this room appears
        in `_real_metrics`, the simulator leaves the existing value
        untouched and relies on an MQTT inbound callback to refresh
        it. Unspecified metrics keep simulating, so a partial config
        (e.g. only a real thermometer) is valid and intuitive.
        """
        now = time.time()
        new_rooms: list[RoomTelemetry] = []
        for rt in self._telemetry.rooms:
            room_obj = next((r for r in self._rooms if r.id == rt.room_id), None)
            real = self._real_metrics.get(rt.room_id, set())

            # --- temperature ---
            if "temperature" in real:
                temp = rt.temperature
            else:
                temp = rt.temperature + random.gauss(0, 0.08) + (24.0 - rt.temperature) * 0.02
                temp = max(16.0, min(34.0, temp))
            # --- humidity ---
            if "humidity" in real:
                hum = rt.humidity
            else:
                hum = rt.humidity + random.gauss(0, 0.3) + (55.0 - rt.humidity) * 0.02
                hum = max(20.0, min(90.0, hum))
            # --- power_w ---
            if "power_w" in real:
                power = rt.power_w
            else:
                power = 0.0
                if room_obj is not None:
                    for dev in room_obj.devices:
                        if not dev.on:
                            continue
                        power += _nominal_watts(dev)
                power += random.gauss(0, 1.2)
                power = max(0.0, power)

            # --- daily_kwh ---
            # Always accumulate unless the user explicitly overrides
            # daily_kwh too (unusual — typically you'd meter instantaneous
            # power and let the backend integrate).
            if "daily_kwh" in real:
                daily = rt.daily_kwh
            else:
                dt_h = max(0.0, (now - rt.updated_at) / 3600.0)
                daily = rt.daily_kwh + power * dt_h / 1000.0

            # --- pm25 ---
            if "pm25" in real:
                pm25 = rt.pm25
            else:
                kitchen_bias = 6.0 if rt.room_id == "kitchen" else 0.0
                pm25 = rt.pm25 + random.gauss(0, 0.6) + (15.0 + kitchen_bias - rt.pm25) * 0.04
                pm25 = max(2.0, min(180.0, pm25))

            # --- co2 ---
            if "co2" in real:
                co2 = rt.co2
            else:
                active_devices = sum(1 for d in (room_obj.devices if room_obj else []) if d.on)
                co2_target = 520.0 + active_devices * 45.0
                co2 = rt.co2 + random.gauss(0, 6.0) + (co2_target - rt.co2) * 0.05
                co2 = max(380.0, min(2500.0, co2))

            # --- voc ---
            if "voc" in real:
                voc = rt.voc
            else:
                kitchen_bias = 6.0 if rt.room_id == "kitchen" else 0.0
                voc_target = 70.0 + kitchen_bias * 8.0
                voc = rt.voc + random.gauss(0, 3.0) + (voc_target - rt.voc) * 0.04
                voc = max(10.0, min(500.0, voc))

            # --- noise_db ---
            if "noise_db" in real:
                noise = rt.noise_db
            else:
                # Scale with active device count (people around → more noise)
                n_on = sum(1 for d in (room_obj.devices if room_obj else []) if d.on)
                noise_target = 32.0 + n_on * 2.5
                noise = rt.noise_db + random.gauss(0, 0.8) + (noise_target - rt.noise_db) * 0.05
                noise = max(20.0, min(95.0, noise))

            # --- lux ---
            if "lux" in real:
                lux = rt.lux
            else:
                # Scale with brightness of the brightest light in the
                # room — if every light is off we approach 0.
                max_bright = 0.0
                if room_obj is not None:
                    for dev in room_obj.devices:
                        if dev.type == "light" and dev.on and dev.max > 0:
                            frac = dev.value / dev.max
                            if frac > max_bright:
                                max_bright = frac
                lux_target = 50.0 + max_bright * 700.0
                lux = rt.lux + random.gauss(0, 8.0) + (lux_target - rt.lux) * 0.15
                lux = max(0.0, min(1500.0, lux))

            # --- comfort score ---
            # Simple model: penalize extremes of each metric, take 100
            # minus the worst penalty.
            score = 100
            if temp < 20 or temp > 27:
                score -= int(abs(temp - 23.5) * 4)
            if hum < 35 or hum > 70:
                score -= int(abs(hum - 52) / 2)
            if pm25 > 35:
                score -= int(min(40, (pm25 - 35) * 1.2))
            if co2 > 1000:
                score -= int(min(40, (co2 - 1000) / 20))
            if voc > 200:
                score -= int(min(20, (voc - 200) / 15))
            if noise > 55:
                score -= int(min(15, (noise - 55)))
            score = max(0, min(100, score))

            new_rooms.append(RoomTelemetry(
                roomId=rt.room_id,
                temperature=round(temp, 2),
                humidity=round(hum, 1),
                powerW=round(power, 1),
                dailyKwh=round(daily, 3),
                pm25=round(pm25, 1),
                co2=round(co2, 0),
                voc=round(voc, 0),
                noiseDb=round(noise, 1),
                lux=round(lux, 0),
                comfortScore=score,
                updatedAt=now,
            ))
        self._telemetry = Telemetry(rooms=new_rooms, weather=self._telemetry.weather)

    async def set_real_weather(self, *, temperature, humidity, condition,
                               forecast, city="", aqi=None) -> None:
        """Install live weather from the real_weather driver.

        Suppresses the simulator's weather drift while the data stays
        fresh (30 min); if the driver dies the simulator resumes.
        Broadcasts a telemetry_update so all UIs swap instantly."""
        w = self._telemetry.weather
        n = int(aqi) if aqi is not None else w.aqi
        if n <= 50:
            label = "优"
        elif n <= 100:
            label = "良"
        elif n <= 150:
            label = "轻度污染"
        elif n <= 200:
            label = "中度污染"
        else:
            label = "重度污染"
        self._telemetry = Telemetry(
            rooms=self._telemetry.rooms,
            weather=Weather(
                temperature=round(float(temperature), 1),
                humidity=round(float(humidity), 1),
                aqi=n,
                aqiLabel=label,
                condition=condition,
                forecast=forecast,
                updatedAt=time.time(),
                city=city,
            ),
        )
        self._real_weather_until = time.time() + 1800.0
        await self._broadcast(
            WsTelemetryUpdate(telemetry=self._telemetry)
            .model_dump_json(by_alias=True)
        )

    def _tick_weather(self) -> None:
        """Slower drift of outdoor weather. AQI label recomputed from
        the new AQI number."""
        # Real-weather driver owns the weather block while fresh.
        if time.time() < getattr(self, "_real_weather_until", 0.0):
            return
        w = self._telemetry.weather
        temp = w.temperature + random.gauss(0, 0.2) + (26.0 - w.temperature) * 0.02
        temp = max(-10.0, min(40.0, temp))
        hum = w.humidity + random.gauss(0, 0.5) + (58.0 - w.humidity) * 0.02
        hum = max(10.0, min(95.0, hum))
        aqi = max(5, min(300, int(w.aqi + random.gauss(0, 4))))
        if aqi <= 50:
            label = "优"
        elif aqi <= 100:
            label = "良"
        elif aqi <= 150:
            label = "轻度污染"
        elif aqi <= 200:
            label = "中度污染"
        else:
            label = "重度污染"
        # Condition stays stable most of the time; flip occasionally.
        condition = w.condition
        if random.random() < 0.03:
            condition = random.choice(["晴", "多云", "阴", "小雨"])
        self._telemetry = Telemetry(
            rooms=self._telemetry.rooms,
            weather=Weather(
                temperature=round(temp, 1),
                humidity=round(hum, 1),
                aqi=aqi,
                aqiLabel=label,
                condition=condition,
                # Preserve the forecast block — it drifts once/day, not
                # on the 30 s weather tick.
                forecast=list(w.forecast),
                updatedAt=time.time(),
            ),
        )

    def start_simulator(self) -> None:
        if self._simulator_task is None or self._simulator_task.done():
            self._simulator_task = asyncio.create_task(self._simulator_loop())
            print("[state] telemetry simulator started")
        # Phase D: ensure the timer task is running so any timers
        # created later actually fire.
        self._ensure_timer_task()
        # Phase B: also start the MQTT inbound subscribers once the
        # event loop is running. `_start_mqtt_inbound` is a no-op if
        # there's no bus configured, so Phase A is unaffected.
        if not self._mqtt_inbound_started and self._mqtt_bus is not None:
            self._mqtt_inbound_started = True
            asyncio.create_task(self._start_mqtt_inbound())

    async def stop_simulator(self) -> None:
        if self._simulator_task is not None and not self._simulator_task.done():
            self._simulator_task.cancel()
            try:
                await self._simulator_task
            except asyncio.CancelledError:
                pass
        if self._music_task is not None and not self._music_task.done():
            self._music_task.cancel()
            try:
                await self._music_task
            except asyncio.CancelledError:
                pass
        if self._timer_task is not None and not self._timer_task.done():
            self._timer_task.cancel()
            try:
                await self._timer_task
            except asyncio.CancelledError:
                pass
        # Close the shared MQTT bus (if any) and any per-device HTTP
        # clients used by HassDriver.
        if self._mqtt_bus is not None:
            try:
                await self._mqtt_bus.aclose()
            except Exception as e:  # noqa: BLE001
                print(f"[state] mqtt bus close error: {e}")
        for drv in self._drivers.values():
            aclose = getattr(drv, "aclose", None)
            if aclose is not None:
                try:
                    await aclose()
                except Exception as e:  # noqa: BLE001
                    print(f"[state] driver close error: {e}")

    # -----------------------------------------------------------------
    # Music player (mock)
    # -----------------------------------------------------------------
    async def music_command(self, command: str) -> NowPlaying:
        """Handle play/pause/toggle/next/prev from the sidebar widget."""
        async with self._lock:
            np = self._now_playing
            if command == "toggle":
                command = "pause" if np.playing else "play"

            if command == "play":
                self._now_playing = np.model_copy(update={"playing": True})
                self._ensure_music_task()
                verb = "播放"
            elif command == "pause":
                self._now_playing = np.model_copy(update={"playing": False})
                verb = "暂停"
            elif command in ("next", "prev"):
                step = 1 if command == "next" else -1
                self._music_index = (self._music_index + step) % len(self._music_catalog)
                nxt = self._music_catalog[self._music_index]
                self._now_playing = nxt.model_copy(update={
                    "playing": True,
                    "position_s": 0.0,
                })
                self._ensure_music_task()
                verb = "切换至" if command == "next" else "上一首："
            else:
                raise ValueError(f"unknown music command: {command}")

            await self._broadcast(
                WsMusicUpdate(nowPlaying=self._now_playing)
                .model_dump_json(by_alias=True)
            )
            ev = self._append_activity(
                category="system",
                title=f"音乐 {verb} {self._now_playing.title}",
                subtitle=self._now_playing.artist,
                icon="music",
            )
            await self._broadcast_activity(ev)
            return self._now_playing

    def _ensure_music_task(self) -> None:
        if self._music_task is None or self._music_task.done():
            self._music_task = asyncio.create_task(self._music_loop())

    async def _music_loop(self) -> None:
        """While the player is `playing`, advance position every 1s
        and broadcast a music_update. Auto-advance on song end."""
        while True:
            try:
                await asyncio.sleep(1.0)
                np = self._now_playing
                if not np.playing:
                    continue
                new_pos = np.position_s + 1.0
                if new_pos >= np.duration_s:
                    # Advance to next song automatically.
                    self._music_index = (self._music_index + 1) % len(self._music_catalog)
                    self._now_playing = self._music_catalog[self._music_index].model_copy(
                        update={"playing": True, "position_s": 0.0}
                    )
                else:
                    self._now_playing = np.model_copy(update={"position_s": new_pos})
                await self._broadcast(
                    WsMusicUpdate(nowPlaying=self._now_playing)
                    .model_dump_json(by_alias=True)
                )
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                print(f"[music] tick error: {e}")

    # -----------------------------------------------------------------
    # Phase B: MQTT inbound — subscribes to each device's state_topic
    # and each sensor binding's topic, then routes incoming messages
    # back into the device/telemetry index.
    # -----------------------------------------------------------------
    async def _start_mqtt_inbound(self) -> None:
        """Register MQTT subscribers for every configured state topic.

        Runs once at startup via `start_simulator`. The shared
        `_MqttBus` listener task handles reconnect + re-subscribe
        internally, so we never need to re-run this.
        """
        if self._mqtt_bus is None:
            return
        # Device state-topic subscribers
        sub_count = 0
        for dev_id, drv in self._drivers.items():
            if not isinstance(drv, MqttDriver):
                continue
            if not drv.state_topic:
                continue
            await self._mqtt_bus.subscribe(
                drv.state_topic,
                self._make_device_state_callback(dev_id, drv),
            )
            sub_count += 1
        # Sensor-topic subscribers
        for sensor in self._sensor_bindings:
            await self._mqtt_bus.subscribe(
                sensor.topic,
                self._make_sensor_callback(sensor),
            )
            sub_count += 1
        print(f"[state] mqtt inbound: subscribed to {sub_count} topic(s)")

    def _make_device_state_callback(
        self,
        dev_id: str,
        drv: MqttDriver,
    ) -> Callable[[str, str], Awaitable[None]]:
        """Return an async callback that applies an inbound MQTT state
        payload to the given device and broadcasts the change.

        Captures `drv` so the decoder knows which protocol to use.
        """
        async def callback(topic: str, payload: str) -> None:
            if dev_id not in self._device_index:
                return
            room, dev = self._device_index[dev_id]
            delta = MqttDriver.decode_state(drv.protocol, payload, dev)
            if not delta:
                return
            async with self._lock:
                changed = False
                if "on" in delta and delta["on"] != dev.on:
                    dev.on = bool(delta["on"])
                    changed = True
                if "value" in delta:
                    new_value = _clamp(dev, float(delta["value"]))
                    if new_value != dev.value:
                        dev.value = new_value
                        changed = True
                if not changed:
                    return
                self._revision += 1
                await self._broadcast_device(room, dev)
                ev = self._append_activity(
                    category="device",
                    title=f"{dev.name} (外部更新)",
                    subtitle=f"{room.name} · {dev.statusText() if hasattr(dev,'statusText') else ''}",
                    icon=_device_icon(dev.type),
                )
                await self._broadcast_activity(ev)
        return callback

    def _make_sensor_callback(
        self,
        sensor: SensorBinding,
    ) -> Callable[[str, str], Awaitable[None]]:
        """Return an async callback that writes inbound MQTT payloads
        into the given RoomTelemetry field and broadcasts a
        telemetry_update frame.

        Only the single `metric` named by this binding is overwritten —
        the simulator keeps drifting every other field.
        """
        async def callback(topic: str, payload: str) -> None:
            value = _extract_sensor_value(payload, sensor)
            if value is None:
                return
            async with self._lock:
                new_rooms: list[RoomTelemetry] = []
                mutated = False
                for rt in self._telemetry.rooms:
                    if rt.room_id != sensor.room:
                        new_rooms.append(rt)
                        continue
                    update = {sensor.metric: value, "updated_at": time.time()}
                    new_rooms.append(rt.model_copy(update=update))
                    mutated = True
                if not mutated:
                    return
                self._telemetry = Telemetry(
                    rooms=new_rooms,
                    weather=self._telemetry.weather,
                )
                await self._broadcast(
                    WsTelemetryUpdate(telemetry=self._telemetry)
                    .model_dump_json(by_alias=True)
                )
        return callback


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Nominal watts used by the simulator to compute room power draw.
# These are rough figures for typical residential devices.
_WATTS = {
    "light":   12.0,
    "ac":     900.0,
    "tv":      90.0,
    "curtain":  6.0,
    "robot":   35.0,
    "humi":    25.0,
    "fan":     45.0,
    "water":   15.0,
    "speaker": 22.0,
}

# Chinese labels for the four security modes — used by the activity
# log title when set_security_mode is called.
_SECURITY_MODE_LABEL = {
    "disarm": "撤防",
    "home":   "在家",
    "away":   "离家",
    "sleep":  "睡眠",
}

# Material-icon hints used by the frontend for activity-log rows.
_DEVICE_ICON = {
    "light":   "light",
    "ac":      "ac",
    "tv":      "tv",
    "curtain": "curtain",
    "robot":   "robot",
    "humi":    "humi",
    "fan":     "fan",
    "water":   "water",
    "speaker": "speaker",
}

def _device_icon(device_type: str) -> str:
    return _DEVICE_ICON.get(device_type, "power")


def _clamp(device: DeviceState, value: float) -> float:
    """Clamp a value to the device's declared range. Duplicate of the
    helper in drivers.py — kept local to avoid the cross-module import
    at state.py load time."""
    if device.max > device.min:
        return max(device.min, min(device.max, value))
    return value


def _extract_sensor_value(payload: str, sensor: SensorBinding) -> Optional[float]:
    """Pull a float out of an MQTT sensor payload.

    If `json_path` is set, the payload is parsed as JSON and walked
    dot-by-dot (e.g. `temperature` or `data.temperature`). Otherwise
    the whole payload is interpreted as a number. `scale * raw + offset`
    is applied before returning.
    """
    import json as _json
    raw: Any
    try:
        if sensor.json_path:
            data = _json.loads(payload)
            raw = data
            for key in sensor.json_path.split("."):
                raw = raw[key]
        else:
            raw = payload.strip()
        value = float(raw)
    except (_json.JSONDecodeError, ValueError, KeyError, TypeError):
        return None
    return value * sensor.scale + sensor.offset


def _format_device_value(dev: DeviceState) -> str:
    """Human-readable value string used in activity log titles,
    e.g. '调至 80%' or '设为 24°C'."""
    if dev.unit:
        return f"调至 {int(dev.value)}{dev.unit}"
    return f"值 {int(dev.value)}"


def _nominal_watts(device: DeviceState) -> float:
    base = _WATTS.get(device.type, 10.0)
    # Scale lights/speakers/curtains by their value (brightness/volume/position)
    if device.type in ("light", "tv", "speaker"):
        factor = 0.2 + 0.8 * max(0.0, min(1.0, device.value / max(1.0, device.max or 100.0)))
        return base * factor
    # AC draw depends on how far target temp is from "neutral" 24°C
    if device.type == "ac":
        delta = abs(device.value - 24.0)
        return base * (0.3 + 0.2 * delta)
    return base
