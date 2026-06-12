# AR HMD BLE Multi-Device Connection Scheme v2

**Board**: Radxa A7Z (Cubie A7Z), sole BLE central.
**Status**: design — supersedes the mode-exclusive single-source model in `a7z_ar/docs/CHANGELOG-2026-05-31.md` Phase C.
**Validated hardware**: A7Z USB BT = **AICSemi AIC8800D80, BT 5.4**. On-device HCI probe (`AR_linux_a7z/tools/bt_capacity_probe.py`) reports **14 LE ACL buffers + 14-slot LE white list**, dual-role, concurrent scan+connect states → provisioned for **~14 simultaneous LE links**. Our worst case here is 3 (1 helmet + 2 gloves), with headroom to spare.

---

## 0. TL;DR（中文)

- **一个进程独占 hci0**(`ar-ble-hub`),所有 BLE 连接都由它扇出——不再有"谁用谁独占、用完让出"的适配器接力。
- 三类平面解耦:
  - **输入平面(常驻)**:两只手套 `glove_L`/`glove_R`,**两种 UI 模式下都连着**,事件经 uinput 注入,UI 当普通输入设备消费(UI 不写任何 BLE 代码)。
  - **模式仲裁**:看到 `200helmet` → 骑行 UI;否则看到 `qsm368_home` → 家居 UI。
  - **数据平面**:家居数据走 WiFi(HTTP/WS),不占蓝牙连接。
- 连接模型从"反复主动重扫"改为 **scan-once → connect-N → subscribe-N**,掉线靠 disconnect 事件补连(维持多连接时做主动扫描会抢射频时隙)。
- 顺带修两处历史遗留的旧名常量(见 §7)。

---

## 1. Why v2 (what was wrong with v1)

The Phase C design (`ar-mode-switcher`) is **single-source, mode-exclusive**:

- It starts **either** `ar-hud.service` **or** `smart-home.service` (`Conflicts=`), never both.
- The adapter is passed like a baton: the scanner drops its discovery stream before starting a service (`scanner.rs:73`); `wifi_provision.rs` does a one-shot scan then **exits its thread to release the adapter** for `ble.rs`.
- Monitoring re-runs an active `discover_devices` scan every 3 s.

That model cannot host a **persistent input layer**: gloves must stay connected across mode switches and feed **whichever** UI is up. And "hold N connections while actively re-scanning every 3 s" fights the radio. v2 fixes both.

---

## 2. Device registry

| Device | GAP name | BLE role | Plane | Service UUID | Data |
|--------|----------|----------|-------|--------------|------|
| Helmet | `200helmet` | peripheral | mode (bike) + telemetry | `4fafc201-…-c331914b` | HR/speed/GPS/radar (Notify) — see `200helmet-bluetooth-protocol.md` |
| Glove L | `glove_L` | peripheral | **input (persistent)** | `5c8e7a00-…-3b3a0001` | 5 bend + IMU + gesture (Notify) + haptic (Write) — see `glove-bluetooth-protocol.md` |
| Glove R | `glove_R` | peripheral | **input (persistent)** | `5c8e7a00-…-3b3a0001` | as above |
| Gateway | `qsm368_home` | peripheral (beacon) | mode (home) | — | **BLE = liveness only; data over WiFi** |

The gloves are **mode-independent**: connected in both bike and home UI. The helmet's *presence* selects the mode **and** its connection feeds the bike UI. The gateway's BLE advert is only a discovery/heartbeat signal — its real data plane is `http://192.168.3.200:8765` over WiFi.

---

## 3. Topology

