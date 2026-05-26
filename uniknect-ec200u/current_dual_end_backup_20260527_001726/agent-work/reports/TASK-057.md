# TASK-057 Report

## Goal

Create a minimal BLE one-way test where FCM360W sends a message to EC200U/UniKnect by pressing the non-reset button, and EC200U prints the received data on the STM32 serial console.

## Assumptions

- EC200U/UniKnect runs as BLE Server/Peripheral.
- FCM360W runs as BLE Client/Central.
- FCM360W board button is one of the two pins used by the upstream `keyscan.py` demo: `Pin.GPIO4` or `Pin.GPIO30`; the test script registers both.
- EC200U serial debug is satisfied by `print()` to the MicroPython/Thonny serial console. Optional UART2 debug is present but disabled by default.

## Added Files

- `UniKnect/current_dual_end_backup_20260526_151726/device_current/ec200u_ble_rx_only.py`
- `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py`
- `agent-work/reports/TASK-057.md`

## Existing Files Modified

- None.

## BLE Contract

- Device name: `EC200U-BLE`
- Service UUID: `0xFFE0`
- RX characteristic UUID: `0xFFE2`
- Direction: FCM360W writes to EC200U; EC200U receives via `BLE.EVT_VAL_DATA`.

## Test Flow

1. Copy `ec200u_ble_rx_only.py` to EC200U/UniKnect and run it first.
2. Confirm EC200U serial prints advertising status.
3. Copy `fcm360w_ble_test/fcm360w_button_send_to_ec200u.py` to FCM360W and run it.
4. Confirm FCM360W finds `EC200U-BLE`, connects, discovers service `0xFFE0`, and finds RX characteristic `0xFFE2`.
5. Press the non-reset button on FCM360W.
6. Confirm EC200U serial prints a line containing `FCM360W_BUTTON,seq=...`.

## Verification

Static verification completed in this turn:

```powershell
Test-Path D:\code\quactel\UniKnect\current_dual_end_backup_20260526_151726\device_current\ec200u_ble_rx_only.py
Test-Path D:\code\quactel\UniKnect\current_dual_end_backup_20260526_151726\fcm360w_ble_test\fcm360w_button_send_to_ec200u.py
python -B -c "p=r'D:\code\quactel\UniKnect\current_dual_end_backup_20260526_151726\device_current\ec200u_ble_rx_only.py'; compile(open(p, encoding='utf-8').read(), p, 'exec'); print('OK ec200u')"
python -B -c "p=r'D:\code\quactel\UniKnect\current_dual_end_backup_20260526_151726\fcm360w_ble_test\fcm360w_button_send_to_ec200u.py'; compile(open(p, encoding='utf-8').read(), p, 'exec'); print('OK fcm360w')"
```

- File existence: passed.
- Syntax compile without writing `.pyc`: passed.
- The first copy created under `FCM360W/ble_comm/` was moved into the `current_dual_end_backup_20260526_151726` folder and removed from the old location.
- Hardware BLE verification has not been run here.

## Risks

- If neither GPIO4 nor GPIO30 is the physical non-reset button on the exact FCM360W board, change `BUTTON_PINS`.
- If FCM360W characteristic discovery event layout differs on the installed firmware, `_parse_characteristics()` may need adjustment.
- If EC200U `BLE.DATAFMT_STRING` returns hex strings, the server script decodes common hex payloads before printing.

## 2026-05-26 Runtime Fix

- Symptom on FCM360W: `AttributeError: type object 'Pin' has no attribute 'GPIO4'`.
- Cause: the installed firmware does not expose `Pin.GPIO4` / `Pin.GPIO30` constants at runtime even though the copied examples/stubs reference them.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_221242`
- Fix:
  - `BUTTON_PINS` now uses `getattr(Pin, "GPIO4", 4)` and `getattr(Pin, "GPIO30", 30)`.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 Handle Discovery Fix

- User hardware log showed EC200U advertising and FCM360W connecting successfully.
- FCM360W discovered service `0xFFE0` and characteristic UUID `0xFFE2`, but reported `value_handle=0`.
- The discovered first handle was `18`, which is the likely EC200U characteristic value handle.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_223510`
- Fix:
  - When UUID is `0xFFE2`, use `value_handle` if nonzero, otherwise fall back to `handle`.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 Button Polling Fallback

- User hardware log showed handle discovery fixed: `target RX handle=18` and `ready rx_handle=18`.
- New symptom on FCM360W:
  - `button setup failed gpio=4 err=Interrupt initialization failed`
  - `button setup failed gpio=30 err=Interrupt initialization failed`
- Cause:
  - The selected GPIOs may not support `ExtInt` in this firmware/board configuration.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_223916`
- Fix:
  - If `ExtInt` setup fails, the script now falls back to `Pin(...).read()` polling.
  - `poll_buttons()` detects active-low falling transitions and queues the same send action.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 S2 GPIO Correction

- User corrected the hardware mapping: FCM360W user button S2 is connected to GPIO24.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_225016`
- Fix:
  - `BUTTON_PINS` now contains only `getattr(Pin, "GPIO24", 24)`.
  - The previous GPIO4/GPIO30 candidates were removed from the active test path.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 GPIO Enum Attempt

- User hardware log showed both GPIO24 interrupt and polling initialization failed:
  - `button setup failed gpio=24 err=Interrupt initialization failed`
  - `button polling setup failed gpio=24 err=GPIO initialization failed`
- Local FCM360W test report suggests this firmware may not expose GPIO24 as directly usable through `machine.Pin`.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_225513`
- Fix attempt:
  - Prefer firmware enum constants `ExtInt.GPIO24` / `Pin.GPIO24` when available, because enum values may not equal numeric `24`.
  - Add logs for `ext_pin` and `pin_id` to confirm runtime mapping.
  - Update ready text to `press S2 GPIO24`.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 GPIO3-GND Trigger

- User changed the trigger plan: since GPIO24 cannot be used normally, treat GPIO3 pulled low to GND as the button press.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_230118`
- Fix:
  - `BUTTON_GPIO_NO` changed from `24` to `3`.
  - `BUTTON_PIN_IDS` now uses `getattr(Pin, "GPIO3", 3)`.
  - `BUTTON_EXTINT_IDS` now uses `getattr(ExtInt, "GPIO3", ...)`.
  - Runtime prompt changed to `ready; pull GPIO3 to GND to send`.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.

## 2026-05-26 Auto Hello Sender

- User reported GPIO3 also does not work and requested automatic sending after FCM360W starts.
- Backup created before editing:
  - `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/fcm360w_button_send_to_ec200u.py.s.bak_20260526_230843`
- Fix:
  - Removed `machine.ExtInt` / `machine.Pin` dependency from the FCM360W script.
  - Removed all button/GPIO setup and polling from the active path.
  - Added `AUTO_SEND_INTERVAL_MS = 1000`.
  - After BLE connection and RX handle discovery, the script sends exact text `hello` once per second.
- Verification:
  - `python -B -c "... compile(...)"` passed for the updated FCM360W script.
