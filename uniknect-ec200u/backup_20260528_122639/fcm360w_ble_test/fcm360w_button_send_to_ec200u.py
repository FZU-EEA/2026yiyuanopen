# -*- coding: UTF-8 -*-
# FCM360W BLE auto-send test.
# Role: BLE Client/Central. Sends "hello" to EC200U once per second.

import ble
import utime


SERVER_NAME = "EC200U-BLE"
SCAN_TIMEOUT_MS = 15000
CONN_TIMEOUT_MS = 10000
DISC_TIMEOUT_MS = 7000
AUTO_SEND_INTERVAL_MS = 1000

SVC_UUID = 0xFFE0
RX_UUID = 0xFFE2

E_START = 0
E_STOP = 1
E_CONNECT = 16
E_DISCONNECT = 17
E_SCAN = 19
E_MTU = 20
E_DISC_SVC_START = 26
E_DISC_SVC = 27
E_DISC_CHARA = 28
E_DISC_DESC = 29
E_WRITE_RSP = 30
E_WRITE_NO_RSP = 31
E_ATT_ERR = 37

_conn_id = -1
_connected = False
_target_addr = None
_target_addr_type = 0
_svc_start = 0
_svc_end = 0
_rx_handle = 0
_last_send_ms = 0


def log(*args):
    print("[FCM360-BLE] " + " ".join([str(arg) for arg in args]))


def _format_addr(addr):
    try:
        return "{:02x}:{:02x}:{:02x}:{:02x}:{:02x}:{:02x}".format(
            addr[0], addr[1], addr[2], addr[3], addr[4], addr[5]
        )
    except Exception:
        return str(addr)


def _ble_cb(args):
    global _conn_id, _connected, _target_addr, _target_addr_type
    global _svc_start, _svc_end, _rx_handle

    event = args[0]
    status = args[1]

    if event == E_START:
        log("start status={}".format(status))

    elif event == E_STOP:
        log("stop status={}".format(status))

    elif event == E_SCAN:
        if status == 0 and len(args) >= 6:
            name = args[3]
            if name and SERVER_NAME in str(name):
                _target_addr_type = args[4]
                _target_addr = args[5]
                log("found name={} addr_type={} addr={}".format(
                    name, _target_addr_type, _format_addr(_target_addr)
                ))

    elif event == E_CONNECT:
        if status == 0:
            _conn_id = args[2]
            _connected = True
            log("connected id={} addr={}".format(_conn_id, _format_addr(args[3])))
        else:
            log("connect failed status={}".format(status))

    elif event == E_DISCONNECT:
        log("disconnected status={}".format(status))
        _connected = False
        _conn_id = -1
        _rx_handle = 0

    elif event == E_MTU:
        if status == 0 and len(args) >= 4:
            log("mtu handle={} mtu={}".format(args[2], args[3]))

    elif event == E_DISC_SVC_START:
        log("discover service start status={}".format(status))

    elif event == E_DISC_SVC:
        if status == 0 and len(args) >= 5:
            start_handle = args[2]
            end_handle = args[3]
            short_uuid = args[4]
            log("service start={} end={} uuid={}".format(
                start_handle, end_handle, hex(short_uuid)
            ))
            if short_uuid == SVC_UUID:
                _svc_start = start_handle
                _svc_end = end_handle
                log("target service found")
        else:
            log("service discover status={}".format(status))

    elif event == E_DISC_CHARA:
        if status == 0 and len(args) >= 4:
            _parse_characteristics(args[2], args[3])
        else:
            log("characteristic discover status={}".format(status))

    elif event == E_DISC_DESC:
        log("descriptor event", args)

    elif event == E_WRITE_RSP or event == E_WRITE_NO_RSP:
        log("write response event={} status={} args={}".format(event, status, args))

    elif event == E_ATT_ERR:
        log("ATT error", args)


