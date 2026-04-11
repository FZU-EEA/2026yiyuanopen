# Smart Home Backend

A small FastAPI service that holds the canonical state of every room,
device, and scene in the smart home, and exposes it to clients
(currently the Flutter UI on the QSM368ZP-WF embedded board + a
desktop window) over **REST + WebSocket**.

The backend is designed so that:

1. **Out of the box** it runs a full simulator — sensor readings
   drift, scenes actually rearrange the devices, activity logs
   populate. You can build + demo the UI without any real hardware.
2. **When you're ready to wire up real devices**, you drop a
   `devices.yaml` onto the Pi and individual devices / sensors /
   rooms swap from simulated to real **without touching any Python
   code**. Mixed setups are fine: one real light next to eight
   simulated ones keeps working.
3. **Unknown devices stay simulated**, so a partial config is a
   valid config. Add real devices incrementally.

---

## Architecture

```
                   ┌──────────────────────────┐
                   │ Pi 5 (192.168.6.187)     │
                   │                          │
   ┌────────────┐  │  systemd service         │
   │ Flutter    │  │  smart-home-backend      │
   │ on QSM368  │──┼─▶┌──────────────────┐    │
   │ (board)    │  │  │ FastAPI app      │    │
   └────────────┘  │  │  REST + WS       │    │
                   │  │  port 8765       │    │
   ┌────────────┐  │  └────────┬─────────┘    │
   │ Flutter    │──┼───────────┘              │
   │ desktop    │  │           │              │
   │ (local)    │  │           ▼              │
   └────────────┘  │  ┌──────────────────┐    │
                   │  │ StateStore       │    │
                   │  │  rooms/devices/  │    │
                   │  │  scenes/autos/   │    │
                   │  │  telemetry/      │    │
                   │  │  activity log/   │    │
                   │  │  now playing     │    │
                   │  └──┬──────┬────────┘    │
                   │     │      │             │
                   │     │      ▼             │
                   │     │  simulator loop    │
                   │     │  (temp, humidity,  │
                   │     │   power, kWh,      │
                   │     │   PM2.5, CO2, VOC) │
                   │     ▼                    │
                   │  ┌──────────────────┐    │
                   │  │ Driver protocol  │    │
                   │  │  - InMemory      │    │
                   │  │  - Mqtt (z2m,    │    │
                   │  │    tasmota, ha)  │    │
                   │  │  - Hass REST     │    │
                   │  └──┬───────────────┘    │
                   │     │                    │
                   │     ▼                    │
                   │  ┌──────────────────┐    │
                   │  │ devices.yaml     │    │
                   │  │  optional        │    │
                   │  │  per-device      │    │
                   │  │  routing         │    │
                   │  └──────────────────┘    │
                   └──────────────────────────┘
```

The **single source of truth** is the `StateStore` instance inside
`smart_home_backend/state.py`. Every mutation goes through it; the
StateStore writes the JSON file and broadcasts a WebSocket frame to
all connected clients.

A background simulator task drifts sensor readings every 5 s and
weather every 30 s. A music ticker advances the mock player every
1 s when it's playing. When a `devices.yaml` is loaded, MQTT-driven
fields stop being simulated for that room/metric — unspecified
fields keep drifting.

---

## Feature set

| Feature | Source | Lives under |
|---|---|---|
| Rooms + devices + scenes | `seed.py:default_rooms()` etc | `/api/state.rooms` |
| Scene actions (what a scene does) | `seed.py:scene_actions()` | Server-side only |
| Live room telemetry (temp / humidity / power / kWh / PM2.5 / CO₂ / VOC) | simulator + optional MQTT sensors | `/api/state.telemetry.rooms[]` |
| Outdoor weather + **3-day forecast** | simulator | `/api/state.telemetry.weather` |
| Automation rules | `seed.py:default_automations()` | `/api/state.automations` |
| Pinned "Favorites" row | `seed.py:default_favorites()` | `/api/state.favorites` |
| Mock music player (5-track catalog, play/pause/next/prev, auto-advance) | `seed.py:music_catalog()` | `/api/state.nowPlaying` |
| Activity timeline (bounded ring buffer, 50 entries, emits on every mutation) | `StateStore._append_activity()` | `/api/state.recentActivity` |

