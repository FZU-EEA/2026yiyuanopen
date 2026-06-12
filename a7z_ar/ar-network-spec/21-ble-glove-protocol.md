# Control Glove BLE Protocol Specification (`glove_L` / `glove_R`)

**Audience**: Embedded engineer building the new control-glove firmware (ESP32-S3 or equivalent).
**Consumer**: AR HMD on Radxa A7Z — a single BLE central (`ar-ble-hub`) that connects to **both** gloves at once. See `10-ble-connection-scheme.md` for how the gloves fit into the wider connection scheme.
**Status**: v1 (greenfield — the gloves do **not** yet exist in the repo; the old `a7z_ar/esp_gloves/` tree is unrelated legacy and is **not** the reference).
**Implementation**: the chosen glove MCU is the **Quectel FCM360W** — see [`22-glove-fcm360w-implementation.md`](22-glove-fcm360w-implementation.md) for the sensor-acquisition + CLI-BLE transport implementation and its deviations from this spec (fixed 16-bit UUIDs, no membership UUID in ADV, hex-ASCII payload wrapper, raw-IMU always on).

---

## 0. TL;DR（中文)

- 左右两只手套各是**独立 BLE 外设(GATT server)**,GAP 名精确为 `glove_L` / `glove_R`。
- A7Z 作为**中央**同时连两只,订阅 Notify。无需配对(Just Works)。
- 每只手套硬件:**5 个弯曲传感器(对应五指)+ 1 个 IMU**,用于控制。
- **主回报帧 = 24 字节负载 + 4 字节信封(`SOF/LEN/CRC8/EOF`)= 28 字节,小端,50 Hz**;CRC + 包头包尾让混测时外来/截断/损坏帧被**拒收**而非误解析。
- 每台设备广播**网络成员 service UUID**,A7Z 用它做 discovery filter,在一屋子 BLE 设备里只认本网络的设备。
- 另有 **1 Hz 状态帧**(电量/健康)和一条 **A7Z→手套的写特征**(震动反馈 + 校准/调参命令)。
- 离散手势(握拳/捏合/指向…)在手套端算好,作为一个字节随帧上报;`PINCH` 即现有"注视-捏合"交互的物理替代。

If you have a working sensor read loop already, the entire BLE delta is: advertise `glove_L`/`glove_R`, register the GATT below, and push the 24-byte frame in §3 at 50 Hz.

---

## 1. BLE link layer

