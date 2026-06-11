# -*- coding: UTF-8 -*-
# BLE telemetry bridge for A7Z/200helmet bring-up.
# Current UniKnect BLE wrapper only accepts short integer UUIDs.

import utime
import quectel
from quectel import BLE

try:
    import machine
except:
    machine = None


DEVICE_NAME = "200helmet"

SERV_ID = 0
CHAR_TELEM_ID = 0
CCCD_UUID = 0x2902

SVC_UUID = 0xFFE0
TELEM_UUID = 0xFFE1

PAIRING_ENABLED = True
PAIRING_PIN = "123456"

FRAME_HEAD = 200
FRAME_VERSION = 1
FRAME_TAIL = 201
FRAME_ALLOWED_CHARS = "0123456789,.-"
READ_VALUE_MAX_LEN = 244
MAX_NOTIFY_PAYLOAD = 180
SEND_INTERVAL_MS = 1000
NOTIFY_ATTEMPT_ENABLED = False

_ble = None
_started = False
_connected = False
_notify_enabled = False
_assume_subscribed = True
_last_send_ms = 0
_last_wait_log_ms = 0
_tx_count = 0


def _log(*args):
    print("[HELMET-BLE]", *args)


def _str_to_hex(text):
    return "".join(["%02X" % b for b in text.encode("utf-8")])


def _invoke_at_cmd(cmd):
    funcs = []
    for mod in (quectel, machine):
        if mod is None:
            continue
        mname = getattr(mod, "__name__", "mod")
        for name in ("atcmd", "send_at", "at"):
            if hasattr(mod, name):
                funcs.append(("{}.{}".format(mname, name), getattr(mod, name)))

    if not funcs:
        return False, "no_at_api"

    last = "at_fail"
    for name, fn in funcs:
        for text in (cmd, cmd + "\r\n"):
            try:
                ret = fn(text)
                if (ret is True) or (ret == 0):
                    return True, name
                out = "" if ret is None else str(ret)
                up = out.upper()
                if ("OK" in up) or (out == ""):
                    return True, name
                last = "{}:{}".format(name, out[:80])
            except Exception as exc:
                last = "{}:{}".format(name, str(exc))
    return False, last


def _configure_pairing():
    if not PAIRING_ENABLED:
        _log("pairing disabled")
        return False

    # EC200U BLE SMP pairing is controlled by AT+QBTLESMPCFG on firmware
    # builds that expose a direct AT helper to MicroPython. The current public
    # quectel.BLE examples do not expose a pairing method, so this is best-effort.
    cmd = 'AT+QBTLESMPCFG="config",2,13,{},260'.format(PAIRING_PIN)
    ok, detail = _invoke_at_cmd(cmd)
    if ok:
        _log("pairing config sent pin={} via={}".format(PAIRING_PIN, detail))
        return True

    _log("pairing config unsupported:", detail)
    return False


def _same_uuid(left, right):
    return str(left).replace("-", "").lower() == str(right).replace("-", "").lower()


def _safe_int(v, default=0):
    try:
        return int(v)
    except:
        return default


def _safe_float(v, default=0.0):
    try:
        return float(v)
    except:
        return default


def _sanitize_frame(text):
    out = ""
    for ch in text:
        if ch in FRAME_ALLOWED_CHARS:
            out += ch
    return out


def _set_read_value(text):
    if _ble is None:
        return

    text = _sanitize_frame(text)
    if len(text) > READ_VALUE_MAX_LEN:
        text = text[:READ_VALUE_MAX_LEN]

    try:
        _ble.set_character_value(
            SERV_ID,
            CHAR_TELEM_ID,
            BLE.PERM_READ,
            TELEM_UUID,
            len(text),
            _str_to_hex(text),
        )
    except Exception as exc:
        _log("set read value failed:", exc)


def _build_frame(hr, speed_kmh, lat, lon, sat):
    bpm = _safe_int(hr, 0)
    spd_kmh = _safe_float(speed_kmh, 0.0)
    spd = int(spd_kmh + 0.5)
    latitude = _safe_float(lat, 0.0)
    longitude = _safe_float(lon, 0.0)
    satellites = _safe_int(sat, 0)
    gps = 1 if satellites >= 4 and latitude != 0.0 and longitude != 0.0 else 0
    dur = utime.ticks_ms() // 1000

    return (
        "{},{},{},{},{:.1f},{:.5f},{:.5f},{},{},1,0,{},0,{}"
    ).format(
        FRAME_HEAD,
        FRAME_VERSION,
        bpm,
        spd,
        spd_kmh,
        latitude,
        longitude,
        satellites,
        dur,
        gps,
        FRAME_TAIL,
    )


def _mark_connected(reason):
    global _connected
    if not _connected:
        _connected = True
        _log("connected inferred by", reason)