```
                 ┌──────────────────────── Radxa A7Z ────────────────────────┐
                 │                                                            │
                 │   ar-ble-hub  ── SOLE OWNER of hci0 (AIC8800D80) ──────┐   │
                 │     • scan-once, then hold connections                 │   │
                 │     • per-device reconnect on disconnect               │   │
                 │                                                        │   │
                 │   ┌───────────── input plane (persistent) ──────────┐  │   │
                 │   │  conn glove_L ─┐                                 │  │   │
                 │   │  conn glove_R ─┴─► fuse ─► /dev/uinput (HID) ────┼──┼─► active UI
                 │   │                    + haptic write-back           │  │   │  (mouse/keys/
                 │   └──────────────────────────────────────────────────┘  │   │   gestures)
                 │                                                        │   │
                 │   ┌───────────── mode arbitration ──────────────────┐  │   │
                 │   │  helmet present? ─► systemctl start ar-hud      │  │   │
                 │   │  else gateway present? ─► start smart-home      │  │   │
                 │   └──────────────────────────────────────────────────┘  │   │
                 │                                                        │   │
                 │   ┌───────────── telemetry forward (bike only) ─────┐  │   │
                 │   │  conn 200helmet ─► unix socket ─► ar-hud         │  │   │
                 │   └──────────────────────────────────────────────────┘  │   │
                 └────────────────────────────────────────────────────────┴───┘
                         ▲ BLE              ▲ BLE              ▲ BLE         ↕ WiFi
                      glove_L            glove_R            200helmet    qsm368 backend
                                                                        (HTTP/WS data)
```

**One process touches the radio.** UIs never open a `bluer` session; they get input via uinput and (for bike mode) telemetry via a local socket. This is what removes the v1 adapter contention entirely.

---

## 4. Connection lifecycle (state machine v2)

```
BOOT
  └─► one discovery pass (single discover_devices, ~6 s), collect all GAP names + addrs
        │
        ├─ connect every glove_L / glove_R seen          → input plane (keep forever)
        ├─ note helmet / gateway presence                → drives MODE
        └─ stop active scanning   ◄── do NOT keep scanning while connections are held

MODE SELECT  (helmet wins ties, biking priority — unchanged rule)
  helmet present → start ar-hud.service,   connect 200helmet, forward telemetry
  else gateway   → start smart-home.service (data via WiFi)
  neither        → idle UI, low-duty periodic re-scan allowed (no connections to protect yet)

STEADY STATE
  • gloves stream → uinput (both modes)
  • on any peripheral DISCONNECT event → targeted reconnect of just that device
    (brief scan windowed to that address; does not tear down other links)
  • mode re-evaluated only on helmet/gateway connect/disconnect edges — not on a timer

SHUTDOWN (SIGTERM)
  • disconnect all peripherals, stop whichever UI service was started, exit 0
```

Key change vs v1: **loss is detected by the disconnect event, not by periodic active re-scanning.** Re-scan is allowed only in the "neither present, no connections held" idle state, where it costs nothing.

---

## 5. Process layout

| Process | Owns | Responsibility |
|---------|------|----------------|
| **`ar-ble-hub`** (new; evolves `ar-mode-switcher`) | **hci0** (exclusive) | all BLE conns; glove fusion → uinput; helmet telemetry → socket; mode arbitration via `systemctl` |
| `ar-hud.service` | DP-1 display | bike UI; reads helmet telemetry from `ar-ble-hub` socket; consumes uinput |
| `smart-home.service` | DP-1 display | home UI; WiFi data; consumes uinput |
| (gateway side, on qsm368) | its own hci0 | advertises `qsm368_home`; unchanged |

`ar-hud` and `smart-home` stay **mutually exclusive for the display** (`Conflicts=`), but the **input plane is shared** because it lives in `ar-ble-hub`, not in either UI.

### Glove → uinput mapping (suggested default)
- IMU quaternion → relative pointer (yaw/pitch delta → cursor X/Y), per-hand.
- `PINCH` gesture → left click (+ haptic confirm); `GRAB`/`RELEASE` → drag.
- `bend[index]` analog → scroll; `FIST` → back; `POINT` → hover.
- Both UIs already hint "注视-捏合" — pinch becomes the literal click, no UI rewrite needed beyond accepting standard input events.