| Item | Value |
|------|-------|
| GAP advertised name | `glove_L` (left) / `glove_R` (right) — exact, case-sensitive, no MAC suffix |
| Advertised service UUIDs | ADV/scan-rsp **must include** the membership UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` and the glove service `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001` so the A7Z discovery filter surfaces the glove in a crowded room (§12) |
| Connectable | yes, ADV_IND (LE undirected) |
| Advertising interval | 50–100 ms while unpaired; may relax to 200–500 ms once connected |
| Pairing | **None / Just Works**. Bonding optional, not required by the consumer. |
| TX power | ≥ 0 dBm (gloves are on the rider's hands, ~1 m to the A7Z BT) |
| Roles | **Peripheral only** |
| Connection interval (after connect) | **15–30 ms preferred** — control input is latency-sensitive (tighter than the 30–60 ms helmet) |
| Slave latency | 0 |
| Supervision timeout | 2–4 s |
| PHY | 1M mandatory; 2M preferred if both sides support it |

The hand identity is carried **both** in the GAP name (`glove_L`/`glove_R`) **and** in a header bit (§3) so the central can never mix up streams even if names are cached oddly.

---

## 2. GATT structure

### 2.1 Service & characteristics

Project-local 128-bit UUIDs (not SIG-assigned — this is a private device):

| Role | UUID | Properties |
|------|------|------------|
| Primary service | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001` | — |
| **Input frame** (telemetry) | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002` | **Notify** + Read |
| **Status** (battery/health) | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0003` | **Notify** + Read |
| **Control** (haptic / calib / config) | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0004` | **Write Without Response** + Write |

The central subscribes to Notify on **Input** and **Status** right after connect. The **Control** characteristic is a back-channel (central → glove) for haptics and calibration; unlike the helmet, the glove link is bidirectional.

Request **ATT_MTU ≥ 64** so the 24-byte frame (or the 36-byte raw-IMU variant) fits in one notification.

### 2.2 Endianness & units

All multi-byte fields are **little-endian** (native on both ESP32 and the A7Z's aarch64). Signed fields are two's-complement. Angles/quaternions defined in §5.

---

## 3. Input frame — the reporting (回报) spec

Each notification carries one **framed** binary frame. The envelope makes every
frame self-validating, so a foreign / coalesced / truncated / byte-swapped
notification is **rejected**, not silently parsed — and the parser has a resync
anchor. See §12 for why this matters on a crowded bench.

### 3.0 Transport envelope

```
SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)
```

| Field | Size | Value |
|-------|------|-------|
| `SOF` | 1 | `0xAB` start-of-frame magic (resync anchor) |
| `LEN` | 1 | payload length: `24` (base) or `36` (raw-IMU variant, §3.3) |
| `payload` | LEN | the §3.1 field table |
| `CRC8` | 1 | CRC-8/SMBUS (poly `0x07`, init `0x00`, MSB-first) over `LEN ‖ payload` |
| `EOF` | 1 | `0x5A` end-of-frame |

Base frame on the wire = **28 bytes** (24 payload + 4 envelope); raw-IMU = 40.
Reference CRC for the firmware:

```c
uint8_t crc8(const uint8_t *d, size_t n){      // CRC-8/SMBUS
    uint8_t c = 0;
    for (size_t i = 0; i < n; i++){
        c ^= d[i];
        for (int b = 0; b < 8; b++)
            c = (c & 0x80) ? (uint8_t)((c << 1) ^ 0x07) : (uint8_t)(c << 1);
    }
    return c;                                   // call as crc8(&buf[1], 1 + LEN)
}
```

The consumer drops any notification failing SOF / LEN / CRC / EOF. **At the GATT
layer every PDU is already link-CRC'd and ACK'd**, so this envelope is
belt-and-suspenders — it catches firmware bugs, MTU/reassembly slips, and a
foreign device's frame misrouted onto this characteristic; it does not fix
on-air corruption of an already-delivered notification.

### 3.1 Payload fields (offsets relative to `payload[0]`)

| Off | Size | Field | Type | Encoding / range |
|----:|-----:|-------|------|------------------|
| 0 | 1 | `hdr` | u8 | bits 7–4 = proto version (`0x1`); bit 0 = hand (0=L, 1=R); bits 3–1 reserved 0 |
| 1 | 1 | `seq` | u8 | per-frame counter, wraps 255→0 — consumer detects loss by gaps |
| 2 | 1 | `gesture` | u8 | discrete on-glove gesture, enum §3.1 |
| 3 | 1 | `flags` | u8 | status bits §3.2 |
| 4 | 2 | `bend[0]` thumb | u16 | calibrated flex `0..1000` (0 = fully extended/straight, 1000 = fully flexed) |
| 6 | 2 | `bend[1]` index | u16 | as above |
| 8 | 2 | `bend[2]` middle | u16 | as above |
| 10 | 2 | `bend[3]` ring | u16 | as above |
| 12 | 2 | `bend[4]` pinky | u16 | as above |
| 14 | 2 | `quat_w` | i16 | unit quaternion, q15 (`value / 32767` → −1.0..+1.0) |
| 16 | 2 | `quat_x` | i16 | q15 |
| 18 | 2 | `quat_y` | i16 | q15 |
| 20 | 2 | `quat_z` | i16 | q15 |
| 22 | 2 | `aux` | i16 | see note — default: peak linear-accel magnitude in mg since last frame (tap/impact detect); 0 if unused |

**Payload total: 24 bytes** (28 on the wire with the §3.0 envelope). At 50 Hz that is ~1.4 kB/s per glove, ~2.8 kB/s for the pair — negligible.

#### 3.1 `gesture` enum (computed on-glove, debounced)

| Val | Name | Definition (typical) |
|----:|------|----------------------|
| 0 | `NONE` | hand relaxed / indeterminate |
| 1 | `OPEN` | all five extended |
| 2 | `FIST` | all five flexed |
| 3 | `POINT` | index extended, others flexed |
| 4 | `PINCH` | thumb + index tips together (primary "select/click" — replaces 注视-捏合) |
| 5 | `VICTORY` | index + middle extended |
| 6 | `THUMBS_UP` | thumb extended, others flexed |
| 7 | `OK` | thumb + index ring formed |
| 8 | `GRAB` | open→fist transition edge (momentary) |
| 9 | `RELEASE` | fist→open transition edge (momentary) |
| 10 | `TAP` | sharp accel spike (from `aux`) — momentary "air click" |
| 11–254 | reserved | — |
| 255 | `UNKNOWN` | sensor fault / uncalibrated |

Send the **steady-state** gesture every frame; momentary edges (`GRAB`/`RELEASE`/`TAP`) appear for ≥1 frame on the event and may also set a `flags` bit. Raw `bend[]` is always sent so the consumer can implement its own gestures too.

#### 3.2 `flags` bitfield

| Bit | Name | Meaning |
|----:|------|---------|
| 0 | `IMU_OK` | IMU producing valid fused orientation |
| 1 | `CALIBRATED` | per-finger bend min/max calibration is valid; if 0, `bend[]` is best-effort raw-normalized |
| 2 | `CHARGING` | on charger |
| 3 | `LOW_BATT` | battery < 15 % |
| 4 | `GESTURE_STABLE` | gesture held past the debounce window (vs in transition) |
| 5 | `BUTTON` | optional physical button pressed (if fitted) |
| 6–7 | reserved | 0 |

### 3.3 Optional raw-IMU variant (36 bytes)

When the central enables raw IMU (Control cmd `0x07`), the payload grows to 36 bytes (`LEN=36`, 40 on the wire); the consumer detects the variant from `LEN`. Appended after `aux`:

| Off | Size | Field | Encoding |
|----:|-----:|-------|----------|
| 24 | 2 | `acc_x` | i16, mg (milli-g) |
| 26 | 2 | `acc_y` | i16, mg |
| 28 | 2 | `acc_z` | i16, mg |
| 30 | 2 | `gyr_x` | i16, 0.01 °/s units |
| 32 | 2 | `gyr_y` | i16, 0.01 °/s units |
| 34 | 2 | `gyr_z` | i16, 0.01 °/s units |

Use this only for on-host gesture ML / debugging; the fused quaternion + gesture byte cover normal control.

---

## 4. Status frame (Status characteristic, Notify + Read, 1 Hz)

Small fixed frame, also readable on demand:

| Off | Size | Field | Encoding |
|----:|-----:|-------|----------|
| 0 | 1 | `battery_pct` | u8, 0..100 |
| 1 | 1 | `flags` | u8, mirror of §3.2 |
| 2 | 1 | `temp_c` | i8, °C (board temp; 0x80 = n/a) |
| 3 | 1 | `fw_ver` | u8, firmware build |
| 4 | 2 | `uptime_s` | u16, seconds since boot (wraps) |
| 6 | 1 | `rate_hz` | u8, actual Input-frame rate the glove is achieving |
| 7 | 1 | `hand` | u8, 0=L 1=R (redundant, eases logging) |

---

## 5. Coordinate & fusion conventions

- **IMU frame**: right-handed, fixed to the back of the hand. +X = toward fingertips, +Y = toward thumb side (for the right hand; mirrored for left so both gloves share a consistent palm-relative frame), +Z = out of the back of the hand. State the actual mounting in firmware comments.
- **Quaternion**: Hamilton convention, **w-first** in the wire layout (w,x,y,z), unit-normalized, rotates hand-frame → reference-frame.
- **Reference / zeroing**: with a 6-axis IMU (accel+gyro, no magnetometer — like the legacy MPU6050) **yaw is relative and will drift**. The central periodically issues `ZERO_IMU` (Control cmd `0x05`) to set "current orientation = identity"; firmware should also auto-zero after N seconds of stillness. If a 9-axis IMU (with magnetometer) is used, yaw is absolute and `ZERO_IMU` only re-bases the user's neutral.
- Run a Madgwick/Mahony filter at ≥ the notify rate; do **not** ship raw integrated yaw as the quaternion.

---

## 6. Calibration

**Bend sensors are per-glove and per-user** — raw ADC spans differ. Until calibrated, set `flags.CALIBRATED=0`.

Sequence (driven by the central over the Control characteristic, §7):
1. `0x02 CALIBRATE_BEND_START`
2. user holds hand **flat/open** → central sends `0x03 CAPTURE_OPEN` (glove records per-finger "extended" ADC)
3. user makes a **fist** → central sends `0x04 CAPTURE_FIST` (records "flexed" ADC)
4. glove persists min/max to NVS, sets `CALIBRATED=1`, and thereafter maps each finger to `0..1000`.

**Gyro bias** is calibrated automatically on boot while still (mirror the legacy `calibrate_gyro()` ~200 samples). Report `IMU_OK=0` until done.

---

## 7. Control / haptic characteristic (central → glove)

Write Without Response. Byte 0 = command; remaining bytes are command-specific (little-endian).

| Cmd | Name | Payload | Action |
|----:|------|---------|--------|
| `0x01` | `HAPTIC` | `intensity:u8`, `dur_ms:u16`, `pattern:u8` | buzz the motor; pattern 0=solid 1=pulse 2=double 3=ramp |
| `0x02` | `CALIB_BEND_START` | — | begin bend calibration |
| `0x03` | `CALIB_CAPTURE_OPEN` | — | record extended pose |
| `0x04` | `CALIB_CAPTURE_FIST` | — | record flexed pose |
| `0x05` | `ZERO_IMU` | — | set current orientation as reference |
| `0x06` | `SET_RATE` | `hz:u8` | change Input rate (20..100) |
| `0x07` | `SET_RAW_IMU` | `on:u8` | 1 → 36-byte frames, 0 → 24-byte |
| `0x08` | `SLEEP` | — | drop to low-power advertising |
| `0x09` | `WAKE` | — | resume full-rate streaming |

Haptic gives the rider tactile confirmation of a `PINCH`/select without looking — pair every UI "click" with a short `HAPTIC(180, 40, 0)`.

---

## 8. Cadence

| Stream | Rate |
|--------|------|
| Input frame (24 B) | **50 Hz default** (20 ms); central may set 20–100 Hz via `SET_RATE` |
| Status frame | **1 Hz** |
| Momentary gestures (`GRAB`/`RELEASE`/`TAP`) | emitted on the frame they occur (no separate channel) |

Two gloves @ 50 Hz × 24 B ≈ 2.4 kB/s aggregate — trivial even alongside the helmet. The real budget is **radio slots**, not bandwidth: see the connection-interval math in `10-ble-connection-scheme.md` §6.

---

## 9. Error / disconnect semantics

- On link drop, resume advertising within **1 s** so `ar-ble-hub` re-discovers and reconnects.
- The consumer tolerates `seq` gaps (holds last value / interpolates orientation); a gap is not an error.
- If the IMU faults, keep streaming bend data with `IMU_OK=0` and `gesture` still valid from bend alone.
- A glove may emit a free-form `0xFE`-prefixed debug blob on the Status characteristic; the consumer ignores unknown leading bytes.

---

## 10. Two-glove handling (consumer contract)

- Both gloves run **identical** firmware/GATT; only the GAP name and the `hdr` hand bit differ.
- `ar-ble-hub` connects both concurrently and tags each stream by hand. Either glove may be absent — the hub connects whichever advertise and surfaces per-hand presence.
- A single glove is a valid degraded mode (e.g. right-hand pointer only).

---

## 11. Test fixture (for the glove engineer, no A7Z needed)

A Linux laptop with BlueZ ≥ 5.50 + `bluez-peripheral` (PyPI) can stand in for one glove:

```python
# pip install bluez-peripheral
import asyncio, struct, math
from bluez_peripheral.gatt.service import Service
from bluez_peripheral.gatt.characteristic import characteristic, CharacteristicFlags as Cf
from bluez_peripheral.advert import Advertisement
from bluez_peripheral.util import Adapter, get_message_bus

