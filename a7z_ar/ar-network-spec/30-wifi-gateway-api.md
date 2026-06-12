# WiFi Data Plane — Smart-Home Gateway API

**Server**: `smart-home-backend` (FastAPI) on the qsm368 gateway, `192.168.3.200:8765`, bound `0.0.0.0`.
**Clients**: A7Z smart-home UI (`smart_home_slint_a7z`) and the bike-mode gateway panel (`ar-hud-slint/src/gateway_client.rs`).
**Transport**: WiFi (home LAN). This is the **data plane** — home telemetry and control. BLE is not involved here (see `00-network-architecture.md`).

---

## 1. Auth

Bearer-token middleware `ar_token_gate`:
- **Loopback exempt** — requests from `127.0.0.1` skip the gate (local UI on the gateway itself).
- LAN requests must send `Authorization: Bearer <token>`. The WS endpoint takes the token as a `?token=` query param instead, because FastAPI WS dispatch bypasses HTTP middleware.
- Token is generated once (`secrets.token_urlsafe(24)`) into `/etc/smart-home-backend.env` (chmod 600) on the server; the A7Z client reads it from `/etc/ar-hud/env` (or `/etc/smart-home-client/env`).

| Caller | Result |
|--------|--------|
| loopback, no token | 200 (exempt) |
| LAN, no/invalid token | 401 |
| LAN, valid token | 200 |

---

## 2. Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/ar/snapshot` | one-shot full state at boot (slim AR schema, ~2.5 KB vs ~7.9 KB `/api/state`) |
| `WS` | `/api/ar/ws?token=…` | live stream: server pushes projected frames; subscribes `store.subscribe(forward)` |
| `POST` | `/api/ar/control` | client → server command (`ArControlRequest`) |

The WS endpoint projects every full-fat internal frame down to the slim AR
schema before sending; non-AR frame kinds are dropped server-side.

---

## 3. Schema (slim AR views)

Pydantic models (`smart_home_backend/models.py`, "Phase 9: AR remote terminal").
All are projected/slim views of existing state — no new persisted state.

| Model | Fields (summary) |
|-------|------------------|
| `ArSnapshot` | rooms[], devices[], scenes[], recent_alerts[], security_mode, asr, revision |
| `ArDevice` | id, name, room, type (`light`/`ac`/`tv`/…), on, value, reachable |
| `ArRoomTelemetry` | room, temp_c, humidity, pm25, … |
| `ArScene` | id, name, active |
| `ArAlert` | severity (`info`/`warn`/`critical`), text, room, ts |
| `ArControlRequest` | one `CtlCmd` (see §4) |

### 3.1 WS frame union `ArWsFrame`
Tagged union (`#[serde(tag="kind", rename_all="snake_case")]` on the client):
`snapshot` · `device_update` · `room_telemetry` · `scene` · `alert` ·
`security_mode` · `asr`. Each carries the matching slim model.

---

## 4. Control commands (`CtlCmd`)

Client → server over `POST /api/ar/control`:

| Variant | Payload | Effect |
|---------|---------|--------|
| `Scene` | scene id | activate a scene (home / movie / sleep …) |
| `DeviceToggle` | device id | flip on/off |
| `DeviceValue` | id, value (f64) | set brightness / temp / volume |
| `SecurityMode` | mode string | change security mode |
| `AlertAck` | — | acknowledge the active alert |

**Closed loop**: `POST /api/ar/control` → backend mutates store → broadcast →
`device_update` echoes back over WS in < 1 s → UI re-renders. Verified in the
2026-05-31 integration sprint (`a7z_ar/docs/CHANGELOG-2026-05-31.md`).

---

## 5. Client architecture (A7Z)

`ar-hud-slint/src/gateway_client.rs` (and the smart-home UI's `api.rs`):
- dedicated thread + current-thread tokio runtime;
- `reqwest` pulls `/api/ar/snapshot` once at boot;
- `tokio-tungstenite::connect_async` holds the live WS, exponential backoff ≤ 10 s on disconnect;
- `ctl_bridge.rs` POSTs `/api/ar/control` with a bounded retry ring buffer (32) for offline.

Gated on `GATEWAY_URL` being set, so a unit with no gateway config runs as a
pure bike HUD (the WiFi layer is strictly additive).

---

## 6. Relationship to BLE

The gateway also advertises BLE (`qsm368_home` + the membership UUID) — but that
is **only** for discovery-filter membership and a liveness hint, never data. If
WiFi is up, all home data flows here. See `00-network-architecture.md` §6 for
why the gateway's BLE RF is not a usable data path.
