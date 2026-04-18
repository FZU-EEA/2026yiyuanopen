# ⚠️ DEPRECATED — 请使用 [`smart-home-slint/`](../smart-home-slint/)

此 Flutter 实现已停止维护。详见 [DEPRECATED.md](./DEPRECATED.md)。
继任项目以 Rust + Slint 重写，在 64Hz 面板上稳定跑满 60fps（原 Flutter ~20fps）。

---

# Smart Home UI (Flutter / flutter-pi) — 已归档

A full-featured smart-home control panel that runs on a
QSM368ZP-WF development board (RK3568 + Mali G52, 800×1280 LVDS,
landscape after rotation). The Flutter UI draws via **flutter-pi**
(no X11, no Wayland, direct DRM+GBM) and talks to a **FastAPI
backend** on a Raspberry Pi 5 over REST + WebSocket.

This repo holds **both halves** — the Flutter client in `lib/`
and the FastAPI backend in `backend/`. A single Make target
deploys each side.

---

## Repository layout

```
smart_home_ui/
├── README.md                       ← this file
├── Makefile                        ← shortcuts for deploy / log / restart
├── lib/                            ← Flutter client (edit these)
│   ├── main.dart                   ← widgets (sidebar, home, screensaver, …)
│   ├── data.dart                   ← HomeRepository + Device/Room/Scene models
│   ├── api.dart                    ← REST + WebSocket client
│   └── theme.dart                  ← colors + metrics
├── pubspec.yaml                    ← Flutter deps (http, web_socket_channel)
├── backend/                        ← FastAPI service
│   ├── README.md                   ← backend-only docs — start there for
│   │                                 api shapes + real-device config
│   ├── smart_home_backend/         ← Python package
│   │   ├── main.py                 ← FastAPI app + routes
│   │   ├── state.py                ← StateStore (single source of truth)
│   │   ├── models.py               ← Pydantic wire types
│   │   ├── seed.py                 ← default rooms/devices/scenes
│   │   ├── drivers.py              ← InMemory / Mqtt / Hass driver impls
│   │   └── config.py               ← devices.yaml loader
│   ├── devices.yaml.example        ← commented template for real-device bindings
│   └── deploy.sh                   ← rsync + pip install + systemctl restart
├── tools/
│   ├── deploy.sh                   ← build UI on server + push to board + run
│   ├── restart.sh                  ← bounce flutter-pi without rebuilding
│   ├── tail-log.sh                 ← stream target stdout/stderr
│   ├── install-service.sh          ← one-shot: systemd auto-start
│   └── smart-home.service          ← the systemd unit file
└── target-files/                   ← patches that live on the board
```

**Flutter cross-compile lives on `build413`**, not on the
workstation. `tools/deploy.sh` rsyncs `lib/` to the server,
runs `flutterpi_tool build` there, pulls the bundle back, and
pushes it to the board. You don't need a local Flutter SDK to
iterate — just edit Dart files and run `make run`.

You CAN `flutter pub get` / `flutter analyze` locally if you have
a Flutter SDK, for static analysis only. The Linux desktop
platform isn't configured; don't try `flutter run` here.

---

## The edit-deploy-observe loop

There are two independent loops — one for the Flutter UI and one
for the FastAPI backend. They share no state on the workstation,
so you can edit one without rebuilding the other.

### Flutter UI loop (runs on the board)

```bash
cd ~/work/smart_home_ui

# 1. edit lib/main.dart (or data.dart / api.dart / theme.dart)

# 2. build on build413 + push + restart on qsm368 (≈ 60-90 s)
make run            # or: bash tools/deploy.sh --run

# 3. watch flutter-pi log from the board
make log            # or: bash tools/tail-log.sh
```

### Backend loop (runs on the Pi)

```bash
cd ~/work/smart_home_ui

# one-time setup
echo 'SUDO_PASS=your_sudo_password' > backend/.env     # gitignored

# 1. edit backend/smart_home_backend/*.py

# 2. rsync + pip install + systemctl restart (≈ 5 s)
bash backend/deploy.sh

# 3. tail the service log
ssh pi5 journalctl -u smart-home-backend -f
```

The Flutter client reads the backend's state via
`API_BASE=http://192.168.6.187:8765` (see `lib/api.dart`). A
backend restart causes the WebSocket to drop — the client
auto-reconnects in 2 s and re-ingests the full snapshot.

### Fast iteration tips

- **Colors** live in `lib/theme.dart`. Rerun `make run`. That's it.
- **Device list** comes from `backend/smart_home_backend/seed.py`.
  Edit it, `bash backend/deploy.sh`, and the Flutter client picks
  up the new device on its next WebSocket hello frame — no
  flutter-pi restart needed.
