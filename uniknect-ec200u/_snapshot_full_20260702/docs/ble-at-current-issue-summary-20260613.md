# BLE/AT Current Issue Summary - 2026-06-13

## Scope

This summary covers the current UniKnect F413 + EC200U stable-version investigation:

- Device code: `D:\code\quactel\UniKnect\device_current_server_稳定版本`
- PC simulator: `D:\code\quactel\UniKnect\tools\a7z_light_control_sim.py`
- Goal: keep GNSS, TCP cloud telemetry, audio upload, BLE telemetry, BLE light control, WS2812 turn lights, headlight GPIO, and I2C sensors usable together.

## Current Known Results

### 1. BLE long frame risk has been reduced

Current code:

- `helmet_ble.py:40` sets `READ_VALUE_MAX_LEN = 48`.
- `helmet_ble.py:41` sets `MAX_NOTIFY_PAYLOAD = 48`.
- `helmet_ble.py:49` sets `LIGHT_CMD_VALUE_LEN = len("210,0,0,0,211")`.
- `helmet_ble.py:52` sets boot telemetry to `200,1,201`.
- `a7z_light_control_sim.py:17` sends fixed 13-byte light command frames.

Current BLE frame sizes:

| Frame | Example | Raw bytes | Hex chars | Result |
|---|---|---:|---:|---|
| BLE boot | `200,1,201` | 9 | 18 | Low risk |
| Light control | `210,1,0,0,211` | 13 | 26 | Low risk |
| Telemetry | `200,1,80,12,6,1,201` | about 20-22 | about 40-44 | Low risk |

Conclusion:

- The earlier risk of BLE `set_character_value` creating AT/URC lines around or above 128 bytes has been largely removed.
- If the device still blocks after this, the root cause is no longer only "BLE payload too long".

### 2. BLE advertising still correlates with AT failures

Observed log after BLE starts:

```text
[HELMET-BLE] advertising name=200helmet service=0xffe0 char=0xffe1
[HELMET-BLE] light rx char=0xffe2 value_len=13
sendline: AT+QIOPEN=1,0,"TCP","114.66.31.212",9001,0,1
execute command (...) timeout (150000 ticks)
sendline: AT+QICLOSE=0,1
execute command (AT+QICLOSE=0,1) timeout (10000 ticks)
sendline: AT+QGPSLOC=2
execute command (AT+QGPSLOC=2) timeout (3000 ticks)
GNSS get location failed, error code: 549
```

Conclusion:

- BLE short frames are active, but `QIOPEN` still times out after BLE advertising.
- After `QIOPEN` times out, `QICLOSE` and `QGPSLOC` also time out.
- This points to EC200U AT/network/GNSS state being stuck after or during BLE advertising + TCP open.

### 3. `516` and `549` mean different failure classes

Observed earlier:

- `+CME ERROR: 516` from `AT+QGPSLOC=2`: GNSS has no valid fix or no location available.
- `error code: 549` after timeout: AT command did not complete normally.

Conclusion:

- `516` is acceptable during indoor/no-fix conditions.
- `549` is the important failure because it means the AT path or GNSS command path is not responding.

## Ranked Possible Causes For "Cannot Use"

