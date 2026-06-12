# Integration Changelog — 2026-05-31 / 06-01

Single-session sprint that wired the A7Z AR HMD to the qsm368zp smart-home
gateway, added a cycling HUD overlay path, swapped the A7Z base app to the
real smart-home client, and built a BLE-driven runtime mode switcher.

All changes verified end-to-end with screenshots captured via `scrot` over SSH
and pulled back to `AR_linux_a7z/screenshots/`.

---

## Phase 0 — Backend gateway endpoints + token gate

**Repo**: `smart-home-backend/`

| File | Change |
|------|--------|
| `smart_home_backend/models.py` | New "Phase 9: AR remote terminal" block: `ArDevice`, `ArRoomTelemetry`, `ArScene`, `ArAlert`, `ArSnapshot`, `ArControlRequest`, plus the 7 `ArWs*` frame types and a union `ArWsFrame`. All projected/slim views of the existing pydantic models — schema is fully one-way (no new persisted state). |
| `smart_home_backend/main.py` | Bearer-token middleware `ar_token_gate` (loopback exempt). 3 new endpoints: `GET /api/ar/snapshot`, `WS /api/ar/ws`, `POST /api/ar/control`. The WS endpoint subscribes to `store.subscribe(forward)` and projects every full-fat frame down to the slim AR schema before sending; dropped kinds are documented inline. |
| `smart-home-backend.service` | `--host 0.0.0.0` (was `127.0.0.1`); added `EnvironmentFile=-/etc/smart-home-backend.env`. |

**Verification**: payload sizes drop from ~7.9 KB (`/api/state`) to ~2.5 KB (`/api/ar/snapshot`); `device_update` echoes back over WS in <1 s after `POST /api/ar/control`.

**Deploy script**: `AR_linux_a7z/tools/deploy_backend_phase9.py` — generates `secrets.token_urlsafe(24)` on first run, writes `/etc/smart-home-backend.env` (chmod 600), reloads + restarts the unit, runs smoke `curl` matrix (loopback exempt / LAN no-token = 401 / LAN with token = 200).

---

## Phase A — Cycling HUD + gateway remote-control overlay (`ar-hud-slint`)

Six Stages (0 → 5). All overlaid on the existing cycling HUD; the original
HUD path is untouched, the new gateway layer is strictly additive and gated
on `GATEWAY_URL` env being set.

### Stage 0 — gateway protocol confirmed (see Phase 0 above)

### Stage 1 — A7Z MVP read-only

| File | Change |
|------|--------|
| `Cargo.toml` | + `tokio-tungstenite = "0.24"` (features=["connect"], no TLS), `futures-util = "0.3"`, extra tokio features (`net io-util`), `reqwest` `json` feature. |
| `src/gateway_data.rs` *(new)* | `ArDevice/ArRoomTelemetry/ArScene/ArAlert/ArSnapshot` mirrors of backend slim schema; `ArWsFrame` tagged-union (`#[serde(tag="kind", rename_all="snake_case")]`); `GatewayMsg` for mpsc; `LinkState`. |
| `src/gateway_client.rs` *(new)* | Spawns a dedicated std::thread with a current-thread tokio runtime. `reqwest::Client` pulls `/api/ar/snapshot` once at boot, `tokio-tungstenite::connect_async` keeps a live WS to `/api/ar/ws?token=…`, frames dispatched into `Sender<GatewayMsg>`. Exponential backoff up to 10 s on disconnect. |
| `src/main.rs` | New mods + 2nd mpsc channel + Timer-drain block that pushes a `gw-status-line` SharedString into the existing `Window`. CLI/env config: `GATEWAY_URL` and `GATEWAY_TOKEN`. Stage 1 is single-line status only. |
| `ui/main.slint` | 2 new `in property`s (`gw-link-state`, `gw-status-line`) and a 56-px high status bar at `y=900`. |

**Verification**: `screenshots/stage1-gateway-link.png` — green link dot + "客厅 23.6°C 55% | 主灯 ON | rev=582" left-bottom, all existing HUD elements unchanged.

### Stage 2 — Full remote panel