- **New widgets** go in `lib/main.dart`. Keep each one a small
  named `StatelessWidget` or `StatefulWidget`.
- **New backend fields** require matching Pydantic model +
  `api.dart` wire type + `data.dart` domain class changes.
  See `backend/README.md` for the full recipe.

### Building without restarting

```bash
make deploy         # UI: pushes bundle but leaves running instance alone
```

Useful when you want to stage changes and restart manually later.

---

## Hosts

The deploy script assumes two SSH aliases already exist in
`~/.ssh/config`:

```sshconfig
Host build413                      # build server (Flutter SDK + flutterpi_tool)
    HostName 10.24.79.1
    Port 2424
    User eea

Host qsm368                        # target board
    HostName 192.168.6.195
    User root
```

Both must be reachable with **key auth** (no passwords). If key auth
isn't set up:

```bash
ssh-copy-id build413
sshpass -p root ssh-copy-id root@192.168.6.195   # one-time
```

Override hosts without editing the script:

```bash
BUILD_HOST=my-server TARGET_HOST=my-board bash tools/deploy.sh --run
```

---

## How the pipeline actually works

```
workstation                build413                       qsm368 (RK3568)
-----------                --------                       ---------------
lib/*.dart  ── rsync ──▶   smart_home/lib/
                            flutterpi_tool build          
                            build/flutter-pi/aarch64-generic/
             ◀── rsync ──   app.so, libflutter_engine.so,
                            icudtl.dat, AssetManifest.*, ...
tar | ssh  ─────────────────────────────────▶  /opt/smart_home/
                                                flutter-pi --release \
                                                  --drm-fd 3 \
                                                  -o landscape_left \
                                                  /opt/smart_home/ \
                                                  3</dev/dri/card0
```

Key knobs:

| Flag | Meaning |
|---|---|
| `--release` | AOT-compiled `app.so`, ~60 fps capable |
| `--drm-fd 3` + `3</dev/dri/card0` | Pin to the display DRM card (card1 is the NPU — Flutter would fall back to software if it grabbed it) |
| `-o landscape_left` | Rotate 90° so the physical 800×1280 panel becomes a logical 1280×800 landscape |

---

## Auto-start on boot

One-time install:

```bash
bash tools/install-service.sh
ssh qsm368 'systemctl start smart-home.service'
```

After that, every boot will bring the UI up. Log goes to
`/var/log/smart-home.log` on the target.

---

## Measured performance (baseline)

From `tools/deploy.sh` baseline with an animated FPS bench:

| Scenario | FPS | Raster time | Notes |
|---|---|---|---|
| Idle (just the UI) | **60.0** | 14.8 ms | ≈ 1.8 ms of headroom per frame |
| All 4 cores pinned at 100 % with `yes` | 40–58 | 16–19 ms | Occasional dip to 33 fps under worst-case contention |
| Recovery after load removed | 60.0 | 14.8 ms | Immediate |

