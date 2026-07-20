# 50 · A7Z Multi-Device BLE — Operational Spec & Agent Guardrails

> **Purpose.** This document exists to stop an agent (or human) from making a
> *quick, reasonable-looking* change to the A7Z BLE hub that silently breaks
> multi-device connectivity or causes **irreversible** hardware/UX damage. If you
> are about to touch anything under `ar-ble-hub/`, read §0 and §3 before editing.
> Every claim here is grounded in the live board source (`/home/radxa/ar-ble-hub/src`)
> and bench verification dates in the comments. Companion specs: `00`, `10`, `20`,
> `21`, `22`, `23`, `40` in this folder.

---

## 0. Red lines — the changes that cause irreversible / systemic damage

| # | NEVER do this | Why it is (near-)irreversible |
|---|---------------|-------------------------------|
| 1 | Add a `btmgmt … power off/on` (or call `ensure_central()`) on a code path that can run **while any ACL is live** | Power-cycling `hci0` tears down **every** live BLE link at once — helmet + both gloves + radar drop together. This was the original "多设备断线" bug. See §4. |
| 2 | Remove/​shrink `AR_NET_SVC` (membership) or `RADAR_SVC` from `discovery_uuids()` | The controller-side discovery filter would stop surfacing that device. Dropping `RADAR_SVC` is exactly what caused radar "有时候连不到". See §3.3. |
| 3 | Edit the kernel / `vmlinuz` / DP driver, or `unbind` **et7304** | Standing project rule: never touch kernel files. Unbinding et7304 **bricks the AR-glasses DP output**. Cross-ref DP memory / `docs/a7z-dp-alt-fixes.md`. |
| 4 | "Fix" the helmet's rotating BLE address in firmware, or flash the EC200U (`COM6`) unattended | The EC200U MAC is **vendor-blocked** (no setter); by-name discovery is the only path. `COM6` is a contended live console. See §5. |
| 5 | Treat the git **checkout** as the source of truth and edit it expecting effect | The hub is built **on the board**; the checkout is older ("pre-route-B"). Editing it changes nothing live. See §1. |
| 6 | Re-introduce glove-side finger judgment / set `FLAG_CALIBRATED`, or flash a wrong-hand glove image / skip the post-flash power-cycle | Breaks the A7Z dynamic-calibration plane; a wrong-hand image mis-maps fingers; skipping the power-cycle leaves the glove crashed in an I2C-hung state. See §7–§8. |

---

## 1. Source of truth, build, deploy

- **Authoritative source lives ON the board:** `/home/radxa/ar-ble-hub/src`. The
  checkout `2026yiyuan/a7z_ar/ar-ble-hub` is **older** and lacks route-B / glove2 /
  kernel-auto-connect. There is **no git on the board** — only `*.orig`/`*.prev`
  backups. Develop by editing on the board and rebuilding.