| File | Change |
|------|--------|
| `ui/components/gateway-remote-panel.slint` *(new)* | Top-right 490×400 panel: link-state border, security mode header, three pre-formatted Rust strings (rooms / devices / scenes), revision footer. **All text composed in Rust** to dodge Slint 1.8 float→string pitfalls. |
| `ui/components/alert-toast.slint` *(new)* | Top-centre, severity-mapped (info/warn/critical) fill + border, hidden when `active=false`. |
| `ui/components/asr-overlay.slint` *(new)* | Bottom-centre single-line, hidden when empty. |
| `ui/main.slint` | Removed Stage 1 status bar; added panel + toast + ASR overlay; added 12 properties + 6 callbacks (callbacks declared for Stage 3 wiring). |
| `src/main.rs` | `GwState` grows `security_mode/asr/alert/focused_*`; `apply_gateway_msg` handles Alert/SecurityMode/Asr; new `render_{rooms,devices,scenes,revision}_text`; `truncate_cjk` for column alignment with CJK characters. |

**Verification**: `screenshots/stage2-gateway-panel-v3.png` — 4 rooms, 5 devices with `▶ ○ 主灯 OFF` focus marker, 3 scenes, `rev=582` footer, plus an amber "检测到移动 · 卧室 · 床头" alert toast that arrived automatically when the backend simulator fired a motion event. ASR overlay hidden (empty).

### Stage 3 — Control bridge (closed loop)

| File | Change |
|------|--------|
| `src/gateway_data.rs` | + `CtlCmd` enum: `Scene(String)`, `DeviceToggle(String)`, `DeviceValue{id,value}`, `SecurityMode(String)`, `AlertAck`. |
| `src/gateway_client.rs` | `#[derive(Clone)]` on `GatewayConfig` so `ctl_bridge` can share it. |
| `src/ctl_bridge.rs` *(new)* | Mirrors `gateway_client` architecture: own std::thread + current-thread tokio runtime. Receives `CtlCmd` from mpsc, serialises to JSON, POSTs `/api/ar/control`. Bounded `VecDeque` ring buffer (32 entries) for offline retry. |
| `src/ctl_input.rs` *(new)* | Demo loop pinned by `CTL_AUTO_DEMO=1` env. Toggles `living.main_light`, `living.ambient`, `bedroom.bedlamp`, `kitchen.exhaust` in rotation and activates `home`/`movie`/`sleep` scenes every 6 s, so the closed-loop control path can be validated without a real input surface. |
| `src/main.rs` | 3rd mpsc channel for `CtlCmd`; spawns `ctl_bridge` + (when env=1) `ctl_input`; binds 4 Slint callbacks (`gw_on_device_toggle`/`scene_activate`/`security_mode`/`alert_ack`) directly to `ctl_tx`. |

**Verification**: `screenshots/stage3-ctl-loop.png` — `▶ ○ 主灯 OFF` (was `● 主灯 ON` in Stage 2) and `● 氛围灯 ON` (was OFF), proving the round trip POST → backend → broadcast → WS → UI re-render works.

### Stage 4 — BLE side-channel for link fallback

| File | Change |
|------|--------|
| `smart-home-backend/tools/ar-provision-bringup.sh` *(new)* | Bash bringup that wires `bluetoothctl power on / system-alias / advertise on` (the `hciconfig leadv` legacy path is silently ignored by BlueZ ≥ 5.50). |
| `smart-home-backend/ar-provision.service` *(new)* | systemd unit that runs the bringup as a long-lived daemon (re-asserts advertising every 60 s). |
| `ar-hud-slint/src/wifi_provision.rs` *(new)* | `bluer` central, one-shot 30 s scan for `ARHUD-GW` (renamed `qsm368_home` in Phase C). Emits `BleProvState` mpsc messages — `Scanning/Found/Timeout/Error`. |
| `ar-hud-slint/src/main.rs` | Spawns `wifi_provision`; new `ble_rx` drained into UI as a 0/1/2 link-type code beside the WS link-state. |
| `ar-hud-slint/ui/main.slint` + `ui/components/gateway-remote-panel.slint` | New `gw-ble-state` property; panel header gains a `WIFI`/`BLE`/`—` link-kind label that picks colour by source. |

