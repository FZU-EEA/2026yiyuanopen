# Phase 8 — Full Front-/Back-end Decoupling

The first migration plan (`MIGRATION_PLAN.md`) tracked the Flutter → Slint
port and ended with **all four phases 0-7 ✓** — the Slint UI shipped to
the board and ran at ~62 fps.  This second plan covers what was left
unfinished by that port: the UI still owned several integrations that
properly belong to the backend.

## Problem statement

At `fd687dc6` (the commit currently running on the board, 2026-05-19),
the Slint UI process talks **directly** to seven separate endpoints:

| client in UI | target | what UI owns |
|---|---|---|
| `src/api.rs` | FastAPI `127.0.0.1:8765` | ✓ legitimate backend client |
| `src/camera.rs` | MJPEG `127.0.0.1:8090` | ✓ frame decode (perf-critical) |
| `src/mqtt.rs` | MQTT `192.168.3.193:1883` | ✗ DSLamp JSON protocol parser |
| `src/xiaomi.rs` | bridge `127.0.0.1:8088` | ✗ MIoT did/prop/action client |
| `src/wifi.rs` | shells `nmcli` | ✗ scan/connect/radio control |
| `src/bluetooth.rs` | shells `bluetoothctl` | ✗ scan/pair/connect control |
| `main.rs` inline | sensor `106.126.2.127:5000` | ✗ EC200U cloud polling |

The four ✗ rows are **business logic baked into the UI binary**.  Any
change to MQTT topic format, MIoT property mapping, nmcli output
parsing, bluetoothctl command set, or EC200U schema requires a
cross-compile of the Rust binary and a redeploy.  At ~25 MB and a
~3-minute build on the dev box this slows iteration.

## Goal

After Phase 8 the UI process talks to **exactly one** endpoint:
`http://127.0.0.1:8765/api/*` plus its WebSocket `/api/ws`.  Every
hardware/cloud integration lives in the Python backend; the Rust
binary can stay frozen for weeks while the backend evolves.

```
┌───────────────────────────────────────────────────────────────────┐
│                        smart_home (Slint UI)                      │
│  api.rs — single HTTP+WS client (extended with ~20 new methods)   │
│  camera.rs — MJPEG decode (unchanged)                             │
│  models.rs — pure serde DTOs (no protocol logic)                  │
└──────────────────────────────┬────────────────────────────────────┘
                               │ REST + WS, loopback only
┌──────────────────────────────┴────────────────────────────────────┐
│                  smart-home-backend (FastAPI)                     │
│  /api/devices /scenes /automations /family ... (existing)         │
│  /api/lamps    drivers.mqtt_dslamp     ─►  127.0.0.1:1883         │
│  /api/xiaomi   drivers.xiaomi          ─►  embedded MIoT bridge   │
│  /api/wifi     drivers.wifi            ─►  nmcli                  │
│  /api/bluetooth drivers.bluetooth      ─►  bluetoothctl           │
│  /api/state.telemetry.ec_*  drivers.ec200u_sensor ─► cloud:5000   │
└──────────────────────────────┬────────────────────────────────────┘
                               │
            ┌──────────────────┼─────────────────┐
            ▼                  ▼                 ▼
       mosquitto         NetworkManager      BlueZ (hci0)
       (loopback)            (wlan0)
```

## MQTT topology decision

DSLamp's MQTT broker was previously hosted on `192.168.3.193`, a
separate machine on the LAN.  Phase 8 moves the broker onto the
RK3568 board itself (`mosquitto` listening on `127.0.0.1:1883`) so
the smart-home setup has zero external machine dependencies.  The
DSLamps will need their `MQTT_HOST` reconfigured to point at the
board's LAN IP — separate ESP32 firmware update, not in this PR.

## Commit plan

This branch (`decouple/ui-backend-split`) is rebased on `fd687dc6`
and lands as a series of small, independently revertible commits:

| # | commit | scope | rollback impact |
|---|---|---|---|
| 1 | `docs: Phase 8 migration plan` | this file | doc-only |
| 2 | `mosquitto: local broker config + systemd unit` | new files only | broker not running yet |
| 3 | `backend: drivers package skeleton` | new dir, empty `__init__.py` | no behaviour change |
| 4 | `backend: drivers/mqtt_dslamp.py + LampState models + state hooks` | additive | endpoints not wired yet |
| 5 | `backend: drivers/xiaomi.py + embedded MIoT mock` | additive | endpoints not wired yet |
| 6 | `backend: drivers/wifi.py (nmcli wrapper)` | additive | endpoints not wired yet |
| 7 | `backend: drivers/bluetooth.py (bluetoothctl wrapper)` | additive | endpoints not wired yet |
| 8 | `backend: drivers/ec200u_sensor.py` | additive | EC metrics still come from UI |
| 9 | `backend: wire /api/lamps /xiaomi /wifi /bluetooth into FastAPI app` | endpoints live, both old & new sources available | UI still talks directly to old sources too |
| 10 | `ui: models.rs — promote LampState/Network/etc to pure DTOs` | refactor; no behaviour change | safe to land alone |
| 11 | `ui: api.rs — ~20 new methods covering /api/lamps /xiaomi /wifi /bluetooth` | additive | UI still has direct clients; not used yet |
| 12 | `ui: main.rs — switch lamps/xiaomi/wifi/bluetooth/ec to api.rs` | replace ~58 call sites; deletes 4 listener tasks | rollback by reverting only this commit |
| 13 | `ui: delete src/{mqtt,xiaomi,wifi,bluetooth}.rs + drop rumqttc` | hard delete | binary shrinks ~2 MB |
| 14 | `deploy: smart-home.service trims, drop fake-xiaomi-bridge.py` | service unit + remove file | re-enable old bridge to roll back |

Commits 1-9 are additive — the running v=fd687dc6 binary keeps
working unchanged while the backend gains the new endpoints.  At
commit 9 a developer could deploy backend-only and start exercising
the new endpoints (e.g. with `curl`) without touching the UI binary.

Commits 10-13 update the UI.  After commit 13 the UI binary
**must** ship with the new backend (it has no fallback path).

Commit 14 strips deprecated artifacts; it can land any time after 13.

## Acceptance criteria

- `pytest smart-home-ui/backend/` passes (new tests cover the
  drivers using fake `nmcli` / `bluetoothctl` / `aiomqtt` shims).
- `cargo check` and `cargo build --release` succeed for the Slint
  client on both `x86_64-pc-windows-msvc` and `aarch64-unknown-linux-gnu`.
- Manual sanity on the board:
  1. `systemctl status mosquitto smart-home-backend smart-home` all green
  2. `curl 127.0.0.1:8765/api/wifi/status` returns JSON
  3. UI's Settings tab still scans/connects WiFi & Bluetooth
  4. UI's MQTT tab shows DSLamp strips and toggles work
  5. UI's 米家 tab shows mock devices (mock still acceptable until
     the real MIoT bridge ships)
  6. EC200U card on the home screen shows latest telemetry

## Non-goals

- Replacing the EC200U cloud endpoint with on-device sensors —
  separate Phase 9.
- Implementing a real MIoT client — `drivers.xiaomi` keeps the
  same mock devices the fake bridge used.  Production MIoT will
  drop in behind the same REST contract later.
- Auth on the backend — still loopback-only.  Putting it on the
  LAN is a separate hardening task.