def _ble_cb(evt):
    global _connected, _notify_enabled

    event = evt.get("event")

    if event == BLE.EVT_CONNECTED:
        _connected = True
        _notify_enabled = _assume_subscribed
        _log("connected", evt, "notify_assumed" if _notify_enabled else "")

    elif event == BLE.EVT_DISCONNECTED:
        _connected = False
        _notify_enabled = False
        _log("disconnected", evt)

    elif event == BLE.EVT_MTU:
        _mark_connected("mtu")
        _log("mtu", evt.get("mtu"))

    elif event == BLE.EVT_DESCDATA:
        _mark_connected("descriptor")
        uuid = evt.get("uuid", "")
        desc_uuid = evt.get("desc_uuid", 0)
        value = str(evt.get("value", "")).upper()
        _log("descriptor uuid={} desc_uuid={} value={}".format(uuid, desc_uuid, value))

        if _same_uuid(uuid, TELEM_UUID) and desc_uuid == CCCD_UUID:
            _notify_enabled = (value == "0100")
            _log("notify", "enabled" if _notify_enabled else "disabled")

    elif event == BLE.EVT_VAL_DATA:
        _mark_connected("value")
        _log("value event", evt)


def start():
    global _ble, _started

    if _started:
        return True

    try:
        _log("starting name={}".format(DEVICE_NAME))
        _ble = BLE()
        if not _ble.init(_ble_cb):
            _log("BLE init failed")
            _ble = None
            return False

        try:
            _ble.set_dataformat(BLE.DATAFMT_STRING)
            _log("dataformat=string")
        except Exception as exc:
            _log("set_dataformat skipped:", exc)

        _configure_pairing()
        _ble.start(DEVICE_NAME)

        try:
            _log("addr", _ble.get_addr())
        except:
            pass

        _ble.add_service(SERV_ID, SVC_UUID, True)
        _ble.add_character(SERV_ID, CHAR_TELEM_ID, BLE.PROP_READ | BLE.PROP_NOTIFY, TELEM_UUID)
        _set_read_value(_build_frame(0, 0, 0, 0, 0))
        _ble.add_descriptor(
            SERV_ID,
            CHAR_TELEM_ID,
            BLE.PERM_READ | BLE.PERM_WRITE,
            CCCD_UUID,
            "0100",
        )
        _ble.advertise()
        _started = True
        _log("advertising name={} service=0x{:04x} char=0x{:04x}".format(
            DEVICE_NAME, SVC_UUID, TELEM_UUID
        ))
        return True
    except Exception as exc:
        _log("start failed:", exc)
        try:
            if _ble:
                _ble.stop()
                _ble.deinit()
        except:
            pass
        _ble = None
        _started = False
        return False


def send(hr, speed_kmh, lat, lon, sat):
    global _connected, _notify_enabled, _last_send_ms, _tx_count, _last_wait_log_ms

    if not _started or _ble is None:
        return False

    now = utime.ticks_ms()
    if not _connected:
        if utime.ticks_diff(now, _last_wait_log_ms) >= 5000:
            _last_wait_log_ms = now
            _log("advertising; waiting for connection; read value not updated")
        return False

    if utime.ticks_diff(now, _last_send_ms) < SEND_INTERVAL_MS:
        return False

    frame = _sanitize_frame(_build_frame(hr, speed_kmh, lat, lon, sat))
    # EC200U AT notify command uses a quoted string. A literal CR/LF inside
    # the payload breaks AT+QBTGATSNOD, so Notify frames must not contain it.
    frame = frame.replace("\r", "").replace("\n", "")
    if len(frame) > MAX_NOTIFY_PAYLOAD:
        frame = frame[:MAX_NOTIFY_PAYLOAD]

    _set_read_value(frame)
    _last_send_ms = now

    if not NOTIFY_ATTEMPT_ENABLED:
        if utime.ticks_diff(now, _last_wait_log_ms) >= 5000:
            _last_wait_log_ms = now
            _log("connected; read polling mode")
        return True

    if not _notify_enabled:
        if utime.ticks_diff(now, _last_wait_log_ms) >= 5000:
            _last_wait_log_ms = now
            _log("connected; read value updated, notify disabled")
        return False

    try:
        _ble.notify(TELEM_UUID, len(frame), frame)
        _tx_count += 1
        if (_tx_count % 10) == 1:
            _log("notify tx#{} {}".format(_tx_count, frame.strip()))
        return True
    except Exception as exc:
        _notify_enabled = False
        _last_wait_log_ms = 0
        _log("notify failed; fallback to read polling:", exc)
        return False


def stop():
    global _ble, _started, _connected, _notify_enabled

    if _ble is None:
        return

    try:
        _ble.stop()
    except:
        pass
    try:
        _ble.deinit()
    except:
        pass

    _ble = None
    _started = False
    _connected = False
    _notify_enabled = False
    _log("stopped")
