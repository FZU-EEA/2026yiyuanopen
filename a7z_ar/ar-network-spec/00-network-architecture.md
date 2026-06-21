# AR Device Network — Overall Architecture (WiFi + BLE)

The complete device network behind the A7Z AR HMD: every device, both the
**WiFi data plane** and the **BLE planes** (discovery, telemetry, input), how
they address and identify each other, and how data flows end to end.

This is the map; the per-protocol detail lives in the sibling specs:
- `10-ble-connection-scheme.md` — how the A7Z holds many BLE links at once + mode arbitration
- `20-ble-helmet-protocol.md` — helmet telemetry GATT
- `21-ble-glove-protocol.md` — control-glove GATT
- `30-wifi-gateway-api.md` — smart-home gateway HTTP/WS API

---

## 1. Device inventory

| Device | HW | Role | IP (WiFi) | BLE GAP name | Planes |
|--------|----|------|-----------|--------------|--------|
| **A7Z** (Radxa Cubie A7Z) | AIC8800D80 BT 5.4, USB; IMG BXM GPU | **BLE central + display**; runs `ar-ble-hub`, `ar-hud.service` / `smart-home.service` | `192.168.3.203` | (central, also `OPTIC HUD`) | BLE central (all) + WiFi client |
| **qsm368 gateway** (QSM368ZP-WF, RK3568) | RTL8821CS WiFi/BT (UART BT 4.1) | smart-home backend (`smart-home-backend`, FastAPI :8765); BLE membership beacon | `192.168.3.199` | `qsm368_home` | WiFi server + BLE beacon |
| **Helmet** (ESP32, `200helmet`) | ESP32 + sensors/GPS/radar | bike telemetry source (GATT server) | — | `200helmet` (legacy `XR_HUD_ESP32`) | BLE peripheral (telemetry) |
| **Glove L/R** (ESP32-S3, *future*) | 5 bend + IMU + haptic | control input (GATT server) | — | `glove_L` / `glove_R` | BLE peripheral (input) |

> Helmet & gloves have **no IP** — they never touch WiFi. The gateway's data is
> **WiFi only**; its BLE beacon exists purely so the discovery filter can see it
> as a network member (its BT 4.1 RF is too weak to rely on — see §6).

---

## 2. The two planes

```
                          ┌─────────────────────────── A7Z (AR HMD) ───────────────────────────┐
                          │  ar-ble-hub  =  SOLE owner of hci0  (BLE central, AIC8800D80)        │
                          │                                                                      │
   BLE  ░░░░░░░░░░░░░░░░░░░┼░░  input plane (persistent, both modes)                              │
   glove_L ●──────────────┼──► GATT Notify ─┐                                                     │
   glove_R ●──────────────┼──► GATT Notify ─┴─► fuse → /dev/uinput → active UI                    │
                          │                                                                      │
   200helmet ●────────────┼──► GATT Notify ───► telemetry → ar-hud (bike mode)                    │
                          │                                                                      │
   qsm368_home ◌··········┼··► ADV beacon (membership UUID) ─┐                                     │
                          │   home WiFi SSID associated? ────┴─► MODE ARBITER (helmet?bike:home)   │
                          │                                                                      │
   WiFi ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓┼▓▓  data plane                                                          │
   ════════════════════════┼══► HTTP/WS to gateway 192.168.3.199:8765 (token) ◄══ smart-home UI    │
                          └──────────────────────────────────────────────────────────────────────┘
                                     ▓ WiFi (data)                ░ BLE (discovery/telemetry/input)
```

**Plane split — the core design rule:** BLE carries *discovery, telemetry, and
input*; WiFi carries the *home data* (HTTP/WS). The gateway's BLE is only a
membership beacon, never a data path.

### 2.1 BLE plane — three roles
| Sub-plane | Devices | Direction | Detail |
|-----------|---------|-----------|--------|
| Discovery / arbitration | all (membership UUID) + home WiFi | A7Z observes | `10-ble-connection-scheme.md` §3–4, §9 |
| Telemetry | `200helmet` → A7Z | peripheral → central, Notify | `20-ble-helmet-protocol.md` |
| Input | `glove_L/R` → A7Z (+ haptic back) | bidirectional GATT | `21-ble-glove-protocol.md` |

### 2.2 WiFi plane — home data
A7Z ↔ gateway `192.168.3.199:8765`: `GET /api/ar/snapshot` (boot), `WS
/api/ar/ws?token=` (live), `POST /api/ar/control` (commands), Bearer-token
gated. Full spec: `30-wifi-gateway-api.md`.