---

## 6. Capacity & radio budget

Measured ceiling ≈ **14 links**; we use **3** (helmet + 2 gloves). Bandwidth is a non-issue (helmet < 25 kbps, 2 gloves ≈ 2.4 kB/s). The real constraint is the connection-event schedule:

| Device | Conn interval | Why |
|--------|---------------|-----|
| `glove_L` / `glove_R` | 15–30 ms | control latency (input feel) |
| `200helmet` | 30–60 ms | telemetry cadence (5 Hz status) |

Three connections at these intervals fit comfortably in the AIC8800D80's scheduler with 14 ACL buffers. If you later add HR strap, radar, a ring, etc., you can grow to ~6–8 links before revisiting the interval mix; stay well under 14.

**Rule:** do not run active discovery while these connections are held — scan only in the idle/reconnect-a-specific-address windows.

---

## 7. Migration from v1 (concrete deltas)

1. **`ar-mode-switcher` → `ar-ble-hub`**: keep the `decide()`/`switcher.rs` mode logic; add the persistent multi-connect layer and uinput output; replace the "scan every 3 s" monitor with disconnect-driven reconnect.
2. **Multi-source subscribe**: generalize `ar-hud-slint/src/ble.rs::pump_data` from one `Characteristic` to `Vec<(DeviceId, Characteristic)>`, merging all notify streams via `select!`/per-device task → one `mpsc`. (Pattern already validated as feasible against the 14-link controller.)
3. **Fix stale name constants** (latent bugs from Phase C rename):
   - `ar-hud-slint/src/ble.rs:31` `DEVICE_NAME = "XR_HUD_ESP32"` → accept **both** `"200helmet"` and `"XR_HUD_ESP32"` (back-compat).
   - `ar-hud-slint/src/wifi_provision.rs:27` `GATEWAY_NAME = "ARHUD-GW"` → `"qsm368_home"`.
4. **Helmet telemetry transport**: in the hub-owns-radio model, `ar-hud` stops opening its own adapter and instead reads telemetry from `ar-ble-hub` over a unix socket. (Interim option below if that refactor is too big now.)
5. **Glove firmware + UUIDs**: per `21-ble-glove-protocol.md`.

### Interim (lighter) option
If forwarding helmet telemetry over a socket is too much for a first cut: since only one UI runs at a time, let the **active UI own hci0** and do multi-source itself (helmet + 2 gloves), and **reconnect the gloves on every mode switch**. Simpler, but gloves drop for ~1–2 s on each switch and BLE code is duplicated in both UIs. Acceptable as a stepping stone; `ar-ble-hub` (hub-owns-radio) is the target.

---

## 8. Crowded-RF robustness — fixed identity + filtered discovery + framed payloads

Every device has a fixed, known identity, so the hub never discovers blind:

1. **Membership service UUID.** Every device in this network — helmet, both
   gloves, gateway — advertises a common marker UUID
   `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000`. The hub applies a BlueZ discovery
   filter (`set_discovery_filter`, transport=LE) seeded with
   `{membership, helmet-svc, glove-svc}`, so a bench full of foreign BLE gear
   (mice, speakers, monitors…) is dropped **at the controller** and never
   reaches the scan loop. `AR_BLE_NOFILTER=1` disables the filter for debug.

2. **Identity registry.** `registry.rs` (hub) / `SOURCES` (ble_multi) is the
   single source of truth: one GAP name → one role, a distinct service UUID per
   device class, and a hand bit for L/R. The hub keys on name at discovery,
   then on address for fast in-session reconnect. Names carry no MAC suffix and
   MAC may churn across resets, so the **name** is the role anchor.