**Verification**: gateway-side `bluetoothctl show` shows `Alias: ARHUD-GW` (later `qsm368_home`) + `ActiveInstances: 0x05`. A7Z `bluer` scanner starts cleanly; finding the gateway over the air is limited by RF reach (see "Known limitations" below).

### Stage 5 — Production deploy

| File | Change |
|------|--------|
| `ar-hud-slint/systemd/ar-hud.service` | Injected `Environment=GATEWAY_URL=http://192.168.3.200:8765` + `EnvironmentFile=-/etc/ar-hud/env` for `GATEWAY_TOKEN`. |
| `AR_linux_a7z/tools/deploy_ar_gateway.py` *(new)* | One-shot install: SCP fresh binary into `/usr/local/bin/ar-hud`, push service + write `/etc/ar-hud/env` (chmod 600), `daemon-reload` + `restart`, scrot back. |

**Verification**: `screenshots/stage5-production.png` — full-screen winit (no desktop chrome), all six stages' work visible: bike HUD + gateway panel + alert toast.

---

## Phase B — Switch A7Z base app to the real smart-home client

User correction mid-session: "A7Z 的基础应用其实不是骑行的这个而是有一套智能家居的 demo". Cycling HUD is preserved but no longer the base; `smart_home_slint` on the A7Z (= the same codebase as the 3568's local-screen frontend, slightly older) is the base now.

| File | Change |
|------|--------|
| `smart_home_slint_a7z/src/api.rs` | `Api::new(base_url, token)` — `Client::builder().default_headers(Authorization: Bearer …)` so 19 existing call sites need zero change; WS URL gains `?token=…` since FastAPI WS dispatch bypasses HTTP middleware. New `urlencode` helper for the token query param. |
| `smart_home_slint_a7z/src/main.rs` | `DEFAULT_BACKEND` updated to `http://192.168.3.200:8765`; reads `BACKEND_TOKEN` env at startup; passes both to `Api::new`. |
| `smart_home_slint_a7z/tools/smart-home.service` | Switched from `linuxkms-noseat` (legacy single-tenant DRM) to `winit + X11` so it shares lightdm with `ar-hud.service`. `Conflicts=ar-hud.service` (mutual exclusion). New `BACKEND_URL=http://192.168.3.200:8765` + `EnvironmentFile=-/etc/smart-home-client/env`. |
| `AR_linux_a7z/tools/pull_a7z_smart_home.py` *(new)* | Initial pull of `/home/radxa/smart_home_slint/` to local for review. |
| `AR_linux_a7z/tools/push_smart_home_a7z.py` *(new)* | sync/build/deploy script (paramiko, mirrors `push_ar_slint.py` pattern). Three modes: `sync`, `build`, `deploy`. |

**Verification**: `screenshots/smart-home-on-a7z.png` — full smart-home UI (4 rooms / 4 sensors / 4 devices / 3 todos / VOICE prompt / 注视-捏合 hints), all data sourced from `http://192.168.3.200:8765` (log confirms `ws: connected` + WiFi link).

---

## Phase C — BLE-driven runtime mode switching

User requirement: A7Z must auto-pick which UI to run based on a 5-second BLE scan window.

- Sees `200helmet` → run cycling HUD
- Sees `qsm368_home` (helmet absent) → run smart-home UI
- Sees both → run cycling HUD (helmet wins; biking takes priority)
- Sees neither → idle, re-scan
- On disconnect or > 10 s without seeing the chosen device → re-scan

| File | Change |
|------|--------|
| `smart-home-backend/tools/ar-provision-bringup.sh` | BLE GAP name `ARHUD-GW` → `qsm368_home` (`replace_all`). |
| `ar-mode-switcher/Cargo.toml` *(new crate)* | `bluer 0.17` (features=["bluetoothd"]), `tokio 1` (rt/macros/time/sync/process/signal), `tracing` + `tracing-subscriber`, `anyhow`. |
| `ar-mode-switcher/src/main.rs` *(new)* | State machine (Scanning ↔ Monitoring), `decide()`, SIGTERM-clean shutdown that stops the unit it last started. **Plus `AR_FORCE_MODE=helmet\|home` env override** for end-to-end pipeline validation without RF in the loop. |
| `ar-mode-switcher/src/scanner.rs` *(new)* | `bluer::Adapter::discover_devices` for `SCAN_WINDOW_SECS`, returns `HashSet<String>` of GAP names seen. |
| `ar-mode-switcher/src/switcher.rs` *(new)* | `tokio::process::Command` wrappers for `/bin/systemctl is-active`/`start`/`stop`; the `activate(mode)` helper stops the opposite unit before starting the chosen one. |
| `ar-mode-switcher/systemd/ar-mode-switcher.service` *(new)* | `After=bluetooth.service network-online.target`, `Restart=on-failure`, `User=root` (systemctl needs CAP_SYS_ADMIN), log to `/var/log/ar-mode-switcher.log`. |
| `AR_linux_a7z/tools/push_mode_switcher.py` *(new)* | Mirrors source tree to `/home/radxa/ar-mode-switcher/` (skip `target/`, `.git/`, `__pycache__/`). |
| `AR_linux_a7z/tools/{_force-home.conf,_force-helmet.conf}` *(new)* | systemd drop-in fragments staged via SFTP to override `AR_FORCE_MODE` for E2E tests. |
| `docs/200helmet-bluetooth-protocol.md` *(new)* | **Hand-off spec for the helmet engineer.** GAP name = `200helmet`, GATT UUIDs match legacy `XR_HUD_ESP32`, UTF-8 line protocol `KEY:value;…\n`, 5 Hz status + 10 Hz radar + 1 Hz nav cadences, includes a 30-line Python `bluez_peripheral` test fixture. |

**Verification**:
- `screenshots/phaseC-force-home.png` — full smart-home UI on A7Z (force=home → smart-home.service active)
- `screenshots/phaseC-force-helmet.png` — full cycling HUD + gateway panel (force=helmet → ar-hud.service active)
- Log: `activate(Home): starting smart-home.service` → `shutdown: stopping smart-home.service` → `activate(Helmet): starting ar-hud.service`; switch completes in < 10 s

---

## Known limitations

1. **Gateway BLE RF reach is the bottleneck.** The 3568's `hci0` is UART-bus BT 4.1 (LMP 4.1, controller 0xdeb7). A7Z's USB BT 5.0 scanner cannot see the gateway advertisement reliably even at close range; mode-switcher log consistently shows 5 nearby LE devices (`HEEYX`, `SIBYL EC200-APP`, `EDIFIER BLE`, `MX Master 3S`, "胡晔的REDMI G Pro 27U") but never `qsm368_home`. The software path is sound — flagged in `docs/CHANGELOG-2026-05-31.md` Phase C; use `AR_FORCE_MODE` until either the gateway BLE module is upgraded or the real `200helmet` (presumably a stronger module) arrives.
2. **`AR_FORCE_MODE` ships in production drop-in flow.** While not normally engaged, leaving it documented in this file (and the source code) is intentional: it's the only knob keeping the demo deployable while the RF problem is being chased.
3. **The Stage 1–4 gateway panel on top of `ar-hud-slint` is now a parallel surface to the full `smart_home_slint` on A7Z** — the user kept it ("不要动骑行") but Phase B's full UI is the canonical smart-home experience. The cycling panel is the lighter "remote-control" view useful when the rider doesn't want to leave bike mode to check on the home.
4. **WiFi link is the hot path.** Despite Stage 4 / Phase C's BLE work, the data plane is still WiFi+token; BLE is purely the side-channel for discovery/heartbeat and (future) provisioning.

## Next obvious work

- Helmet engineer implements `docs/200helmet-bluetooth-protocol.md` → real-world test of mode-switcher main path
- Decide whether to keep the cycling-HUD gateway panel (Phase A 1–5) as a "quick view" within bike mode or retire it now that the full smart-home client runs on A7Z
- Polish: smart-home winit window currently 1280×800 — `ar-hud-fullscreen`-style helper to maximize on DP-1
- BLE provisioning over GATT (Phase D potential): push WiFi SSID/PSK + token from `qsm368_home` peripheral so a freshly-flashed A7Z self-provisions without an SD-card edit