SVC = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001"
IN  = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002"
HAND = 0  # 0=L,1=R  → advertise glove_L

class Glove(Service):
    def __init__(self): super().__init__(SVC, True)
    @characteristic(IN, Cf.NOTIFY | Cf.READ)
    def inp(self, opts): return b""

def crc8(data):                                 # CRC-8/SMBUS
    c = 0
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c

def frame(seq, bend, quat, gesture=4, flags=0b0011):
    hdr = (0x1 << 4) | HAND
    payload = struct.pack("<BBBB5h4hh", hdr, seq & 0xFF, gesture, flags,
                          *bend, *quat, 0)
    body = bytes([len(payload)]) + payload      # LEN ‖ payload
    return bytes([0xAB]) + body + bytes([crc8(body), 0x5A])  # SOF .. CRC EOF

async def main():
    bus = await get_message_bus()
    g = Glove(); await g.register(bus)
    adv = Advertisement("glove_L", [SVC], 0, 60)
    await adv.register(bus, Adapter("hci0"))
    seq = 0; t = 0.0
    while True:
        # fingers curl in a wave; identity-ish quaternion
        bend = [int(500 + 500*math.sin(t + i)) for i in range(5)]
        quat = [32767, 0, 0, 0]
        g.inp.changed(frame(seq, bend, quat))
        seq += 1; t += 0.1
        await asyncio.sleep(0.02)   # 50 Hz