| Rank | Possible cause | Confidence | Evidence / Reason |
|---:|---|---|---|
| 1 | EC200U BLE advertising conflicts with LTE TCP/GNSS internal tasks or shared AT client | High | After BLE advertising, `QIOPEN` blocks for 150s and then `QICLOSE/QGPSLOC` also time out, even though BLE payload is now short. |
| 2 | UniKnect BLE API, socket API, GNSS API all use the same underlying AT client, and Python-level scheduling cannot fully isolate C-level AT operations | Medium-high | `helmet_ble.py` uses `quectel.BLE`; `main.py` socket connect maps to `AT+QIOPEN`; GNSS maps to `AT+QGPSLOC`. These are not raw Python UART writes and can still collide inside firmware. |
| 3 | `QIOPEN` long timeout poisons subsequent AT state | Medium-high | `QIOPEN` waits up to 150s. After it times out, `QICLOSE` and `QGPSLOC` also time out. |
| 4 | BLE URCs still interfere with AT parser even when payload is short | Medium | EC200U docs describe URC as unsolicited output. BLE advertising/connection/value events may still emit URCs on the same AT response path. |
| 5 | BLE/LTE/GNSS RF, antenna, or power coexistence issue | Medium-low | Symptom fits "BLE on, LTE/GNSS bad", but logs only prove AT timeout. Hardware/RF needs external validation. |
| 6 | Network/server/APN problem independent of BLE | Medium-low | `QIOPEN` timeout can happen from network problems, but previous behavior indicates timing is strongly tied to BLE startup. Must compare with `DIAG_MODE="no_ble"`. |
| 7 | Old long BLE frames caused 128-byte buffer overflow | Lower now | This was real earlier because logs showed `Read response buffer failed...128`, but current short frames still reproduce blocking, so it is no longer sufficient as the only explanation. |
| 8 | Audio upload occupies AT with 512-byte chunks | Low for current boot failure, medium for upload failure | Current boot failure happens before audio upload. During recording upload, `UPLOAD_CHUNK=512` and `UPLOAD_CHUNK_DELAY_MS=100` can still be heavy and should remain exclusive. |
| 9 | I2C bus failure causes BLE skips or sensor loss | Low for current AT block | I2C does not use EC200U AT. It can explain sensor/helmet update skips, not `QIOPEN` timeout directly. |

## Frequency Too Low / Throughput Limits

Current intentionally conservative rates:

| Function | Current rate / delay | File reference | Why it is low |
|---|---:|---|---|
| Main telemetry loop | `REPORT_HZ = 1` | `main.py:15` | Avoids GNSS/TCP/BLE fighting over AT while root cause is unresolved. |
| GNSS query | `GPS_QUERY_INTERVAL_MS = 10000` | `main.py:16` | `AT+QGPSLOC=2` can take seconds or fail; querying too often increases AT blockage risk. |
| Network startup | 15s after boot | `main.py:17` | Lets sensors/audio boot before EC200U network operations. |
| BLE boot | 30s after boot | `main.py:40` | Avoids BLE starting before basic network/GNSS prewarm. |
| BLE telemetry | 1s minimum | `helmet_ble.py:42` | BLE value updates use AT/GATT wrapper and must stay low-frequency. |
| BLE PC simulator write/read | 1s defaults | `a7z_light_control_sim.py:370`, `a7z_light_control_sim.py:383` | Enough for switch commands; avoids BLE read/write URC spam. |
| AT short cooldown | 350ms | `main.py:49` | Prevents immediate back-to-back BLE/TCP AT operations. |
| AT slow cooldown | 1000ms | `main.py:50` | Used after BLE stop/start, GNSS, TCP connect. |
| Audio upload chunk | 512 bytes + 100ms | `audio_record_uploader.py:51`, `audio_record_uploader.py:53` | Keeps upload speed moderate; still should be exclusive. |

Important conclusion:

- The low frequency is not just an arbitrary setting. It is a defensive response to EC200U AT blocking and timeout cascades.
- Increasing TCP to 0.2s or BLE/GNSS frequency before isolating the BLE/TCP conflict will likely make failures more frequent.

## Current Code-Level Mitigations Already Added

### BLE frame shortening

- Light command is now `210,H,L,R,211`.
- Telemetry is now compact: `200,1,HR,SPD,SAT,GPS,201`.
- Boot telemetry is now `200,1,201`.
- PC simulator sends 13-byte fixed light command frames.

### AT staggering / gate

Current code includes:

- `AT_COOLDOWN_MS = 350`
- `AT_SLOW_COOLDOWN_MS = 1000`
- BLE send, TCP connect, TCP send, GNSS query attempt to use an application-level gate.

Limit:

- This gate can prevent Python-level overlap, but it cannot prove or control C-level resource conflicts inside UniKnect/EC200U firmware.

### Diagnostic modes

`main.py:11` now has:

```python
DIAG_MODE = "normal"
```

Available modes:

| Mode | Purpose |
|---|---|
| `normal` | Normal feature mode. |
| `no_ble` | Run normal GNSS/TCP/audio path without BLE boot. Confirms whether BLE is required to reproduce. |
| `ble_at_probe` | Start BLE, then repeatedly probe network/AT health. |
| `ble_gnss_probe` | Start BLE, then test GNSS only. |
| `ble_tcp_probe` | Start BLE, then test raw TCP open only. |
| `ble_step_probe` | Start BLE step by step and probe after each step. |

