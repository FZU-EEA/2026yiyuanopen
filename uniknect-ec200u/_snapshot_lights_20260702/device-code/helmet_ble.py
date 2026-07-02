# -*- coding: UTF-8 -*-
# BLE telemetry and light-control bridge for A7Z/200helmet bring-up.
# Current UniKnect BLE wrapper only accepts short integer UUIDs.

import utime
import quectel
from quectel import BLE
try:
    import ubinascii
except:
    try:
        import binascii as ubinascii
    except:
        ubinascii = None

try:
    import machine
except:
    machine = None


DEVICE_NAME = "200helmet"

SERV_ID = 0
CHAR_TELEM_ID = 0
CHAR_LIGHT_ID = 1
CCCD_UUID = 0x2902

SVC_UUID = 0xFFE0
TELEM_UUID = 0xFFE1
LIGHT_UUID = 0xFFE2

PAIRING_ENABLED = True
PAIRING_PIN = "123456"

FRAME_HEAD = 200
FRAME_VERSION = 1
FRAME_TAIL = 201
FRAME_ALLOWED_CHARS = "0123456789,.-"
READ_VALUE_MAX_LEN = 48
MAX_NOTIFY_PAYLOAD = 48
SEND_INTERVAL_MS = 1000
NOTIFY_INTERVAL_MS = 3000
NOTIFY_ATTEMPT_ENABLED = True
LIGHT_RX_ENABLED = True
LIGHT_CMD_HEAD = "210"
LIGHT_CMD_TAIL = "211"
LIGHT_CMD_ALLOWED_CHARS = "0123456789,"
LIGHT_CMD_EMPTY_FRAME = "210,0,0,0,211"
LIGHT_CMD_VALUE_LEN = len(LIGHT_CMD_EMPTY_FRAME)
LIGHT_CMD_EMPTY_VALUE = LIGHT_CMD_EMPTY_FRAME
LIGHT_CMD_QUEUE_MAX = 4
TELEM_BOOT_FRAME = "200,1,201"
BLE_START_STEP_NAMES = (
    "init",
    "dataformat",
    "pairing",
    "start_name",
    "addr",
    "service",
    "telem_char",
    "telem_value",
    "light_char",
    "light_value",
    "cccd",
    "advertise",
)

_ble = None
_started = False
_connected = False
_notify_enabled = False
_assume_subscribed = True
_last_send_ms = 0
_last_notify_ms = 0
_last_wait_log_ms = 0
_tx_count = 0
_light_queue = []
_light_last = None
_light_rx_count = 0
_light_bad_count = 0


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


def at_probe(label):
    ok, detail = _invoke_at_cmd("ATI")
    _log("AT probe {} ok={} detail={}".format(label, ok, detail))
    return ok


def _diag_after_step(step_no, step_limit, probe):
    name = BLE_START_STEP_NAMES[step_no - 1]
    _log("start step {} done: {}".format(step_no, name))
    if probe:
        at_probe(name)
    if step_limit and step_no >= step_limit:
        _log("diagnostic stop after step {}: {}".format(step_no, name))
        return True
    return False


def _short_uuid(value):
    try:
        if isinstance(value, int):
            return "%04x" % value
    except:
        pass
    try:
        text = str(value).replace("-", "").lower()
    except:
        return ""
    if text.startswith("0x"):
        text = text[2:]
    try:
        if text.isdigit():
            return "%04x" % int(text)
    except:
        pass
    if len(text) >= 8 and text.startswith("0000"):
        return text[4:8]
    return text


def _same_uuid(left, right):
    return _short_uuid(left) == _short_uuid(right)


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


def _sanitize_light_text(text):
    out = ""
    for ch in text:
        if ch in LIGHT_CMD_ALLOWED_CHARS:
            out += ch
    return out


def _maybe_decode_hex_text(text):
    try:
        if isinstance(text, bytes) or isinstance(text, bytearray):
            raw = bytes(text).decode("utf-8", "ignore")
        else:
            raw = str(text)
    except:
        raw = ""
    raw = raw.strip().strip('"').strip("'").strip()
    if "," in raw:
        return raw
    compact = ""
    for ch in raw:
        if ch not in " \r\n\t:_-":
            compact += ch
    raw = compact
    if len(raw) < 2 or (len(raw) % 2) != 0:
        return raw
    for ch in raw:
        if ch not in "0123456789abcdefABCDEF":
            return raw
    if ubinascii is None:
        return raw
    try:
        return ubinascii.unhexlify(raw).decode("utf-8")
    except:
        return raw


def _set_light_value(text):
    if _ble is None:
        return
    if len(text) > LIGHT_CMD_VALUE_LEN:
        text = text[:LIGHT_CMD_VALUE_LEN]
    try:
        _ble.set_character_value(
            SERV_ID,
            CHAR_LIGHT_ID,
            BLE.PERM_READ | BLE.PERM_WRITE,
            LIGHT_UUID,
            len(text),
            _str_to_hex(text),
        )
    except Exception as exc:
        _log("set light value failed:", exc)


def _parse_light_command(value):
    raw = _maybe_decode_hex_text(value)
    raw = _sanitize_light_text(raw)
    start = raw.find(LIGHT_CMD_HEAD + ",")
    if start < 0:
        return None
    end = raw.find("," + LIGHT_CMD_TAIL, start)
    if end < 0:
        return None
    frame = raw[start:end + 1 + len(LIGHT_CMD_TAIL)]
    parts = frame.split(",")

    # Primary protocol: 210,HEAD,LEFT,RIGHT,211
    if len(parts) == 5:
        head = parts[1]
        left = parts[2]
        right = parts[3]
    # Backward-compatible PC tool format: 210,001,021,SEQ,HEAD,LEFT,RIGHT,211
    elif len(parts) == 8:
        head = parts[4]
        left = parts[5]
        right = parts[6]
    else:
        return None

    if parts[0] != LIGHT_CMD_HEAD or parts[-1] != LIGHT_CMD_TAIL:
        return None
    if head not in ("0", "1") or left not in ("0", "1") or right not in ("0", "1"):
        return None
    return {
        "head": int(head),
        "left": int(left),
        "right": int(right),
    }


