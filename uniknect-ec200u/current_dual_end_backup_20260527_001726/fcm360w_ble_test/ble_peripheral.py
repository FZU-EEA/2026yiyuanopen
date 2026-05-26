# FCM360W QuecPython BLE Peripheral (GATT Server)
#
# Advertises a custom "Smart Home Bridge" service so the RK3568
# development board can discover and connect via BLE. Exposes two
# characteristics:
#   - TX (notify): FCM360 → RK3568, for sending sensor data / status
#   - RX (write):  RK3568 → FCM360, for receiving commands
#
# Upload this file to the FCM360 and run it. The board connects
# via bluetoothctl or a Python bleak script.

import ble
import utime
import ujson

# Custom 128-bit UUIDs for our service + characteristics
SERVICE_UUID  = bytearray([0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x78,
                           0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x78])
TX_CHAR_UUID  = bytearray([0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x78,
                           0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x79])
RX_CHAR_UUID  = bytearray([0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x78,
                           0x12,0x34,0x56,0x78,0x12,0x34,0x56,0x7A])

# State
_connected = False
_conn_id = -1
_tx_handle = -1

def _ble_callback(args):
    global _connected, _conn_id, _tx_handle
    event_id = args[0]
    status = args[1]

    if event_id == 0:  # BLE_START_STATUS_IND
        if status == 0:
            print('[BLE] GATT started OK')
        else:
            print('[BLE] GATT start failed:', status)

    elif event_id == 1:  # BLE_STOP_STATUS_IND
        print('[BLE] GATT stopped')

    elif event_id == 16:  # BLE_CONNECT_IND
        _connected = True
        _conn_id = args[2]
        print('[BLE] Connected! conn_id={}'.format(_conn_id))

    elif event_id == 17:  # BLE_DISCONNECT_IND
        _connected = False
        _conn_id = -1
        print('[BLE] Disconnected, re-advertising...')
        _start_advertising()

    elif event_id == 20:  # BLE_SERVER_WRITE_IND (data received from central)
        data = args[2]
        print('[BLE] RX data: {}'.format(data))
        _handle_command(data)

    elif event_id == 22:  # BLE_SERVER_READ_IND
        print('[BLE] Read request')

    else:
        print('[BLE] Event:', event_id, 'status:', status)


def _handle_command(data):
    """Process commands received from RK3568 over BLE."""
    try:
        if isinstance(data, (bytes, bytearray)):
            cmd = data.decode('utf-8').strip()
        else:
            cmd = str(data).strip()
        print('[CMD] Received:', cmd)

        # Echo back acknowledgement
        resp = ujson.dumps({'ack': cmd, 'ts': utime.ticks_ms()})
        send_data(resp)
    except Exception as e:
        print('[CMD] Error:', e)


def send_data(msg):
    """Send data to the connected central via TX characteristic notify."""
    global _conn_id, _tx_handle
    if not _connected or _conn_id < 0 or _tx_handle < 0:
        print('[BLE] Not connected, cannot send')
        return False
    try:
        if isinstance(msg, str):
            msg = msg.encode('utf-8')
        ble.sendNotification(_conn_id, _tx_handle, msg)
        print('[BLE] TX: {} bytes'.format(len(msg)))
        return True
    except Exception as e:
        print('[BLE] TX error:', e)
        return False


def _start_advertising():
    """Configure and start BLE advertising."""
    # Set device name
    ble.setLocalName(0, 'FCM360-SmartHome')

    # Advertisement parameters
    # min_interval, max_interval, adv_type(0=connectable), own_addr_type,
    # channel_map(7=all), filter_policy, tx_power
    ble.setAdvParam(0x0020, 0x0040, 0, 0, 7, 0, 0)

    # Advertisement data: flags + name
    adv_data = bytearray([
        0x02, 0x01, 0x06,  # Flags: LE General + BR/EDR Not Supported
        0x11, 0xFF, 0xFF, 0xFF,  # Manufacturer specific (placeholder)
    ])
    ble.setAdvData(adv_data)

    # Scan response: complete local name
    name = b'FCM360-SmartHome'
    scan_rsp = bytearray([len(name) + 1, 0x09]) + name
    ble.setAdvRspData(scan_rsp)

    ble.advStart()
    print('[BLE] Advertising started as "FCM360-SmartHome"')


def _setup_gatt_service():
    """Register the custom GATT service with TX + RX characteristics."""
    global _tx_handle

    # Add primary service (server_id=1)
    ble.addService(1, 1, 0, 0, SERVICE_UUID)

    # TX characteristic: notify (prop=0x10)
    # server_id=1, chara_id=1
    ble.addChara(1, 1, 0x10, 0, 0, TX_CHAR_UUID)
    ble.addCharaValue(1, 1, bytearray(b'\x00'))
    # CCCD descriptor for notify
    ble.addCharaDesc(1, 1, 1, 1, 0x2902, bytearray(b''))

    # RX characteristic: write (prop=0x08) + write-no-resp (prop=0x04)
    # server_id=1, chara_id=2
    ble.addChara(1, 2, 0x0C, 0, 0, RX_CHAR_UUID)
    ble.addCharaValue(1, 2, bytearray(b'\x00'))

    # Commit the service
    ble.clearChara()
    print('[BLE] GATT service registered')

    # Get TX attribute handle for notifications
    # This typically needs to be discovered after service registration.
    # On QuecPython, the handle is assigned sequentially.
    _tx_handle = 3  # Usually handle 3 for first characteristic value


def init():
    """Initialize BLE peripheral."""
    print('[BLE] Initializing FCM360 BLE peripheral...')

    # Initialize GATT server
    ret = ble.serverInit(_ble_callback)
    if ret != 0:
        print('[BLE] serverInit failed:', ret)
        return False

    # Start GATT
    ret = ble.gattStart()
    if ret != 0:
        print('[BLE] gattStart failed:', ret)
        return False

    utime.sleep_ms(500)

    # Setup service
    _setup_gatt_service()

    utime.sleep_ms(200)

    # Start advertising
    _start_advertising()

    print('[BLE] Ready! Waiting for connections...')
    return True


def main_loop():
    """Main loop: periodically send status if connected."""
    count = 0
    while True:
        utime.sleep(3)
        if _connected:
            count += 1
            status = ujson.dumps({
                'type': 'status',
                'cnt': count,
                'ts': utime.ticks_ms(),
                'msg': 'hello from FCM360'
            })
            send_data(status)


# Entry point
if init():
    print('=== FCM360 BLE Peripheral Running ===')
    print('Service UUID: 12345678-1234-5678-1234-567812345678')
    print('TX Char UUID: 12345678-1234-5678-1234-567812345679 (notify)')
    print('RX Char UUID: 12345678-1234-5678-1234-56781234567A (write)')
    main_loop()
else:
    print('BLE init failed!')