BLE step probe uses `DIAG_BLE_STEP_LIMIT`:

| Step | BLE operation |
|---:|---|
| 1 | `BLE()` + `init()` |
| 2 | `set_dataformat()` |
| 3 | pairing config attempt |
| 4 | `_ble.start(DEVICE_NAME)` |
| 5 | `get_addr()` |
| 6 | `add_service()` |
| 7 | telemetry characteristic |
| 8 | telemetry initial value |
| 9 | light characteristic |
| 10 | light initial value |
| 11 | CCCD descriptor |
| 12 | `advertise()` |

## What Is Not Yet Proven

These are still unknown until the diagnostic modes are run:

1. Whether AT fails immediately after BLE init/start, or only after `advertise()`.
2. Whether `ATI`/network probe still works after BLE advertising.
3. Whether BLE affects only TCP `QIOPEN`, or also GNSS when TCP is not attempted.
4. Whether no-BLE mode can run TCP/GNSS long enough without timeout.
5. Whether stopping BLE before TCP actually prevents `QIOPEN` timeout in normal mode.
6. Whether RF/antenna coexistence is involved.

## Recommended Diagnostic Order

Run each mode long enough to capture COM19 logs.

### 1. No BLE baseline

```python
DIAG_MODE = "no_ble"
```

Expected:

- TCP `QIOPEN` should connect or fail normally.
- GNSS may return `516`, but should not repeatedly become `549`.

Interpretation:

- If no-BLE still fails with `QIOPEN 150s timeout`, network/APN/server or socket handling is also a root cause.
- If no-BLE is stable, BLE is required for the failure.

### 2. BLE AT health

```python
DIAG_MODE = "ble_at_probe"
```

Expected:

- BLE starts.
- Network/AT probe continues responding.

Interpretation:

- If probe times out immediately after BLE, BLE breaks the AT client broadly.
- If probe is OK, TCP/GNSS-specific tests decide the next cause.

### 3. BLE + GNSS only

```python
DIAG_MODE = "ble_gnss_probe"
```

Interpretation:

- `516` is acceptable.
- `549` means BLE can break GNSS command responsiveness even without TCP.

### 4. BLE + raw TCP only

```python
DIAG_MODE = "ble_tcp_probe"
```

Interpretation:

- If only this mode fails, the strongest cause is BLE + LTE TCP `QIOPEN` coexistence.

### 5. BLE step probe

```python
DIAG_MODE = "ble_step_probe"
DIAG_BLE_STEP_LIMIT = 4
```

Then repeat with:

```python
DIAG_BLE_STEP_LIMIT = 8
DIAG_BLE_STEP_LIMIT = 11
DIAG_BLE_STEP_LIMIT = 12
```

Interpretation:

- If step 11 is stable but step 12 fails, `advertise()` is the trigger.
- If step 4 already fails, `_ble.start(DEVICE_NAME)` or BLE power/name startup is the trigger.
- If only step 8 or 10 fails, characteristic value writes/URCs are still involved.

## Current Practical Operating Guidance

Until diagnostics identify the exact trigger:

- Keep BLE frames short.
- Keep BLE light/control at 1s.
- Keep BLE telemetry at 1s or disabled during TCP/GNSS tests.
- Do not raise TCP telemetry to 0.2s yet.
- Keep GNSS at 10s.
- Keep audio upload exclusive.
- Treat `QIOPEN` timeout as a serious state transition: after a 150s timeout, following `QICLOSE`/`QGPSLOC` results are not independent evidence because the AT state may already be poisoned.

## Current Best Hypothesis

The strongest current hypothesis is:

> EC200U BLE advertising, through UniKnect's BLE wrapper and/or EC200U internal coexistence, interferes with the same AT/network/GNSS execution path used by TCP `QIOPEN` and GNSS `QGPSLOC`. BLE payload length was one real problem earlier, but after short frames the remaining failure points to BLE advertising or BLE subsystem state rather than payload size alone.

This hypothesis should be accepted only after:

- `no_ble` is stable.
- `ble_at_probe` or `ble_tcp_probe` reproduces the timeout.
- `ble_step_probe` identifies which BLE startup step first causes AT/GNSS/TCP failure.