So the 60 fps target is achievable as long as background CPU tasks
don't saturate all four cores simultaneously. If you add an expensive
custom painter, keep raster time below ~15 ms.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `EGL_BAD_DISPLAY` in log | `libEGL.so.1.1.0` is the X11 variant again | Re-copy the Mali GBM variant: `cp libmali-bifrost-g52-g2p0-gbm.so libEGL.so.1.1.0` on target (and same for `libGLESv2`, `libgbm`) |
| Black screen, logs say `llvmpipe` | flutter-pi grabbed `/dev/dri/card1` (NPU) | Use `--drm-fd 3 3</dev/dri/card0` — never `--drm-device` (that flag doesn't exist in flutter-pi) |
| "Failed to build bundle" about `FramePhase` or `FrameTiming` | dart:ui type not imported | `import 'dart:ui' as ui;` then use `ui.FramePhase.buildStart` |
| Frozen UI but flutter-pi process alive | Dart code in an infinite rebuild loop | `setState` inside a `build()` method. Check the widget tree. |
| Touch not working at all | `gt911-touch.service` was stopped or crashed | `ssh qsm368 'systemctl restart gt911-touch && journalctl -u gt911-touch -n 20'` |
| Touch hits the wrong screen location | Wrong rotation in `target-files/usr-local-bin/gt911-poll.py`. There are 4 valid combos of `SWAP_AXES` / `MIRROR_X` / `MIRROR_Y`. | `make tune-1` … `make tune-4` cycles through them; the working set for QSM368ZP-WF is `True / True / False`. |
| Chip wedged, only 0x80 idle heartbeats from i2c | Someone manually unbound the kernel `Goodix-TS` driver — that leaks GPIO 42 (RESET pin) and the chip can't be reinit until reboot | **Reboot the board.** Do *not* `unbind` Goodix-TS. The relay grabs `/dev/input/event1` exclusively via `EVIOCGRAB` so unbinding is unnecessary. |

---

## Feature status

The UI has grown past the original pygame baseline. Everything
listed below is live in `lib/main.dart` and talks to the backend
over WebSocket.

### Home tab
- Frosted glass sidebar with rooms, scenes, and a time-of-day
  greeting ("早上好 / 下午好 / 晚上好 / 夜深了")
- Live clock + Chinese weekday + date
- Quick-access **favorites** row (pinned devices, tap to toggle,
  long-press for detail dialog)
- **Sensor strip** with 8 live cards: 室温 / 湿度 / 实时功耗 /
  今日用电 / PM2.5 / CO₂ / TVOC / 空气质量综合
- **AQ advice banner** — appears only when CO₂ ≥ 1000 ppm or
  PM2.5 ≥ 35 µg/m³, color-coded by severity
- 3-column device grid with frosted cards, live state from
  WebSocket

### Scenes
- Tap a scene tile → backend activates it, devices update live
- **Long-press a scene tile** → detail dialog showing which
  devices will be touched and what values they'll get

### Sidebar bottom block
- Music mini widget (play/pause/next/prev with animated progress,
  5-track mock catalog on the backend)
- 3-day **weather forecast pills** (icon + high/low + rain chance)
- Connection dot + online/offline label
- Activity history button → opens the full timeline

### Activity timeline
- Bounded ring buffer of the most recent 50 events (device
  toggles, scene activations, automation changes, system events,
  music changes)
- Dialog with category filter chips: 全部 / 设备 / 场景 / 自动化 / 系统
- Rebuilds live as new events arrive

### Notification banner
- Slides down from the top whenever a new activity event
  appears, auto-dismisses after 4 s, or tap to dismiss
- Offset from the sidebar so it never overlaps

### Energy / Automations / Security / Settings tabs
- Per-room power + today's kWh + totals
- Automation rule toggles (fire-and-forget, optimistic)
- Mock camera tiles (placeholder imagery)
- Backend connection info, revision counter, screen-saver timeout
  control

### Screen saver (premium lock screen)
- **Time-of-day aware gradient** — 7 color palettes for dawn /
  morning / noon / afternoon / sunset / evening / night
- **Breathing radial glow** (6 s animation)
- Star field overlay at night (20:00 – 05:00), with twinkle
- Big split clock with animated blinking colon (196 pt)
- Greeting badge + date + weekday
- 4 hero stat pills: 室内均温 / 实时功耗 / 在线设备 / 室内 PM2.5
- Glass weather hero card with 3-day forecast strip
- Now-playing overlay (only when music is playing)
- Animated "上滑唤醒" hint

## Backend features

See `backend/README.md` for the full breakdown. Highlights:

- Live simulator for every room: temperature / humidity / power /
  kWh / PM2.5 / CO₂ / TVOC, drifting on a 5 s tick
- Outdoor weather with 3-day forecast
- Scene activation mutates the underlying devices via the driver
  layer — real MQTT devices would physically move when a scene
  fires
- **`devices.yaml` real-device integration** — drop a config file
  on the Pi and individual devices / sensors / rooms swap from
  simulated to real, with **no code changes**. Supports:
  - Zigbee2MQTT lights / climates / covers
  - Tasmota switches (cmnd/stat topic convention)
  - Home Assistant REST entities
  - MQTT sensors replacing individual `RoomTelemetry` fields
  - Brand-new rooms and devices declared entirely in YAML

The simulator and real drivers **coexist**: a partial config is
valid, and unspecified fields keep drifting.

---

## Contributing guidance (for the next AI)

- Keep each new feature behind a small named widget. Big build
  methods are OK — `main.dart` is deliberately one file — but
  each top-level widget should be under ~200 lines.
- Keep `data.dart` free of widget imports so models stay
  reusable and testable.
- New wire types go into `api.dart`. Mirror the Python Pydantic
  model exactly, including snake_case fallbacks in `fromJson`
  constructors so older backends stay compatible.
- New WebSocket frame types go in `api.dart` (`sealed class
  PushEvent`) + `data.dart` (`HomeRepository._onPush` switch).
- Backend changes that break the wire protocol require updating
  both `models.py` on the Python side AND the matching fromJson
  in `api.dart`. The backend's dataclasses use `Field(alias=...)`
  so it serializes in camelCase.
- Real-device drivers go in `backend/smart_home_backend/drivers.py`
  following the `Driver` protocol (two async methods). Wire them
  up by editing the driver-routing block in `state.py:load()`.
