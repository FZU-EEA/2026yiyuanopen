# -*- coding: UTF-8 -*-
# UniKnect/EC200U BLE Peripheral test for Radxa A7Z 200helmet HUD.
# Upload this file to UniKnect and run it directly in Thonny.

import utime
from quectel import BLE


DEVICE_NAME = "200helmet"

SERV_ID = 0
CHAR_TELEM_ID = 0

SVC_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
TELEM_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
CCCD_UUID = 0x2902

# UniKnect v1.2.0 Beta BLE wrapper rejects 128-bit UUID strings with
# "can't convert str to int". Use short integer UUIDs by default for current
# bring-up. This requires the A7Z side to temporarily accept these UUIDs.
USE_SHORT_UUIDS = True
DIAG_SVC_UUID = 0xFFE0
DIAG_TELEM_UUID = 0xFFE1

REPORT_PERIOD_MS = 200
READ_VALUE_MAX_LEN = 244
MAX_NOTIFY_PAYLOAD = 180

_ble = None
_connected = False
_notify_enabled = False
_tx_count = 0
_last_advertise_ms = 0
_last_wait_log_ms = 0
_active_svc_uuid = SVC_UUID
_active_telem_uuid = TELEM_UUID


def _log(*args):
    print("[200HELMET-BLE]", *args)


def _str_to_hex(text):
    return "".join(["%02X" % b for b in text.encode("utf-8")])


def _uuid_text(value):
    if isinstance(value, str):
        return value.replace("-", "").lower()
    return str(value).replace("-", "").lower()


def _same_uuid(left, right):
    return _uuid_text(left) == _uuid_text(right)


def _uuid_label(value):
    if isinstance(value, int):
        return hex(value)
    return str(value)


def _safe_call(label, func, *args):
    try:
        return func(*args)
    except Exception as exc:
        _log(label, "failed:", exc)
        raise


def _build_frame(seq):
    # Simulated values for A7Z protocol validation.
    # Replace these with real main.py values only after this BLE link test passes.
    hr = 72 + (seq % 8)
    spd_kmh = 18.0 + ((seq % 20) * 0.2)
    spd = int(spd_kmh + 0.5)
    lat = 24.5005
    lon = 118.6400
    sat = 9
    dur = (seq * REPORT_PERIOD_MS) // 1000

    return (
        "HR:{};SPD:{};SPD_KMH:{:.1f};"
        "LAT:{:.4f};LON:{:.4f};SAT:{};"
        "DUR:{};BT:1;ANT:0;GPS:1;RADAR_OK:0\n"
    ).format(hr, spd, spd_kmh, lat, lon, sat, dur)


def _set_read_value(text):
    global _ble
    if _ble is None:
        return

    value_len = len(text)
    if value_len > READ_VALUE_MAX_LEN:
        text = text[:READ_VALUE_MAX_LEN - 1] + "\n"
        value_len = len(text)

    try:
        _ble.set_character_value(
            SERV_ID,
            CHAR_TELEM_ID,
            BLE.PERM_READ,
            _active_telem_uuid,
            value_len,
            _str_to_hex(text),
        )
    except Exception as exc:
        _log("set read value failed:", exc)


def _notify_text(text):
    global _ble, _tx_count
    if _ble is None:
        return

    if len(text) > MAX_NOTIFY_PAYLOAD:
        text = text[:MAX_NOTIFY_PAYLOAD - 1] + "\n"

    _ble.notify(_active_telem_uuid, len(text), text)
    _tx_count += 1
    _log("notify tx#{} bytes={} frame={}".format(_tx_count, len(text), text.strip()))


def _ble_cb(evt):
    global _connected, _notify_enabled

    event = evt.get("event")

    if event == BLE.EVT_CONNECTED:
        _connected = True
        _notify_enabled = False
        _log("connected", evt)

    elif event == BLE.EVT_DISCONNECTED:
        _connected = False
        _notify_enabled = False
        _log("disconnected", evt)

    elif event == BLE.EVT_MTU:
        _log("mtu", evt.get("mtu"))

    elif event == BLE.EVT_DESCDATA:
        uuid = evt.get("uuid", "")
        desc_uuid = evt.get("desc_uuid", 0)
        value = str(evt.get("value", "")).upper()
        _log("descriptor uuid={} desc_uuid={} value={}".format(uuid, desc_uuid, value))

        if _same_uuid(uuid, _active_telem_uuid) and desc_uuid == CCCD_UUID:
            _notify_enabled = (value == "0100")
            if _notify_enabled:
                _log("notify enabled")
            else:
                _log("notify disabled")

    elif event == BLE.EVT_VAL_DATA:
        _log("value event", evt)

    else:
        _log("event", evt)