All mutations push live frames over the WebSocket (see **Frame types**
below).

---

## API

Base URL: `http://192.168.6.187:8765`

### REST

| Method | Path | Body | Returns |
|---|---|---|---|
| GET  | `/api/health` | — | `{"status":"ok","revision":N}` |
| GET  | `/api/state` | — | full `Snapshot` |
| GET  | `/api/telemetry` | — | just the telemetry block |
| GET  | `/api/activity` | — | recent activity list (newest first) |
| GET  | `/api/music` | — | `NowPlaying` |
| POST | `/api/music/command` | `{"command":"play"\|"pause"\|"toggle"\|"next"\|"prev"}` | `NowPlaying` |
| POST | `/api/devices/{device_id}/toggle` | — | `{"device": DeviceState}` |
| PUT  | `/api/devices/{device_id}/value` | `{"value": float, "turn_on_if_needed": bool}` | `{"device": DeviceState}` |
| POST | `/api/scenes/{scene_id}/activate` | — | `{"scene": Scene}` |
| PUT  | `/api/automations/{automation_id}/enabled` | `{"enabled": bool}` | `{"automation": Automation}` |

`device_id` is the dotted ID from `seed.py`, e.g. `living.main_light`.
`scene_id` is one of `home`, `away`, `sleep`, `theater`.

### WebSocket

Endpoint: `ws://192.168.6.187:8765/api/ws`

The client opens a connection and listens. The server immediately
sends one **hello** frame with the full snapshot, then sends one
frame per mutation. The client never has to send anything — reads
only.

#### Frame types

All frames are JSON with a `kind` discriminator.

```jsonc
// 1. Initial snapshot on connect
{ "kind": "hello", "snapshot": Snapshot }

// 2. One device changed
{ "kind": "device_update", "revision": 42, "room_id": "living",
  "device": DeviceState }

// 3. Scene was activated
{ "kind": "scene_activated", "revision": 43, "scene_id": "home" }

// 4. Telemetry tick (every 5 s)
{ "kind": "telemetry_update", "telemetry": Telemetry }

// 5. Automation toggled
{ "kind": "automation_update", "revision": 44, "automation": Automation }

// 6. New activity event (e.g. device toggled, scene fired)
{ "kind": "activity_append", "event": ActivityEvent }

// 7. Music player state change
{ "kind": "music_update", "nowPlaying": NowPlaying }
```

The `revision` counter monotonically increases on every mutation.
A client that disconnects briefly can compare its last seen revision
against `/api/state.revision` to detect drift.

---

## Data shapes

### `DeviceState`

```jsonc
{
  "id": "living.main_light",
  "name": "主灯",
  "type": "light",            // light | ac | tv | curtain | robot | humi | fan | water | speaker
  "on": true,
  "value": 80.0,
  "min": 0.0,
  "max": 100.0,
  "unit": "%",                // "%", "°C", "档", or ""
  "valueLabel": "亮度"
}
```

### `RoomTelemetry`

```jsonc
{
  "roomId": "living",
  "temperature": 24.5,   // °C
  "humidity": 55.0,      // %
  "powerW": 182.0,       // instantaneous draw
  "dailyKwh": 1.84,      // accumulated since midnight
  "pm25": 18.0,          // µg/m³
  "co2": 620.0,          // ppm
  "voc": 85.0,           // TVOC index 0..500
  "updatedAt": 1775913097.7
}
```

### `Weather`