- **Access:** board IP is **DHCP-volatile** (seen `192.168.1.6`, `.3.203`, `.1.41`,
  `192.168.137.x`). Always confirm the current IP; drive it via
  `HOST=<ip> python C:\2026soc\board.py "<cmd>"` (ssh `radxa`/`radxa`;
  `board_pull.py`/`board_push.py` with `MSYS_NO_PATHCONV=1`). Edited board files are
  cached under `C:\2026soc\board_src\`.
- **Build** (cargo is not on the non-interactive PATH):
  `cd /home/radxa/ar-ble-hub && export PATH=/home/radxa/.cargo/bin:$PATH && cargo build --release && cargo test --release`
- **Deploy:** `install -m0755 target/release/ar-ble-hub /usr/local/bin/` then
  `systemctl restart ar-glove`. Service is **`ar-glove.service`** (not
  `ar-ble-hub.service`); log `/var/log/ar-glove.log`.

## 2. Topology

- The A7Z (AR-glasses board) is the **sole BLE central** for the whole AR network,
  on a **single controller `hci0`** (AIC8800-series). Radio is driven raw via
  `btmgmt` (bluetoothd OFF, `btmgmt le on`, advertising OFF, LE-Extended); fixed-
  address peers get controller auto-connect (`btmgmt add-device -a 2`).
- **Single-LE-initiator limit:** only **one** connection attempt may be in flight
  at a time. This limits concurrent *connects* — it does **not** limit LE *scan*
  (verified 2026-07-16: a plain `find -l` surfaced 38 advertisers while both gloves
  kept streaming). Do not conflate the two (this mistake is the root of red-line #1).
- Peripherals: **4 connectable sources** (helmet, glove_L, glove_R, radar) + a
  **watched-only** gateway beacon (`qsm368_home`; home presence is actually keyed on
  WiFi SSID now, not this beacon).

## 3. Device registry (`registry.rs` — authoritative)

### 3.1 Sources

| kind | label | GAP name(s) | service UUID | characteristic |
|------|-------|-------------|--------------|----------------|
| Helmet | `helmet` | `200helmet`, `XR_HUD_ESP32` | `4fafc201-…-c5c9c331914b` | `beb5483e-…-ea07361b26a8` |
| Glove(Left) | `glove_L` | `glove_L` | `5c8e7a00-…-…0001` | `…0002` |
| Glove(Right) | `glove_R` | `glove_R` | `5c8e7a00-…-…0001` | `…0002` |
| Radar | `radar` | `ar_radar` | `5c8e7a00-…-…0005` | `…0006` |

- **Membership UUID** `AR_NET_SVC = 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` is
  advertised by **every** device in this network. The discovery filter uses it to
  reject foreign BLE devices at the controller.
- Radar is **notify-only** and does **not** participate in mode arbitration; its
  `RADAR:`/`RADAR_OK:` lines relay to the same socket as helmet telemetry.

### 3.2 Hand identity comes ONLY from the frame

The hub does **not** infer L/R from which connection a frame arrived on — it reads
the frame's `hand_bit` (`0`=left control glove, `1`=right pressure glove). Keep it
that way; the two hands are **different input planes** (left = flex→gesture/ring,
right = pressure-pattern vocabulary in `press.rs`).

### 3.3 `discovery_uuids()` must stay `{membership, helmet, glove, radar}`

```rust
pub fn discovery_uuids() -> [Uuid; 4] {
    [AR_NET_SVC, HELMET_SVC, GLOVE_SVC, RADAR_SVC]
}
```
`RADAR_SVC` was missing here until 2026-07-19 — the radar was then only findable via
the bare membership marker, so a crowded scan window could drop it ("有时候连不到").
The array length is free to grow (callers do `.into_iter().collect()`); it must
**never shrink** below these four.

## 4. THE gentle-scan invariant (red line #1, in detail)

**Problem it solves:** an absent by-name peer's rediscovery used to begin with
`btmgmt power off` (and `scan_shared`→`ensure_central()` power-cycled again),
tearing down every live ACL on each scan → gloves/helmet dropped in lockstep.

**The invariant now enforced in `l2cap.rs` (deployed + verified 2026-07-16):**

- `any_acl_present()` is the gate. When **any** link is live, the scan path is
  **gentle**: it skips the power-cycle and goes straight to `btmgmt -i hci0 find -l`
  (self-terminating; advertising was never on, so no central re-assert is needed).
- `scan_all_named(gentle)`: the `power off … on` block is **behind `if !gentle`**.
- `scan_shared`: computes `let gentle = any_acl_present();` and calls
  `ensure_central()` **only** when `!gentle`.
- Protect gates read `any_acl_present()` **before** scanning (an earlier bug read it
  *after* the power-cycle → always false → gate never engaged).
- Cadence is now pure churn-spacing (scans no longer drop): `SCAN_RETRY_MAX_DEFAULT
  = 45s`, `HELMET_PROTECT_FLOOR = 20s`. The **cold** path (nothing connected) still
  power-cycles and fast-ramps — that is fine and intended.

**If you refactor scanning:** preserve *exactly* this property — no `power off`,
no `ensure_central()`, on any path reachable while `any_acl_present()`. A "cleanup"
that unifies the cold and gentle paths **will** reintroduce the multi-drop bug.
(A gentle scan that returns 0 devices is logged as abnormal — do not "fix" that by
adding a power-cycle.)

## 5. Helmet address — vendor-blocked, do not chase

The 200-helmet (Quectel **EC200U**) regenerates a **random-static** advertised
address on every BLE start (no factory BT MAC). `AT+QBTLEADDR`/`QBTLERANADDR` are
**get-only**; QuecPython `ble` has `getPublicAddr()` but **no setter**; the rotation
is not a disableable privacy feature. **Only** a Quectel-FAE NV-MAC provisioning
would fix it. Therefore **by-name discovery is the correct and only practical
handling** — do not add a firmware "save/restore address" path. `AR_HELMET_ADDR` /
`AR_RADAR_ADDR` accept a `,public|,random` type suffix (`parse_addr_typed`) but the
helmet address is not stable across resets. **`COM6` is the EC200U's live
QuecPython debug console — contended; never flash it unattended.**

## 6. Glove input pipeline (left control glove)

### 6.1 Wire frame (`glove.rs`)

`SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)`; CRC-8/SMBUS (poly 0x07, init
0x00, MSB-first) over `LEN || payload`. Any frame failing SOF/LEN/CRC/EOF is
dropped. `LEN` = **24 base**, **36 raw-IMU variant**. Payload: `bend[5] u16`,
`quat[4] i16`, then (raw variant) `accel[3] i16 @off 24`, `gyro[3] i16 @off 30`.
Flags: `FLAG_IMU_OK=0x01`, `FLAG_CALIBRATED=0x02`.

### 6.2 `FLAG_CALIBRATED` decides who normalizes — do not regress this

- **CALIBRATED set** → firmware already judged the fingers; hub would trust/clamp.
- **CALIBRATED clear** → hub **owns** normalization via `DynCalib`.

**Current LEFT firmware (C, since 2026-07-20) sends raw `bend` and CLEARS
CALIBRATED on purpose** so the A7Z does dynamic per-session calibration. Do **not**
re-add glove-side Schmitt judgment or set `FLAG_CALIBRATED` — it disables the
dynamic-calibration plane. (The `bend` field is *named* "calibrated 0..1000" in the
struct for legacy reasons; its real meaning is flag-dependent.)

### 6.3 Finger remap + DynCalib (`main.rs`, `calib.rs`)

- `const FINGER_MAP: [usize;5] = [0, 1, 4, 3, 2];` — finger→channel:
  thumb→ch0 (**ignored**), index→ch1, **middle→ch4**, ring→ch3, **pinky→ch2**.
  `bend_out[f] = norm_dyn(f, smooth[FINGER_MAP[f]])`.
- `DynCalib` learns each finger's **session min/max** and maps **inverted**
  (low raw = bent → high norm; high raw = extended → low norm; output 0..1000),
  with warmup/deadband so noise doesn't collapse the range. Thumb (`f==0`) is
  forced to 0. Only the LEFT plane (`hand_bit==0`) is routed through `DynCalib`;
  the RIGHT glove is the pressure plane and is untouched by it.
- `AR_LGLOVE_MASK` is an **interim, reversible** left-finger mask for stale-calib
  channels (`AR_LGLOVE_MASK=none` disables it). It is not a fix — recalibration /
  the raw firmware supersedes it.

### 6.4 Gesture + ring rotation

- Gesture (`gesture.rs`) is **thumb-agnostic**, now an **index-hook** model
  (`IDX_CURL_ON=600`, `IDX_CURL_OFF=350`, `IDX_HOLD=700ms`, `IDX_DBLTAP=450ms`);
  **HIGH norm = bent** (keep DynCalib's inversion consistent with this).
- Wrist roll (`roll.rs`): `feed(accel)` integrates *relative* roll into `Left`/
  `Right` detents every `STEP_RAD=0.20` (~11°); axis selection via `AR_ROLL_AXES`
  (this board: `xz`). Detents → `keysink` `KEY_LEFT`/`KEY_RIGHT` → smart-home ring
  focus. Do not feed absolute orientation (RMS ~1 rad/frame → detent spray).

## 7. Glove firmware & flashing (danger surface)

The gloves are **FCM360W (Eswin ECR6600F)**. The LEFT glove now runs a **compiled C
firmware** (SDK `ECR6600F_v2.1.0`), not QuecPython. Reflashing is a **bricking-risk
real-time hardware write** and must follow the proven procedure (see memory
`glove-flash-reboot-bootrom-trick` / `C:\2026soc\fcm360\flash_tmp\flash_reboot2.py`):
tool knocks `COM13` + CLI `reboot` on `COM14` (watchdog core reset, USB stays up)
to catch the bootrom; `-bintype 0` (all-in-one "oneb"); **power-cycle after** to
clear the I2C hang. `-bintype 1` and the CH342 `flowcontrol` auto-reset do **not**
work on this unit. Recoverable via `allinone.bin`. **Never flash a wrong-hand
image** (L/R differ by `GLOVE_HAND` + `s_slot` map).

## 8. Service env (`ar-glove.service.d/*.conf`)

`AR_GLOVE_ADDR=00:9C:17:26:50:D0` (LEFT glove STA MAC), `AR_HELMET=1`, `AR_RADAR=1`,
`AR_ROLL_AXES=xz`, `AR_GLOVE_TRACE=1`, `AR_IMU_TRACE=0`. Also honored:
`AR_SCAN_MAX_S` (scan-cap override), `AR_LGLOVE_MASK`, `AR_HELMET_ADDR`/
`AR_RADAR_ADDR` (`,public|,random` suffix). `ar-hud` reads helmet telemetry from
`/run/ar-helmet.sock` and does **not** open its own adapter (`AR_HUD_NO_BLE=1`) —
there is exactly one BLE central process.

## 9. Where to look / cross-references

- Connection scheme & network arch: `10-ble-connection-scheme.md`, `00-network-architecture.md`.
- Per-device protocols: `20-…helmet`, `21-…glove`, `22-glove-fcm360w-implementation`, `23-…radar`, `40-radar-threat-frame`.
- Live glove view: `glove-calib-web` on the board `:8082` (reads `/run/ar-glove-live.json`).
- Project memory: `a7z-ble-hub-source-of-truth`, `a7z-ble-multidevice-fix`,
  `gloves-fcm360w-calibration`, `glove-flash-reboot-bootrom-trick`.