asyncio.run(main())
```

Advertise the second instance as `glove_R` with `HAND=1` on a second adapter (or a second laptop) to exercise the two-glove path.

---

## 12. Crowded RF / mixed-fleet testing

When many BLE devices are powered up together (the test bench), two failure
modes appear; the protocol defends against both.

**Discovery noise.** The A7Z sets a BlueZ discovery filter to the network's
service UUIDs, so foreign advertisers never reach its scan loop. For that to
work each glove MUST advertise, in its ADV or scan response, **both**:
- the network-membership UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000`, and
- the glove service UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001`.

A glove advertising neither is invisible under the filter. (The central can be
forced to scan-all with `AR_BLE_NOFILTER=1`, but don't rely on it.)

**Frame confusion.** Fixed identity (GAP name + `hdr` hand bit) plus the §3.0
envelope (SOF + LEN + CRC + EOF) means a notification from the wrong
device/characteristic, a coalesced/truncated frame, or a firmware byte-order
bug is **rejected**, never parsed into state. Always populate `seq`; the
consumer logs gaps so a flaky link is visible during a busy session.

Identity is fixed and known a-priori: names never carry a MAC suffix, both
gloves run one firmware differing only by GAP name + hand bit, and the central
keys on (name → role) at discovery, then on address for fast reconnect within a
session (MAC may churn across resets, so name is the role anchor).

---

## 13. Open questions for the glove engineer

- [ ] IMU part: 6-axis (yaw drifts, needs `ZERO_IMU`) or 9-axis (absolute yaw)? Spec supports both; pick one and note it.
- [ ] Bend sensor type/ADC width (flex-resistor on 12-bit ESP32 ADC assumed). Confirm so calibration captures the right span.
- [ ] One motor per glove (haptic) — confirm PWM pin and safe duty/duration limits.
- [ ] Physical button present? (drives `flags.BUTTON`.) Optional.
- [ ] Battery gauge available (fuel-gauge IC vs ADC divider)? Affects `battery_pct` accuracy.
- [ ] NVS available for persisting bend calibration across power cycles?