3. **Self-validating frames.** Connectable sources frame their payloads so a
   misrouted characteristic, a coalesced/truncated notification, or a firmware
   byte-order bug is dropped — never mutates UI state:
   - **glove**: `SOF | LEN | payload | CRC8 | EOF` (21-ble-glove-protocol.md §3.0),
   - **helmet**: `\n`-delimited lines + optional `*HH` XOR checksum (20-ble-helmet-protocol.md §2.2.5).

   GATT already link-CRCs and ACKs each PDU, so this is belt-and-suspenders
   against *software* faults and mixed-fleet test confusion — not on-air
   corruption of a delivered notification.

This is what keeps a multi-device test session ("everything powered on at
once") from cross-talking: foreign devices are filtered out at discovery, our
devices are uniquely named, and every frame proves it's ours before it counts.

## 9. Mode-transition scenarios (leaving / returning home)

Naive presence-switching ("see helmet → bike, see gateway → home") thrashes in
the door/driveway transition zone, mis-detects (the gateway's BLE beacon is too
weak to see — known limitation), and blanks the screen when both signals drop
mid-ride. The arbiter (`ar-ble-hub/src/mode.rs`) fixes this with two reliable
signals + hysteresis:

- **Home** = associated to the **fixed home WiFi SSID** (`AR_HOME_SSID`, via
  `home.rs`) — *not* the weak gateway BLE beacon. Leverages that all network
  SSIDs are fixed/known.
- **Bike** = the helmet is **present** (connected by the hub). Donning the
  helmet is the "leaving" trigger; helmet wins over home.

**Rules**

| Rule | Timer |
|------|-------|
| Helmet present → Bike (fast-in) | applied on the connect event, ≤ tick |
| Helmet lost → keep Bike | `HELMET_LOST_GRACE = 15 s` (absorbs RF flicker / brief removal) |
| Home SSID associated → Home (only if helmet gone) | `HOME_CONFIRM = 10 s` (no drive-by flips) |
| Neither signal | **hold last mode** — never blank mid-ride |
| Glove `Victory` gesture | sticky manual override, cleared on any helmet edge; `MANUAL_COOLDOWN = 2 s` |

**出家门 (home → bike)**

| t | action | signals | mode |
|---|--------|---------|------|
| t0 | at home | home✓ helmet✗ | Home |
| t1 | don helmet | helmet starts advertising → hub connects | — |
| t2 | — | home✓ + helmet✓ | **→ Bike** (helmet wins, immediate, doesn't wait for WiFi to drop) |
| t3 | ride off | helmet✓ home✗ | Bike (stable) |

**回家 (bike → home)**

| t | action | signals | mode |
|---|--------|---------|------|
| t0 | riding | helmet✓ home✗ | Bike |
| t1 | near home | helmet✓ home✓ | Bike (helmet still wins) |
| t2 | park, helmet on | helmet✓ home✓ | Bike |
| t3 | remove helmet | helmet✗ + home✓ | grace 15 s **→ Home** |

**Edge cases handled**

- *Helmet charging at home* (advertising while you sit at home) → would show Bike;
  flip it with the glove override gesture (the chosen manual fallback). A
  future motion-gate (require helmet `SPD>0`) could automate this.
- *Helmet battery dies mid-ride away from home* → neither signal → **hold Bike**
  (no blank).
- *Riding past your own house* → home WiFi may blip; helmet present keeps Bike.
- *RF flicker at the door* → 15 s grace + 10 s confirm prevent thrash.

## 10. Open questions

- [ ] uinput vs a custom unix-socket input protocol for glove events? uinput = zero UI changes (standard HID); custom socket = richer gesture semantics. Default: uinput.
- [ ] Does `smart-home` mode also want helmet telemetry (e.g. show HR while at home)? If yes, hub forwards to both UIs.
- [ ] Keep the helmet-side gateway "quick view" panel (Phase A) or retire it now that gloves give universal input? (Open item carried from the changelog.)
- [ ] Name `ar-ble-hub` vs keep `ar-mode-switcher`? The role grew beyond "switcher".
