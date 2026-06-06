# ar-network-spec

The canonical specification set for the A7Z AR HMD device network — **WiFi and
BLE** — and the protocols every device on it speaks. One folder, everything.

## Read in this order

| Doc | What it covers |
|-----|----------------|
| [`00-network-architecture.md`](00-network-architecture.md) | **Start here.** The whole network: device inventory, the WiFi + BLE planes, identity/addressing registry, end-to-end data flows, constraints. |
| [`10-ble-connection-scheme.md`](10-ble-connection-scheme.md) | How the A7Z holds many BLE links at once (scan-once → connect-N → subscribe-N), the input/mode/data plane split, crowded-RF robustness, and the leaving/returning-home mode state machine (§9). |
| [`20-ble-helmet-protocol.md`](20-ble-helmet-protocol.md) | Helmet (`200helmet`) telemetry GATT — HR/speed/GPS/heading/radar/nav, line protocol, cadences, test fixture. |
| [`21-ble-glove-protocol.md`](21-ble-glove-protocol.md) | Control glove (`glove_L`/`glove_R`) — 5 bend + IMU, 28-byte framed input frame (SOF/LEN/CRC8/EOF), gestures, haptic back-channel, calibration. |
| [`30-wifi-gateway-api.md`](30-wifi-gateway-api.md) | Smart-home gateway HTTP/WS API (the WiFi data plane) — `/api/ar/snapshot`, `/api/ar/ws`, `/api/ar/control`, token auth, schema. |

## Quick reference

- **Devices**: A7Z (BLE central + display, `192.168.3.203`) · qsm368 gateway (`192.168.3.200:8765`, BLE `qsm368_home`) · helmet (`200helmet`) · gloves (`glove_L`/`glove_R`, future).
- **Plane rule**: BLE = discovery + telemetry + input; WiFi = home data. The gateway's BLE is a membership beacon only.
- **Membership UUID** (every device advertises it; seeds the A7Z discovery filter): `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000`.
- **Mode**: helmet present → Bike; else home WiFi SSID (`AR_HOME_SSID`) → Home; with hysteresis. See `10-…` §9.

## Implementations

- `ar-ble-hub/` — A7Z sole BLE-central hub (discovery+filter, glove→uinput, helmet telemetry, mode arbiter).
- `ar-hud-slint/` — bike UI (`ble.rs`, `ble_multi.rs`, `gateway_client.rs`).
- `smart_home_slint_a7z/` — home UI (WiFi client).
- `smart-home-backend/` — gateway FastAPI + BLE membership beacon.