def _add_protocol_gatt():
    global _active_svc_uuid, _active_telem_uuid

    _active_svc_uuid = SVC_UUID
    _active_telem_uuid = TELEM_UUID

    _safe_call("add_service", _ble.add_service, SERV_ID, _active_svc_uuid, True)

    props = BLE.PROP_READ | BLE.PROP_NOTIFY
    _safe_call("add_character", _ble.add_character, SERV_ID, CHAR_TELEM_ID, props, _active_telem_uuid)

    initial = _build_frame(0)
    _set_read_value(initial)

    _safe_call(
        "add_descriptor",
        _ble.add_descriptor,
        SERV_ID,
        CHAR_TELEM_ID,
        BLE.PERM_READ | BLE.PERM_WRITE,
        CCCD_UUID,
        "0000",
    )


def _add_diagnostic_gatt():
    global _active_svc_uuid, _active_telem_uuid

    _active_svc_uuid = DIAG_SVC_UUID
    _active_telem_uuid = DIAG_TELEM_UUID

    _log(
        "WARNING: using diagnostic 16-bit UUIDs service={} char={}; "
        "A7Z protocol UUID match will not pass".format(
            _uuid_label(_active_svc_uuid),
            _uuid_label(_active_telem_uuid),
        )
    )

    _safe_call("add_service", _ble.add_service, SERV_ID, _active_svc_uuid, True)

    props = BLE.PROP_READ | BLE.PROP_NOTIFY
    _safe_call("add_character", _ble.add_character, SERV_ID, CHAR_TELEM_ID, props, _active_telem_uuid)

    initial = _build_frame(0)
    _set_read_value(initial)

    _safe_call(
        "add_descriptor",
        _ble.add_descriptor,
        SERV_ID,
        CHAR_TELEM_ID,
        BLE.PERM_READ | BLE.PERM_WRITE,
        CCCD_UUID,
        "0000",
    )


def _start_ble():
    global _ble, _last_advertise_ms

    _log("starting name={}".format(DEVICE_NAME))
    _ble = BLE()

    if not _ble.init(_ble_cb):
        raise RuntimeError("BLE init failed")

    try:
        _ble.set_dataformat(BLE.DATAFMT_STRING)
        _log("dataformat=string")
    except Exception as exc:
        _log("set_dataformat skipped:", exc)

    _safe_call("start", _ble.start, DEVICE_NAME)

    try:
        _log("addr", _ble.get_addr())
    except Exception:
        pass

    if USE_SHORT_UUIDS:
        _add_diagnostic_gatt()
    else:
        try:
            _add_protocol_gatt()
        except Exception as exc:
            _log("protocol 128-bit UUID setup failed:", exc)
            _log("required service={}".format(SVC_UUID))
            _log("required char={}".format(TELEM_UUID))
            _log("current conclusion: this UniKnect quectel.BLE wrapper accepts integer UUIDs only")
            raise

    _safe_call("advertise", _ble.advertise)
    _last_advertise_ms = utime.ticks_ms()
    _log(
        "advertising name={} service={} char={}".format(
            DEVICE_NAME,
            _uuid_label(_active_svc_uuid),
            _uuid_label(_active_telem_uuid),
        )
    )


def _advertise_if_needed():
    # The UniKnect BLE wrapper finalizes the GATT service inside advertise().
    # Repeating advertise() while already advertising can fail at
    # AT+QBTGATSSC=1,1 with "BLE service complete failed: -5".
    return


def _wait_log(text):
    global _last_wait_log_ms
    now = utime.ticks_ms()
    if utime.ticks_diff(now, _last_wait_log_ms) >= 3000:
        _last_wait_log_ms = now
        _log(text)


def _stop_ble():
    global _ble

    if _ble is None:
        return

    try:
        _ble.stop()
        _log("stopped")
    except Exception as exc:
        _log("stop failed:", exc)

    try:
        _ble.deinit()
        _log("deinitialized")
    except Exception as exc:
        _log("deinit failed:", exc)

    _ble = None


def main():
    seq = 0

    try:
        _start_ble()
        _log("ready; waiting for A7Z to connect and subscribe")

        while True:
            if _connected and _notify_enabled:
                try:
                    frame = _build_frame(seq)
                    _set_read_value(frame)
                    _notify_text(frame)
                except Exception as exc:
                    _log("notify failed:", exc)
                seq += 1
            elif _connected:
                _wait_log("connected; waiting for notify subscription")
            else:
                _wait_log("advertising; waiting for A7Z connection")

            utime.sleep_ms(REPORT_PERIOD_MS)

    except KeyboardInterrupt:
        _log("KeyboardInterrupt")
    except Exception as exc:
        _log("runtime error:", exc)
    finally:
        _stop_ble()


main()
