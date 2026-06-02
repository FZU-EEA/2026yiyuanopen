# -*- coding: UTF-8 -*-
# EC200U/UniKnect BLE receive-only test.
# Role: BLE Server/Peripheral. It receives FCM360W writes and prints debug.

import utime
from quectel import BLE

try:
    import machine
except Exception:
    machine = None


DEVICE_NAME = "EC200U-BLE"

SERV_ID = 0
CHAR_RX_ID = 0

SVC_UUID = 0xFFE0
RX_UUID = 0xFFE2

# Keep this disabled until UART2 pins are confirmed free.
# print() already goes to the MicroPython serial console.
DEBUG_UART_ENABLED = False
DEBUG_UART_ID = 2
DEBUG_UART_BAUD = 115200

_ble = None
_debug_uart = None
_connected = False
_rx_count = 0


def _str_to_hex(text):
    return "".join(["%02X" % b for b in text.encode("utf-8")])


def _looks_hex(text):
    if not isinstance(text, str):
        return False
    if len(text) == 0 or (len(text) % 2) != 0:
        return False
    for ch in text:
        if ch not in "0123456789abcdefABCDEF":
            return False
    return True


def _decode_value(value):
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except Exception:
            return str(value)

    if isinstance(value, bytearray):
        try:
            return bytes(value).decode("utf-8")
        except Exception:
            return str(value)

    if isinstance(value, str):
        if _looks_hex(value):
            try:
                return bytes.fromhex(value).decode("utf-8")
            except Exception:
                return value
        return value

    return str(value)


def _debug_init():
    global _debug_uart
    if not DEBUG_UART_ENABLED or machine is None:
        return

    try:
        try:
            _debug_uart = machine.UART(DEBUG_UART_ID, DEBUG_UART_BAUD, rxbuf=256)
        except Exception:
            _debug_uart = machine.UART(DEBUG_UART_ID, DEBUG_UART_BAUD)
        dbg("UART debug enabled id={} baud={}".format(DEBUG_UART_ID, DEBUG_UART_BAUD))
    except Exception as exc:
        _debug_uart = None
        print("[EC200U-BLE] UART debug disabled:", exc)


def dbg(*args):
    line = "[EC200U-BLE] " + " ".join([str(arg) for arg in args])
    print(line)

    if _debug_uart is not None:
        try:
            _debug_uart.write(line + "\r\n")
        except Exception:
            pass


def _ble_cb(evt):
    global _connected, _rx_count

    event = evt.get("event")

    if event == BLE.EVT_CONNECTED:
        _connected = True
        dbg("connected", evt)

    elif event == BLE.EVT_DISCONNECTED:
        _connected = False
        dbg("disconnected", evt)

    elif event == BLE.EVT_MTU:
        dbg("mtu", evt.get("mtu"))

    elif event == BLE.EVT_VAL_DATA:
        uuid = evt.get("uuid", 0)
        raw = evt.get("value", "")
        text = _decode_value(raw)
        _rx_count += 1
        dbg("rx_count={} uuid={} raw={} text={}".format(_rx_count, hex(uuid), raw, text))

    else:
        dbg("event", evt)


def start():
    global _ble

    _debug_init()
    dbg("starting receive-only server name={}".format(DEVICE_NAME))

    _ble = BLE()
    if not _ble.init(_ble_cb):
        dbg("BLE init failed")
        return -1

    try:
        _ble.set_dataformat(BLE.DATAFMT_STRING)
        dbg("dataformat=string")
    except Exception as exc:
        dbg("set_dataformat skipped", exc)

    _ble.start(DEVICE_NAME)
    try:
        dbg("addr", _ble.get_addr())
    except Exception:
        pass

    _ble.add_service(SERV_ID, SVC_UUID, True)
    _ble.add_character(SERV_ID, CHAR_RX_ID, BLE.PROP_READ | BLE.PROP_WRITE, RX_UUID)
    _ble.set_character_value(
        SERV_ID,
        CHAR_RX_ID,
        BLE.PERM_READ | BLE.PERM_WRITE,
        RX_UUID,
        244,
        _str_to_hex("ready"),
    )

    _ble.advertise()
    dbg("advertising service={} rx_char={}".format(hex(SVC_UUID), hex(RX_UUID)))
    return 0


def stop():
    global _ble

    if _ble is None:
        return

    try:
        _ble.stop()
        dbg("stopped")
    except Exception as exc:
        dbg("stop failed", exc)

    try:
        _ble.deinit()
        dbg("deinitialized")
    except Exception as exc:
        dbg("deinit failed", exc)


def main():
    if start() != 0:
        return

    dbg("ready; waiting for FCM360W button messages")
    try:
        while True:
            utime.sleep(1)
    except KeyboardInterrupt:
        dbg("KeyboardInterrupt")
    finally:
        stop()


main()
