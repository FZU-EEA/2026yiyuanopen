# TASK-058 Report

## Goal

Explain how `ble_peripheral.py` originally implements BLE communication.

## File Read

- `UniKnect/current_dual_end_backup_20260526_151726/fcm360w_ble_test/ble_peripheral.py`

## Conclusion

`ble_peripheral.py` implements FCM360W as a BLE Peripheral / GATT Server. It advertises itself as `FCM360-SmartHome` and waits for a Central device, originally documented as RK3568, to connect.

This is the opposite role from the current EC200U receive-only test plan:

- Original file: FCM360W = Server/Peripheral, RK3568 = Client/Central.
- Current target: EC200U = Server/Peripheral, FCM360W = Client/Central.

## GATT Design

- Service UUID: `12345678-1234-5678-1234-567812345678`
- TX characteristic UUID: `12345678-1234-5678-1234-567812345679`
  - Direction: FCM360W -> Central.
  - Mechanism: Notify.
- RX characteristic UUID: `12345678-1234-5678-1234-56781234567A`
  - Direction: Central -> FCM360W.
  - Mechanism: Write / Write Without Response.

## Communication Flow

1. `init()` calls `ble.serverInit(_ble_callback)`.
2. `init()` calls `ble.gattStart()`.
3. `_setup_gatt_service()` registers one custom primary service with two characteristics.
4. `_start_advertising()` sets local name `FCM360-SmartHome`, configures advertising data, and calls `ble.advStart()`.
5. A Central device scans, discovers `FCM360-SmartHome`, connects, and discovers the service.
6. Central writes commands to RX characteristic.
7. FCM360W receives write event `event_id == 20`, prints the payload, and calls `_handle_command(data)`.
8. `_handle_command()` decodes the command and sends JSON acknowledgement through TX notify via `send_data(resp)`.
9. `main_loop()` also sends periodic JSON status every 3 seconds while connected.

## Key APIs Used

- Server init: `ble.serverInit(callback)`
- Start BLE stack: `ble.gattStart()`
- Add service: `ble.addService(...)`
- Add characteristic: `ble.addChara(...)`
- Set characteristic value: `ble.addCharaValue(...)`
- Add CCCD: `ble.addCharaDesc(...)`
- Advertising name/data: `ble.setLocalName(...)`, `ble.setAdvParam(...)`, `ble.setAdvData(...)`, `ble.setAdvRspData(...)`
- Start advertising: `ble.advStart()`
- Notify central: `ble.sendNotification(conn_id, handle, msg)`

## Risks / Notes

- `_tx_handle = 3` is hardcoded. If the firmware assigns different handles, notify may fail.
- The file assumes event `20` is server write indication and event `22` is read request.
- The advertised service uses 128-bit UUIDs, while the current EC200U receive-only test uses short UUIDs `0xFFE0` / `0xFFE2`.
- This file does not implement button-triggered sending and does not actively scan/connect to another BLE server.