def _queue_light_command(cmd):
    global _light_last, _light_rx_count
    _light_rx_count += 1
    cmd["seq"] = _light_rx_count
    _light_queue.append(cmd)
    while len(_light_queue) > LIGHT_CMD_QUEUE_MAX:
        del _light_queue[0]
    _light_last = cmd
    _log("light cmd seq={} head={} left={} right={}".format(
        cmd["seq"], cmd["head"], cmd["left"], cmd["right"]
    ))


def _handle_light_value(evt):
    global _light_bad_count
    if not LIGHT_RX_ENABLED:
        return False
    raw = _maybe_decode_hex_text(evt.get("value", ""))
    if "210," not in raw:
        return False
    uuid = evt.get("uuid", "")
    if uuid not in ("", None, 0) and not _same_uuid(uuid, LIGHT_UUID):
        _log("light cmd accepted from uuid={}".format(uuid))
    cmd = _parse_light_command(raw)
    if cmd is None:
        _light_bad_count += 1
        if (_light_bad_count % 10) == 1:
            _log("light cmd invalid count={}".format(_light_bad_count))
        return False
    _queue_light_command(cmd)
    return True


def poll_light_command():
    if len(_light_queue) == 0:
        return None
    return _light_queue.pop(0)


def light_status():
    return {
        "pending": len(_light_queue),
        "last": _light_last,
        "rx_count": _light_rx_count,
        "bad_count": _light_bad_count,
    }


def is_connected():
    return _started and _connected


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

    return "{},{},{},{},{},{},{}".format(
        FRAME_HEAD,
        FRAME_VERSION,
        bpm,
        spd,
        satellites,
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
        _handle_light_value(evt)


def start(step_limit=0, probe=False):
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
        if _diag_after_step(1, step_limit, probe):
            return True

        try:
            _ble.set_dataformat(BLE.DATAFMT_STRING)
            _log("dataformat=string")
        except Exception as exc:
            _log("set_dataformat skipped:", exc)
        if _diag_after_step(2, step_limit, probe):
            return True

        _configure_pairing()
        if _diag_after_step(3, step_limit, probe):
            return True
        _ble.start(DEVICE_NAME)
        if _diag_after_step(4, step_limit, probe):
            return True

        try:
            _log("addr", _ble.get_addr())
        except:
            pass
        if _diag_after_step(5, step_limit, probe):
            return True

        _ble.add_service(SERV_ID, SVC_UUID, True)
        if _diag_after_step(6, step_limit, probe):
            return True
        _ble.add_character(SERV_ID, CHAR_TELEM_ID, BLE.PROP_READ | BLE.PROP_NOTIFY, TELEM_UUID)
        if _diag_after_step(7, step_limit, probe):
            return True
        _set_read_value(TELEM_BOOT_FRAME)
        if _diag_after_step(8, step_limit, probe):
            return True
        _ble.add_character(SERV_ID, CHAR_LIGHT_ID, BLE.PROP_READ | BLE.PROP_WRITE, LIGHT_UUID)
        if _diag_after_step(9, step_limit, probe):
            return True
        _set_light_value(LIGHT_CMD_EMPTY_VALUE)
        if _diag_after_step(10, step_limit, probe):
            return True
        _ble.add_descriptor(
            SERV_ID,
            CHAR_TELEM_ID,
            BLE.PERM_READ | BLE.PERM_WRITE,
            CCCD_UUID,
            "0100",
        )
        if _diag_after_step(11, step_limit, probe):
            return True
        _ble.advertise()
        _started = True
        if _diag_after_step(12, step_limit, probe):
            return True
        _log("advertising name={} service=0x{:04x} char=0x{:04x}".format(
            DEVICE_NAME, SVC_UUID, TELEM_UUID
        ))
        _log("light rx char=0x{:04x} value_len={}".format(LIGHT_UUID, LIGHT_CMD_VALUE_LEN))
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
    global _connected, _notify_enabled, _last_send_ms, _tx_count, _last_wait_log_ms, _last_notify_ms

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

    # quectel.BLE.notify(short_uuid, byte_len, raw_string) — signature verified
    # by live discovery 2026-06-13 (char_id -> -6, missing len -> "value is
    # empty", hex value -> -5). This is the correct, minimal implementation.
    # NOTE: actual delivery to the central is gated by the central enabling the
    # CCCD; with the flaky Realtek host adapter the subscribe often does not take
    # (notify stays -5) even though the PC reports success. It DID stream live
    # frames in a good connection, and should be reliable from a phone/nRF
    # Connect. Do NOT latch off: retry every tick; the readable value (read
    # fallback) was already refreshed above.
    if utime.ticks_diff(now, _last_notify_ms) < NOTIFY_INTERVAL_MS:
        return True
    _last_notify_ms = now
    try:
        _ble.notify(TELEM_UUID, len(frame), frame)
        _tx_count += 1
        if (_tx_count % 10) == 1:
            _log("notify tx#{} {}".format(_tx_count, frame.strip()))
        return True
    except Exception as exc:
        if utime.ticks_diff(now, _last_wait_log_ms) >= 5000:
            _last_wait_log_ms = now
            _log("notify pending (central CCCD not active?); err:", exc)
        return True


def stop():
    global _ble, _started, _connected, _notify_enabled, _light_queue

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
    _light_queue = []
    _log("stopped")
