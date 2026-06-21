# ar-network-spec

The canonical specification set for the A7Z AR HMD device network — **WiFi and
BLE** — and the protocols every device on it speaks. One folder, everything.

> 中文综合报告(整体方案 + 实现状态):[`中文报告.md`](中文报告.md)
>
> 🛠 **给负责 RK3588 的同学**:自包含的蓝牙发送规范(广播/GATT + 帧格式 + VLP-16 生产 + 验收),不用翻别的文档 → [`rk3588-radar-ble-spec.md`](rk3588-radar-ble-spec.md)

## Read in this order

| Doc | What it covers |
|-----|----------------|
| [`中文报告.md`](中文报告.md) | 中文综述:整体网络架构、协议、模式仲裁、健壮性、硬件实测、实现状态与后续工作。 |
| [`00-network-architecture.md`](00-network-architecture.md) | **Start here (EN).** The whole network: device inventory, the WiFi + BLE planes, identity/addressing registry, end-to-end data flows, constraints. |
| [`10-ble-connection-scheme.md`](10-ble-connection-scheme.md) | How the A7Z holds many BLE links at once (scan-once → connect-N → subscribe-N), the input/mode/data plane split, crowded-RF robustness, and the leaving/returning-home mode state machine (§9). |
| [`20-ble-helmet-protocol.md`](20-ble-helmet-protocol.md) | Helmet (`200helmet`) telemetry GATT — HR/speed/GPS/heading/radar/nav, line protocol, cadences, test fixture. |
| [`21-ble-glove-protocol.md`](21-ble-glove-protocol.md) | Control glove (`glove_L`/`glove_R`) — 5 bend + IMU, 28-byte framed input frame (SOF/LEN/CRC8/EOF), gestures, haptic back-channel, calibration. |
| [`22-glove-fcm360w-implementation.md`](22-glove-fcm360w-implementation.md) | **手套实现规范（FCM360W 主控）**：传感器采集（ADS1115×4 + 板载 ADC×1 + MPU6050）、CLI 固件 BLE GATT Server 传输路径（UART 桥）、与 §21 的偏差清单、`ar-ble-hub` 配合改动。 |
| [`23-ble-radar-protocol.md`](23-ble-radar-protocol.md) | **BLE transport for the omni radar** — `ar_radar` peripheral (RK3588), GATT Notify carrying the §40 bearing frame; A7Z central relays to ar-hud. Both sides + format. |
| [`23-ble-radar-protocol.中文.md`](23-ble-radar-protocol.中文.md) | 上文中文版:雷达 BLE GATT 协议(外设 `ar_radar` ↔ A7Z 中央),两边规范 + 具体格式。 |
| [`30-wifi-gateway-api.md`](30-wifi-gateway-api.md) | Smart-home gateway HTTP/WS API (the WiFi data plane) — `/api/ar/snapshot`, `/api/ar/ws`, `/api/ar/control`, token auth, schema. |
| [`40-radar-threat-frame.md`](40-radar-threat-frame.md) | Bearing-model radar threat frame (sensor → A7Z) feeding the omni threat ring; gateway computes nearest-per-bearing from the VLP-16 cloud and unicasts to the A7Z over WiFi. |
| [`40-radar-threat-frame.中文.md`](40-radar-threat-frame.中文.md) | 上文中文版:雷达威胁帧 + **RK3588 发送端连接/数据规范**(§7)。 |

## Quick reference

- **Devices**: A7Z (BLE central + display, `192.168.3.203`) · qsm368 gateway (`192.168.3.199:8765`, BLE `qsm368_home`) · helmet (`200helmet`) · gloves (`glove_L`/`glove_R`, future).
- **Plane rule**: BLE = discovery + telemetry + input; WiFi = home data. The gateway's BLE is a membership beacon only.
- **Membership UUID** (every device advertises it; seeds the A7Z discovery filter): `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000`.
- **Mode**: helmet present → Bike; else home WiFi SSID (`AR_HOME_SSID`) → Home; with hysteresis. See `10-…` §9.

## Implementations

- `ar-ble-hub/` — A7Z sole BLE-central hub (discovery+filter, glove→uinput, helmet telemetry, mode arbiter).
- `ar-hud-slint/` — bike UI (`ble.rs`, `ble_multi.rs`, `gateway_client.rs`).
- `smart_home_slint_a7z/` — home UI (WiFi client).
- `smart-home-backend/` — gateway FastAPI + BLE membership beacon.