---

## 3. Identity & addressing registry

Single source of truth for who-is-who. All identifiers are **fixed and known
a-priori** (this is what lets the A7Z filter discovery and reject foreign
devices — see `10-ble-connection-scheme.md` §8).

### 3.1 Network (WiFi)
| Item | Value |
|------|-------|
| Home WiFi SSID | **fixed**, configured as `AR_HOME_SSID` (drives "at home" detection) |
| Gateway IP:port | `192.168.3.199:8765` |
| A7Z IP | `192.168.3.203` |
| Auth | Bearer token in `/etc/smart-home-backend.env` (server) / `/etc/ar-hud/env` (client); loopback exempt |

### 3.2 BLE GAP names
`200helmet` (helmet, legacy `XR_HUD_ESP32` also accepted) · `glove_L` ·
`glove_R` · `qsm368_home` (gateway beacon) · `ar_radar` (omni radar peripheral,
BLE transport — see `23-ble-radar-protocol.md`). Case-sensitive, no MAC suffix —
name is the role anchor (MAC may churn across resets).

### 3.3 BLE service / characteristic UUIDs
| UUID | Meaning |
|------|---------|
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` | **network-membership** marker (every device advertises it; seeds the A7Z discovery filter) |
| `4fafc201-1fb5-459e-8fcc-c5c9c331914b` | helmet telemetry **service** |
| `beb5483e-36e1-4688-b7f5-ea07361b26a8` | helmet telemetry **characteristic** (Notify) |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001` | glove **service** |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002` | glove **input** characteristic (Notify) |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0003` | glove **status** characteristic (Notify) |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0004` | glove **control/haptic** characteristic (Write) |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005` | radar **service** (omni threat, BLE transport) |
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006` | radar **threat-line** characteristic (Notify) — `RADAR:`/`RADAR_OK:` lines |

---

## 4. End-to-end data flows

**Bike telemetry** — `200helmet` IMU/GPS/radar → GATT Notify (binary `KEY:value`
lines, optional `*HH` checksum) → A7Z `ar-ble-hub` → ar-hud UI (speed / heading
map / radar bars). One-way; glasses never write to the helmet.

**Glove input** — `glove_L/R` 5-bend + IMU → 28-byte framed Notify (SOF/LEN/
CRC8/EOF) → `ar-ble-hub` parses + validates → InputEvent → `/dev/uinput` →
whichever UI is active. Haptic confirmations go back over the control char.

**Home control** — gateway sensors/devices → backend store → `WS /api/ar/ws`
(slim projected frames) over **WiFi** → A7Z smart-home UI. User action → `POST
/api/ar/control` → backend → broadcast → echoes back over WS (closed loop).

**Mode arbitration** — helmet present (BLE) → Bike; else home WiFi SSID
associated → Home; with hysteresis. Full state machine + leaving/returning-home
scenarios: `10-ble-connection-scheme.md` §9.

---

## 5. Software components (where each plane lives)

| Component | Repo | Plane(s) |
|-----------|------|----------|
| `ar-ble-hub` | `ar-ble-hub/` | BLE central: discovery+filter, glove input → uinput, helmet telemetry, mode arbiter |
| `ar-hud` | `ar-hud-slint/` | bike UI; `ble.rs` (single-source helmet), `ble_multi.rs` (multi-source prototype), `gateway_client.rs` (WiFi) |
| `smart-home` UI | `smart_home_slint_a7z/` | home UI; WiFi client to gateway |
| backend | `smart-home-backend/` | gateway FastAPI; `/api/ar/*`; BLE membership beacon (`tools/ar-provision-bringup.sh`) |
| `ar-mode-switcher` | `ar-mode-switcher/` | **v1** (superseded by `ar-ble-hub`); single-source mode switch |

---

## 6. Known constraints

1. **Gateway BLE RF is weak** (RK3568 UART BT 4.1): the A7Z cannot reliably see
   `qsm368_home` over the air. → home detection is keyed on the **home WiFi
   SSID**, not the BLE beacon; the beacon only carries the membership UUID for
   discovery-filter membership.
2. **Controller concurrency** ≈ 14 simultaneous LE links (AIC8800D80, measured:
   14 LE ACL buffers + 14-slot white list). Current load = helmet + 2 gloves = 3,
   large headroom. (`10-ble-connection-scheme.md` §6.)
3. **`AR_FORCE_MODE` / `AR_BLE_NOFILTER`** env escape hatches exist for the
   field-debug cases (pin a UI mode; disable the discovery filter).