def _parse_characteristics(data_len, data):
    global _rx_handle

    if data_len <= 0 or len(data) == 0:
        return

    pair_len = data[0]
    if pair_len <= 0:
        return

    count = int((data_len - 1) / pair_len)
    log("characteristic data_len={} pair_len={} count={}".format(data_len, pair_len, count))

    for i in range(count):
        base = i * pair_len
        try:
            handle = (data[base + 2] << 8) | data[base + 1]
            props = data[base + 3]
            value_handle = (data[base + 5] << 8) | data[base + 4]
            short_uuid = 0
            if pair_len == 7:
                short_uuid = (data[base + 7] << 8) | data[base + 6]
            log("char handle={} props={} value_handle={} uuid={}".format(
                handle, hex(props), value_handle, hex(short_uuid)
            ))
            if short_uuid == RX_UUID:
                # Some FCM360W firmware reports the characteristic value
                # handle in the first handle field and leaves value_handle=0
                # when discovering the EC200U/UniKnect GATT server.
                _rx_handle = value_handle if value_handle else handle
                log("target RX handle={}".format(_rx_handle))
        except Exception as exc:
            log("parse char failed", exc)


def start_ble():
    ret = ble.clientInit(_ble_cb)
    if ret != 0:
        log("clientInit failed", ret)
        return -1

    ret = ble.gattStart()
    if ret != 0:
        log("gattStart failed", ret)
        return -1

    utime.sleep_ms(500)
    try:
        log("status", ble.getStatus())
    except Exception:
        pass
    return 0


def scan_and_connect():
    global _target_addr

    _target_addr = None
    ble.setScanParam(1, 0x100, 0x50, 0, 0)
    ret = ble.scanStart()
    if ret != 0:
        log("scanStart failed", ret)
        return -1

    log("scanning for {}".format(SERVER_NAME))
    start = utime.ticks_ms()
    while utime.ticks_diff(utime.ticks_ms(), start) < SCAN_TIMEOUT_MS:
        if _target_addr is not None:
            break
        utime.sleep_ms(100)

    ble.scanStop()

    if _target_addr is None:
        log("target not found")
        return -1

    ret = ble.connect(_target_addr_type, _target_addr)
    if ret != 0:
        log("connect call failed", ret)
        return -1

    start = utime.ticks_ms()
    while utime.ticks_diff(utime.ticks_ms(), start) < CONN_TIMEOUT_MS:
        if _connected:
            return 0
        utime.sleep_ms(100)

    log("connect timeout")
    return -1


def discover_rx():
    global _rx_handle

    if not _connected:
        log("not connected")
        return -1

    _rx_handle = 0
    ret = ble.discoverAllService(_conn_id)
    if ret != 0:
        log("discoverAllService failed", ret)
        return -1

    start = utime.ticks_ms()
    while utime.ticks_diff(utime.ticks_ms(), start) < DISC_TIMEOUT_MS:
        if _svc_start and _svc_end:
            break
        utime.sleep_ms(100)

    if not _svc_start or not _svc_end:
        log("target service not found")
        return -1

    ret = ble.discoverAllChara(_conn_id, _svc_start, _svc_end)
    if ret != 0:
        log("discoverAllChara failed", ret)
        return -1

    start = utime.ticks_ms()
    while utime.ticks_diff(utime.ticks_ms(), start) < DISC_TIMEOUT_MS:
        if _rx_handle:
            break
        utime.sleep_ms(100)

    if not _rx_handle:
        log("RX characteristic not found")
        return -1

    log("ready rx_handle={}".format(_rx_handle))
    return 0


def send_message(text):
    if not _connected:
        log("not connected; cannot send")
        return -1

    if not _rx_handle:
        log("no RX handle; cannot send")
        return -1

    data = bytearray(text.encode("utf-8"))
    ret = ble.writeChara(_conn_id, _rx_handle, 0, 0, data)
    log("send text={} ret={}".format(text, ret))
    return ret


def run():
    global _last_send_ms

    if start_ble() != 0:
        return

    while scan_and_connect() != 0:
        log("retry connect in 3s")
        utime.sleep(3)

    if discover_rx() != 0:
        log("discover failed; stop")
        return

    _last_send_ms = utime.ticks_ms()
    log("ready; sending hello every {} ms".format(AUTO_SEND_INTERVAL_MS))

    while True:
        if not _connected:
            log("connection lost; reconnecting")
            while scan_and_connect() != 0:
                utime.sleep(3)
            discover_rx()

        now = utime.ticks_ms()
        if utime.ticks_diff(now, _last_send_ms) >= AUTO_SEND_INTERVAL_MS:
            _last_send_ms = now
            send_message("hello")

        utime.sleep_ms(50)


run()