```jsonc
{
  "temperature": 26.0,
  "humidity": 58.0,
  "aqi": 42,
  "aqiLabel": "优",
  "condition": "晴",
  "forecast": [
    {"label": "今天", "condition": "晴",   "high": 28, "low": 19, "pop": 5},
    {"label": "明天", "condition": "多云", "high": 26, "low": 18, "pop": 20},
    {"label": "后天", "condition": "小雨", "high": 23, "low": 17, "pop": 70}
  ],
  "updatedAt": 1775913097.7
}
```

### `ActivityEvent`

```jsonc
{
  "id": 42,
  "timestamp": 1775913097.7,
  "category": "device",   // device | scene | automation | system
  "title": "主灯 已开启",
  "subtitle": "客厅",
  "icon": "light"
}
```

### `NowPlaying`

```jsonc
{
  "title": "夜空中最亮的星",
  "artist": "逃跑计划",
  "album": "世界",
  "coverColor": 4284842223,   // packed 0xAARRGGBB
  "playing": false,
  "positionS": 42.0,
  "durationS": 252.0
}
```

### `Snapshot`

```jsonc
{
  "rooms":        [Room, ...],
  "scenes":       [Scene, ...],
  "telemetry":    { "rooms": [RoomTelemetry, ...], "weather": Weather },
  "automations":  [Automation, ...],
  "favorites":    [{"deviceId": "living.main_light", "label": "主灯"}, ...],
  "nowPlaying":   NowPlaying,
  "recentActivity": [ActivityEvent, ...],   // newest first, max 50
  "revision": 161
}
```

---

## Running locally

You don't need a Pi to develop the backend — uvicorn runs anywhere.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
SMART_HOME_STATE=/tmp/sh-state.json \
  uvicorn smart_home_backend.main:app --host 0.0.0.0 --port 8765 --reload
```

Then in another terminal:

```bash
curl -s http://localhost:8765/api/health
curl -s http://localhost:8765/api/state | jq '.rooms[0]'
```

---

## Deploying to the Pi

```bash
# First time: also creates venv, installs deps, installs systemd unit
echo 'SUDO_PASS=your_sudo_password' > backend/.env   # gitignored
bash backend/deploy.sh --bootstrap

# Subsequent updates (rsync sources + reinstall deps + restart):
bash backend/deploy.sh

# Re-install systemd unit if you changed it:
bash backend/deploy.sh --service
```

The deploy script:

1. SSHs to host alias `pi5` (set in `~/.ssh/config`)
2. Rsyncs `smart_home_backend/` + `requirements.txt` + service file
   into `/opt/smart-home-backend/`
3. Runs `pip install -r requirements.txt` inside
   `/opt/smart-home-backend/venv/`
4. (`--service`) Installs `smart-home-backend.service` into
   `/etc/systemd/system/` and enables it
5. `systemctl restart smart-home-backend` and verifies `is-active`

State lives at `/var/lib/smart-home-backend/state.json` on the Pi.
Logs: `journalctl -u smart-home-backend -f`.

---

## Real-device integration — `devices.yaml`

Drop a file at **any** of these paths (first hit wins):

1. `$SMART_HOME_CONFIG` env var (any path you like)
2. `./devices.yaml` in the cwd where uvicorn runs
3. `/etc/smart-home-backend/devices.yaml` (recommended for Pi deploys)

If no file is found, the backend runs in pure-simulator mode. Missing
`pyyaml` or a malformed file also fall back cleanly — the service
never fails to boot because of config issues.

### What you can configure

```yaml
# Top-level sections — all optional
mqtt: {...}              # shared broker settings for every mqtt driver + sensor
home_assistant: {...}    # shared config for every hass driver

devices: [...]           # bind existing seed.py devices to real drivers
sensors: [...]           # replace simulated telemetry fields with real MQTT
extra_rooms: [...]       # add brand-new rooms without touching seed.py
extra_devices: [...]     # add brand-new devices without touching seed.py
```

See `devices.yaml.example` for an exhaustively commented template.

### Example 1 — one real Zigbee2MQTT light

```yaml
mqtt:
  host: 192.168.6.1
  port: 1883

