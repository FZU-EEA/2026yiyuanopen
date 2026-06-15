# Glove → Ring Control (A7Z 解算 + 引导式校准) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Checkbox steps, TDD.

**Goal:** FCM360W glove (BLE GATT server, already streaming real raw flex+IMU) drives the smart_home radial ring entirely via on-A7Z 解算 — gesture from flex, wrist-roll from IMU fusion — plus a **standalone guided calibration app** that captures per-user sensor ranges.

**Architecture:**
```
glove (glove_fw_c, C cli-fw — DONE, ships RAW): BLE notify char ...0002, 40B frame, ≤40Hz
   └─BLE─▶ A7Z ar-ble-hub (BLE central, owns hci0)
              ├─ Frame::parse  (extend: + acc[3]mg, gyr[3] 0.01dps)
              ├─ Calib (per-finger open/fist raw; imu level)  ← /etc/ar-glove/calib.json
              ├─ GestureSolver (calibrated bend → Open/Fist/Pinch/Victory, hysteresis+edge)
              ├─ RollSolver    (acc/gyr → roll → ±detents)
              ├─ KeyMap (gesture/roll → Action) + KeySink (uinput) → smart_home FocusScope/ring
              └─ frame feed → unix socket /run/ar-glove.sock (for the calib app)
   calib app (独立 Slint, A7Z screen): reads /run/ar-glove.sock live raw → guided poses
              → writes /etc/ar-glove/calib.json → ar-ble-hub hot-reloads
```

**Wire contract (from glove_fw_c send_input_frame, VERIFIED):**
`AB | 36 | p[0]=ver<<4|hand | p[1]=seq | p[2]=gesture(0=host) | p[3]=flags(0x01 IMU_OK) | p[4..13]=bend[5] i16 (ADS raw>>4 ~0..2047 for f0-3, f4=aux mV) | p[14..21]=quat i16 (identity 32767,0,0,0) | p[22..23]=aux | p[24..29]=acc[3] i16 mg | p[30..35]=gyr[3] i16 (gyr_raw*50000/32768) | crc8(LEN..payload) | 5A`
Control char ...0004: CMD_CALIB_START=0x02 (resets fw auto-learn), CAPTURE_OPEN/FIST/ZERO_IMU are fw no-ops (calib is host-side). BLE: adv name glove_L/glove_R, svc UUID ...0001, input ...0002 (notify+CCCD), status ...0003, ctrl ...0004 (128-bit, GLOVE_UUID_BYTES base).

**Tech:** Rust (ar-ble-hub, current-thread tokio, bluer), Slint 1.x (calib app), build on A7Z (no local toolchain): `cargo build --release` per push_ble_hub.py. ar-ble-hub Conflicts ar-mode-switcher for hci0 — switcher must yield while hub runs.

---

## Task 1: Frame — parse raw acc/gyr (TDD, ar-ble-hub/src/glove.rs)
- [ ] Add `pub accel: [i16;3]` (mg) and `pub gyro: [i16;3]` (0.01 dps) to `Frame`; default [0;3] for 24B frames.
- [ ] In `parse`, when `len >= 36` decode `accel = i16le(24..)`, `gyro = i16le(30..)`.
- [ ] Test: build a 36B envelope with known acc/gyr, assert decoded values; 24B frame still parses with accel/gyro = 0. `cargo test glove::` green. commit.

## Task 2: Calib model (TDD, new ar-ble-hub/src/calib.rs)
- [ ] `struct Calib { open:[i32;5], fist:[i32;5], imu_level:[i16;3] }` + serde (serde+serde_json already deps? add if missing). `load(path)->Calib` (default = identity/no-cal on missing), `save(path)`.
- [ ] `fn norm(&self, finger:usize, raw:i32) -> i32` → 0..1000 mapped open→0, fist→1000, clamped, span-guarded (≥1).
- [ ] Tests: norm at open=0, fist=1000, midpoint=500, clamp; round-trip save/load. commit.

## Task 3: GestureSolver (TDD, ar-ble-hub/src/gesture.rs)
- [ ] Input: calibrated bend[5] (0..1000). Classify: Open (all <250), Fist (all >700), Pinch (thumb>600 & index>600 & mid/ring/pinky<400), Victory (index<300 & mid<300 & ring>600 & pinky>600), else None.
- [ ] Hysteresis + **edge**: only emit a gesture once when it becomes stable for N=3 frames; re-arm after returning to None. Returns `Option<Gesture>`.
- [ ] Tests: each pose → its gesture once (not repeated while held); jitter below stability count → None. commit.

## Task 4: RollSolver (TDD, ar-ble-hub/src/roll.rs)
- [ ] From accel (mg) compute roll proxy = atan2(ay, az) (integer-friendly: use i32 milli-rad or a LUT-free ratio). Track relative delta; accumulate; emit Left/Right per ±STEP detent (reuse keymap STEP feel). Optionally blend gyro x for responsiveness.
- [ ] Tests: rolling accel from level→±90° crosses N detents; small tilt debounced. commit.

## Task 5: Wire 解算 into ar-ble-hub (src/main.rs)
- [ ] Replace the keymap's gesture/quat reliance: on each parsed Frame → Calib.norm → GestureSolver + RollSolver → produce Action list (Summon/Back/Select/Left/Right) → KeySink. Keep Victory→manual mode toggle.
- [ ] Load Calib from /etc/ar-glove/calib.json at start; SIGHUP or mtime-watch reload. commit.
- [ ] Feed each decoded frame (raw bend+acc+gyro, normalized bend) as JSON line to /run/ar-glove.sock (unix datagram/stream) for the calib app. commit.

## Task 6: Standalone calibration app (独立 Slint, new a7z_ar/glove_calib/)
- [ ] Slint UI: full-screen guided wizard over black AR bg. Steps: 连接中 → 张开手掌(2s capture open[5]) → 握拳(2s fist[5]) → 捏合(verify) → 手平放静止(imu_level) → 腕左/右转到底(roll range) → 保存. Live 5-finger bars + IMU readout from /run/ar-glove.sock.
- [ ] Rust: read /run/ar-glove.sock frames, drive the wizard state machine, average capture windows, write /etc/ar-glove/calib.json. systemd glove-calib.service (manual-start; stops ar-ble-hub stream-only? no — hub keeps running, app only reads socket + writes json).
- [ ] Build on A7Z; run; verify calib.json written. commit.

## Task 7: Hardware bring-up + ring test (A7Z + glove)
- [ ] Free hci0: stop ar-mode-switcher (or have it skip while calib). Start ar-ble-hub (not SIM). Power glove → confirm BLE connect (adv glove_L), input CCCD subscribe, frames flowing (hub log: gesture/roll actions).
- [ ] Run calib app, calibrate. Then: open hand→ring summons, roll→rotates, pinch→selects, fist→back. Screenshot the ring responding to the real glove. commit.

## Self-check vs intent
- glove→A7Z direct (BLE), no PC ✓ (Task 5/7) · A7Z 解算 all ✓ (Tasks 1-5) · 独立引导校准程序 ✓ (Task 6) · drives 圆环 ✓ (Task 7).

## Risks / deps
- FCM360W BLE stability (FCM360W_BLE修复报告.md) — confirm A7Z central connects+holds. ar-ble-hub C2 review items (gesture edge dedup — covered Task 3; quat roll — replaced by accel roll Task 4; X focus — ensure smart_home has keyboard focus when ring active).