devices:
  - id: living.main_light        # must match a seed.py id (or an extra_device)
    driver: mqtt
    protocol: z2m
    set_topic: zigbee2mqtt/living_main/set
    state_topic: zigbee2mqtt/living_main   # backend subscribes for status echoes
```

**What happens**: the seed device `living.main_light` swaps from
`InMemoryDriver` to `MqttDriver`. The UI toggle publishes to
`zigbee2mqtt/living_main/set` as `{"state":"ON"}` (Z2M format).
Messages published back to `zigbee2mqtt/living_main` get decoded
and pushed to the Flutter UI as a `device_update` frame, so
physical wall switches stay in sync.

### Example 2 — one real Home Assistant climate entity

```yaml
home_assistant:
  base_url: http://192.168.6.10:8123
  token: ${HASS_TOKEN}    # ${...} env-var expansion is supported

devices:
  - id: living.ac
    driver: hass
    entity: climate.living_room_ac
```

**What happens**: the `living.ac` device calls
`POST /api/services/climate/turn_on` with a
`{"entity_id": "climate.living_room_ac", "temperature": 24.0}`
body. Any HA domain works (`light`, `switch`, `climate`, `cover`,
`fan`, `media_player`, …).

### Example 3 — a real temperature sensor

```yaml
mqtt: {host: 192.168.6.1}

sensors:
  - room: living
    metric: temperature
    topic: zigbee2mqtt/living_sensor
    json_path: temperature      # pick the .temperature field from JSON
```

**What happens**: the simulator stops drifting `living.temperature`
but **continues drifting humidity, power, PM2.5, CO₂ and VOC**.
Every MQTT message published to `zigbee2mqtt/living_sensor` gets
parsed, the `temperature` field is extracted, and the backend
emits a `telemetry_update` WebSocket frame immediately.

Supported `metric` values: `temperature`, `humidity`, `power_w`,
`daily_kwh`, `pm25`, `co2`, `voc`.

Optional per-binding transform: `scale * raw + offset`.

### Example 4 — brand-new device + room (no code changes)

```yaml
extra_rooms:
  - id: balcony
    name: 阳台

extra_devices:
  - id: balcony.light
    name: 阳台灯
    room: balcony
    type: light
    min: 0
    max: 100
    unit: "%"
    value_label: 亮度

devices:
  - id: balcony.light
    driver: mqtt
    protocol: z2m
    set_topic: zigbee2mqtt/balcony_light/set
    state_topic: zigbee2mqtt/balcony_light
```

**What happens**: the snapshot now includes a 5th room "阳台" with
one device, the Flutter UI picks it up on the next WebSocket
hello frame, and the light is bound to a real Z2M endpoint — all
without a single Python edit or a binary rebuild.

### Supported MQTT protocols

| protocol | outbound payload | inbound payload | best for |
|---|---|---|---|
| `z2m` | `{"state":"ON","brightness":200}` | same | Zigbee2MQTT (default) |
| `tasmota` | bare `ON`/`OFF` or integer dimmer | bare string | Tasmota `cmnd/<host>/POWER` + `stat/...` |
| `ha-discovery` | JSON, same as z2m | same | HA MQTT light/climate discovery schema |
| `custom` | `{"state":...,"value":...}` fallback | same | Everything else; write your own decoder |

The payload encoders pick sensible fields per `device.type`:
- `light` — sends `brightness` 0..254 (HA/Z2M convention)
- `ac` — sends `temperature`
- `curtain` — sends `position` 0..100
- Everything else — sends `value`

### MQTT broker behavior

A single shared `_MqttBus` instance is created per backend process:

- **Connection pooling**: one long-lived aiomqtt client for all
  publish + subscribe, across every device + sensor.
- **Auto reconnect**: 5 s backoff; every registered subscription
  is automatically re-sent after reconnect.
- **Wildcard topics**: `+` and `#` are supported in `state_topic`
  and `sensors.topic`, matched client-side against incoming
  messages.
- **Clean shutdown**: SIGTERM → `stop_simulator()` → bus
  `aclose()` → aiomqtt `__aexit__`.

---

## Writing a brand-new driver

If none of the built-ins fit (e.g. you want to talk to Mijia Cloud,
Shelly websocket, an ESPHome native API, an ADB command for a TV,
or a vendor's Python SDK), write a class that implements the
`Driver` protocol:

```python
# my_drivers.py
from smart_home_backend.drivers import Driver
from smart_home_backend.models import DeviceState

class AdbTvDriver:
    def __init__(self, host: str):
        self._host = host

    async def apply_on(self, device: DeviceState, on: bool) -> bool:
        import subprocess
        cmd = "KEYCODE_POWER" if device.on != on else None
        if cmd:
            subprocess.run(
                ["adb", "-s", f"{self._host}:5555", "shell", "input", "keyevent", cmd],
                timeout=5,
            )
        return on

    async def apply_value(self, device: DeviceState, value: float) -> float:
        # Volume control via adb
        import subprocess
        subprocess.run(
            ["adb", "-s", f"{self._host}:5555", "shell",
             "media volume", "--set", str(int(value))],
            timeout=5,
        )
        return value

    async def aclose(self) -> None:
        pass  # Nothing to close
```

Then add one elif branch to `state.py:load()`'s driver-routing
block:

```python
elif binding.driver == "adb-tv":
    self._drivers[dev_id] = AdbTvDriver(host=binding.set_topic)
```

`devices.yaml` picks it up by name:

```yaml
devices:
  - id: living.tv
    driver: adb-tv
    set_topic: 192.168.6.55   # reused as the host field
```

REST/WebSocket routes don't change. The next
`POST /api/devices/living.tv/toggle` shells out to adb instead
of flipping a Python bool.

---

## Operational quick reference

```bash
# Service management
ssh pi5 systemctl status smart-home-backend
ssh pi5 systemctl restart smart-home-backend
ssh pi5 journalctl -u smart-home-backend -f

# Edit the real-device config
ssh pi5 sudoedit /etc/smart-home-backend/devices.yaml
ssh pi5 systemctl restart smart-home-backend

# Reset state to defaults (wipes persisted device on/off + revision)
ssh pi5 'echo $SUDO_PASS | sudo -S rm /var/lib/smart-home-backend/state.json'
ssh pi5 'echo $SUDO_PASS | sudo -S systemctl restart smart-home-backend'

# Watch live state pushes (requires `websocat`)
websocat ws://192.168.6.187:8765/api/ws

# Quick smoke tests
curl -s http://192.168.6.187:8765/api/health
curl -s http://192.168.6.187:8765/api/state | jq '.rooms[].name'
curl -s http://192.168.6.187:8765/api/state | jq '.telemetry.weather.forecast'
curl -s http://192.168.6.187:8765/api/activity | jq '.[0]'

# Cycle the mock music player
curl -s -X POST http://192.168.6.187:8765/api/music/command \
  -H 'content-type: application/json' -d '{"command":"next"}' | jq
```

---

## Phase summary

| Phase | What it does | Status |
|---|---|---|
| **A — simulator** | Everything in Python dicts, simulator drives sensors, persistent JSON | ✅ default |
| **B — real drivers** | `MqttDriver` (z2m/tasmota/ha) + `HassDriver` with connection pooling, inbound subscriptions, config-driven routing | ✅ done, needs `devices.yaml` to activate |
| **C — extras in YAML** | Add brand-new rooms/devices via `extra_rooms` / `extra_devices` — zero code changes | ✅ done |
| D — hot reload / HA discovery publish / per-vendor drivers | Change `devices.yaml` without restart; auto-register devices in HA; add Mijia/Shelly/ESPHome drivers | 🕒 future |

Phase A → B → C are live on the deployed Pi. Phase D items are
additive — they never remove anything shipped in A/B/C.
