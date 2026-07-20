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
# A7Z 遥测走 KEY:value\n 格式, 白名单要含 字母/冒号/分号/换行, 否则被 _sanitize_frame 过滤掉
FRAME_ALLOWED_CHARS = "0123456789,.-:;\nABCDEFGHIJKLMNOPQRSTUVWXYZ"
READ_VALUE_MAX_LEN = 48
MAX_NOTIFY_PAYLOAD = 20       # notify 上限"地板"(MTU 未协商=默认23时=min(特征值长度,20)); 运行时按协商 MTU 自适应
WANT_MTU = 247                # 请求协商的 ATT MTU(客服称支持); 协商成功后 notify 上限=min(特征值长度, MTU-3, 安全帽)
NOTIFY_SAFE_MAX = 40          # 实测安全帽: 这颗模组 >~40B notify 不稳(50+ FAIL, 64/65 假成功), 封到 40
SEND_INTERVAL_MS = 500        # 每个 notify(单键轮换)间隔; 5 键约 2.5s 一轮
NOTIFY_INTERVAL_MS = 1000     # (旧参数, 新单键轮换模型不再用)
READ_FALLBACK_MS = 5000      # 订阅生效时 READ 值只作兜底降频写(省 AT); 未订阅则每秒写供轮询
# notify 重新启用: QBTGATSNOD 裸字符串带 \n 会被 AT 解析截断(CME ERROR 4);
# 模组底层 notify 值本是字节/hex, 故改用 hex 编码发送(\n->0a, AT 安全), 与 READ 的 QBTGATSCV 一致.
NOTIFY_ATTEMPT_ENABLED = True
NOTIFY_HEX_ENABLED = True     # notify 值用 hex 编码(需模组支持 hex dataformat; 上电自动探测)
NOTIFY_PROBE = False          # 诊断开关(已定位: MTU247协商OK, 但可靠上限~40B, 故设安全帽 NOTIFY_SAFE_MAX)
READ_UPDATE_ENABLED = False   # 连接态 READ 快照写入: 关(读值连接态本就不刷新, 且 18B 写入会干扰 notify 长度上限)
LIGHT_RX_ENABLED = True
LIGHT_CMD_HEAD = "210"
LIGHT_CMD_TAIL = "211"
LIGHT_CMD_ALLOWED_CHARS = "0123456789,"
# 6段空帧(15B): 属性长度=此值长度. 若用5段"210,0,0,0,211"(13B), A7Z 下发的
# 6段取消帧 210,H,L,R,C,211(15B) 会因 15>13 被 GATT 层弹 ATT 0x0D(Invalid
# Attribute Value Length), 根本进不了 _handle_light_value. 撑到15B才收得下取消位.
LIGHT_CMD_EMPTY_FRAME = "210,0,0,0,0,211"
LIGHT_CMD_VALUE_LEN = len(LIGHT_CMD_EMPTY_FRAME)
LIGHT_CMD_EMPTY_VALUE = LIGHT_CMD_EMPTY_FRAME
LIGHT_CMD_QUEUE_MAX = 4
# 58字节: 撑大特征值长度, 让 notify 上限能随大 MTU 一起抬高(全键一帧 ~55B, 留余量)
TELEM_BOOT_FRAME = "HR:000;SPD:000;SAT:00;A:00.00000;O:000.0000;WARN:0;PAD:00\n"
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
_notify_hex = False          # True=notify 值走 hex 编码(上电探测到 hex dataformat 时置位)
_notify_limit = MAX_NOTIFY_PAYLOAD   # 运行时 notify 单帧上限; EVT_MTU 后 = min(len(boot), MTU-3)
_notify_probe_done = False   # 诊断探测是否已跑(一次性)
_assume_subscribed = False   # 不假装已订阅: 未收到真实 CCCD(0x2902) 写前不发 notify,
                             # 让 send() 每 500ms 刷新 READ 值供 A7Z poll-read(可靠通道);
                             # 真订阅时 EVT_DESCDATA 会把 _notify_enabled 置 True, notify 再上.
_last_send_ms = 0
_last_notify_ms = 0
_last_read_ms = 0            # 上次写 READ 值时刻(订阅时降频用)
_last_wait_log_ms = 0
_tx_count = 0
# A7Z 单键轮换发送状态
_TX_KEYS = ("HR", "SPD", "SAT", "A", "O", "WARN")   # 轮换顺序; A=纬度 O=经度; WARN=碰撞预警(仅=1时发)
_rot_idx = 0
_cur_hr = 0
_cur_spd = 0
_cur_sat = 0
_cur_lat = 0.0
_cur_lon = 0.0
_cur_warn = 0        # 碰撞预警位: 1=main.py 处于 crash_pending(15s窗口), 轮换发 WARN:1\n 给 A7Z
_light_queue = []
_light_last = None
_light_rx_count = 0
_light_bad_count = 0
_last_light_cancel = 0   # 碰撞预警取消位(锁存): 灯控帧第4位=1 时置1, 由 main 在15s窗口读取并清除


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

    cancel = "0"
    # Primary protocol: 210,HEAD,LEFT,RIGHT,211
    if len(parts) == 5:
        head = parts[1]
        left = parts[2]
        right = parts[3]
    # 带碰撞取消位: 210,HEAD,LEFT,RIGHT,CANCEL,211  (CANCEL=1 在15s预警窗口内取消拨号/短信)
    elif len(parts) == 6:
        head = parts[1]
        left = parts[2]
        right = parts[3]
        cancel = parts[4]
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
    if cancel not in ("0", "1"):
        cancel = "0"
    return {
        "head": int(head),
        "left": int(left),
        "right": int(right),
        "cancel": int(cancel),
    }


def _queue_light_command(cmd):
    global _light_last, _light_rx_count, _last_light_cancel
    _light_rx_count += 1
    cmd["seq"] = _light_rx_count
    if int(cmd.get("cancel", 0)):
        _last_light_cancel = 1   # 锁存取消位, 直到 main 读取并清除, 避免被后续帧覆盖漏掉
    _light_queue.append(cmd)
    while len(_light_queue) > LIGHT_CMD_QUEUE_MAX:
        del _light_queue[0]
    _light_last = cmd
    _log("light cmd seq={} head={} left={} right={} cancel={}".format(
        cmd["seq"], cmd["head"], cmd["left"], cmd["right"], cmd.get("cancel", 0)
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


def get_crash_cancel():
    # 碰撞预警取消位(锁存): 1=收到过取消. main 在15s窗口内轮询.
    return _last_light_cancel


def clear_crash_cancel():
    global _last_light_cancel
    _last_light_cancel = 0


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


def _has_fix():
    return _cur_sat >= 4 and _cur_lat != 0.0 and _cur_lon != 0.0


def _fmt_frag(key):
    # 单键片段 "KEY:value"(不含 \n); 无内容返回 None(跳过). 供贪心装帧用 ; 拼接.
    if key == "HR":
        return "HR:{}".format(_cur_hr)
    if key == "SPD":
        return "SPD:{}".format(_cur_spd)
    if key == "SAT":
        return "SAT:{}".format(_cur_sat)
    if key == "A":
        if not _has_fix():
            return None
        s = "A:{:.5f}".format(_cur_lat)
        if len(s) + 1 > _notify_limit:                # 负纬超限时砍一位小数(+1=\n)
            s = "A:{:.4f}".format(_cur_lat)
        return s
    if key == "O":
        if not _has_fix():
            return None
        s = "O:{:.4f}".format(_cur_lon)
        if len(s) + 1 > _notify_limit:                # 负经超限时砍一位小数
            s = "O:{:.3f}".format(_cur_lon)
        return s
    if key == "WARN":
        return "WARN:1" if _cur_warn else None        # crash_pending 时告知 A7Z
    return None


def _next_rotation_frame():
    # 贪心装帧: 从 _rot_idx 起, 把连续可发的片段用 ; 拼进一帧(总长含 \n <= _notify_limit, 随 MTU 自适应),
    # 至少装一个. MTU 未协商时上限 20(核心 3 键一帧); 协商到大 MTU 后可全键一帧. 每次 send() 发一帧(1 条 notify).
    global _rot_idx
    n = len(_TX_KEYS)
    line = ""
    tried = 0
    while tried < n:
        key = _TX_KEYS[_rot_idx % n]
        frag = _fmt_frag(key)
        if frag is None:
            _rot_idx = (_rot_idx + 1) % n
            tried += 1
            continue
        cand = (line + ";" + frag) if line else frag
        if len(cand) + 1 <= _notify_limit:            # +1 = 结尾 \n
            line = cand
            _rot_idx = (_rot_idx + 1) % n
            tried += 1
        elif line:
            break                                     # 帧满, 发已装的; 该键下帧再发
        else:
            line = cand[:_notify_limit - 1]           # 单片段就超限(理论不会): 截断保底
            _rot_idx = (_rot_idx + 1) % n
            break
    return (line + "\n") if line else None


def _full_snapshot_line():
    # 多键快照(供 READ poll-read 一次拿全, 不受 11B 限制).
    parts = ["HR:{}".format(_cur_hr), "SPD:{}".format(_cur_spd), "SAT:{}".format(_cur_sat)]
    if _has_fix():
        parts.append("A:{:.5f}".format(_cur_lat))
        parts.append("O:{:.4f}".format(_cur_lon))
    return ";".join(parts) + "\n"


def _mark_connected(reason):
    global _connected
    if not _connected:
        _connected = True
        _log("connected inferred by", reason)


def _ble_cb(evt):
    global _connected, _notify_enabled, _notify_probe_done, _notify_limit

    event = evt.get("event")

    if event == BLE.EVT_CONNECTED:
        _connected = True
        _notify_enabled = _assume_subscribed
        _log("connected", evt, "notify_assumed" if _notify_enabled else "")

    elif event == BLE.EVT_DISCONNECTED:
        _connected = False
        _notify_enabled = False
        _notify_probe_done = False   # 每次连接重跑探测
        _notify_limit = MAX_NOTIFY_PAYLOAD   # 退回地板, 下次连接按新 MTU 重算
        _log("disconnected", evt)

    elif event == BLE.EVT_MTU:
        _mark_connected("mtu")
        m = evt.get("mtu")
        try:
            m = int(m)
            lim = m - 3                       # ATT notify 头部 3 字节
            bl = len(TELEM_BOOT_FRAME)         # 特征值长度也限制 notify
            if lim > bl:
                lim = bl
            if lim > NOTIFY_SAFE_MAX:          # 实测安全帽(>~40B 不稳/假成功)
                lim = NOTIFY_SAFE_MAX
            if lim < MAX_NOTIFY_PAYLOAD:       # 不低于地板 20
                lim = MAX_NOTIFY_PAYLOAD
            _notify_limit = lim
        except Exception:
            pass
        _log("mtu", m, "notify_limit", _notify_limit)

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


def _select_dataformat():
    # 探测并启用 hex dataformat, 让 notify 值能带 \n(编码成 0a, AT 安全).
    # 打印所有 DATAFMT_* 常量以便从设备日志核实真实常量名.
    global _notify_hex
    _notify_hex = False
    fmts = []
    try:
        for name in dir(BLE):
            if "DATAFMT" in name:
                try:
                    fmts.append((name, getattr(BLE, name)))
                except Exception:
                    pass
    except Exception:
        pass
    _log("dataformat consts:", fmts)
    hex_fmt = None
    if NOTIFY_HEX_ENABLED:
        for name, val in fmts:
            up = name.upper()
            if "STRING" in up:
                continue
            if "HEX" in up or "BYTE" in up or "RAW" in up:
                hex_fmt = (name, val)
                break
    try:
        if hex_fmt is not None:
            _ble.set_dataformat(hex_fmt[1])
            _notify_hex = True
            _log("dataformat=hex via", hex_fmt[0], "-> notify uses hex")
        else:
            _ble.set_dataformat(BLE.DATAFMT_STRING)
            _log("dataformat=string (no hex const found; notify \\n will fail)")
    except Exception as exc:
        _log("set_dataformat failed:", exc)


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

        _select_dataformat()
        if _diag_after_step(2, step_limit, probe):
            return True

        _configure_pairing()
        if _diag_after_step(3, step_limit, probe):
            return True
        _ble.start(DEVICE_NAME)
        if _diag_after_step(4, step_limit, probe):
            return True

        # 请求大 MTU(客服称支持 247). server 侧尽力发起; 真正协商结果以 EVT_MTU 为准.
        try:
            _ble.exchange_mtu(WANT_MTU)
            _log("exchange_mtu requested", WANT_MTU)
        except Exception as exc:
            _log("exchange_mtu unsupported/failed:", exc)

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


def _run_notify_probe():
    # 诊断: 中心端已订阅时, 依次试 4 种 notify 变体, 打印各自 OK/失败, 定位是 HEX 还是 \n 挂了 notify.
    # 全 hex, 按精确字节长度扫 11~21B, 找 notify 真实上限(受 min(特征值长度, MTU-3) 限)
    _log("=== notify probe start boot_len={} limit={} ===".format(len(TELEM_BOOT_FRAME), _notify_limit))
    for n in (20, 21, 25, 30, 40, 50, 55, 60, 64, 65, 70):
        frame = ("D" * (n - 1)) + "\n"   # 恰好 n 字节(内容随意, 只测长度)
        val = _str_to_hex(frame)
        try:
            _ble.notify(TELEM_UUID, len(frame), val)
            _log("probe len", n, "-> OK")
        except Exception as exc:
            _log("probe len", n, "-> FAIL", exc)
        utime.sleep_ms(400)
    _log("=== notify probe end ===")


def send(hr, speed_kmh, lat, lon, sat, warn=0):
    global _connected, _notify_enabled, _last_send_ms, _tx_count, _last_wait_log_ms, _last_read_ms
    global _cur_hr, _cur_spd, _cur_sat, _cur_lat, _cur_lon, _cur_warn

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
    _last_send_ms = now

    # 缓存最新值(供单键轮换/快照取用)
    _cur_hr = _safe_int(hr, 0)
    _cur_spd = int(_safe_float(speed_kmh, 0.0) + 0.5)
    _cur_sat = _safe_int(sat, 0)
    _cur_lat = _safe_float(lat, 0.0)
    _cur_lon = _safe_float(lon, 0.0)
    _cur_warn = 1 if warn else 0

    # READ 兜底: 默认关闭. 连接态 QBTGATSCV 不刷新已连接中心端的读值, 且写入长度会改动
    # notify 的长度上限(该上限=特征当前值长度). 故连接态不再写值, 保持开机 11B 值 -> notify <=11B 稳过.
    _notify_on = NOTIFY_ATTEMPT_ENABLED and _notify_enabled
    if READ_UPDATE_ENABLED and ((not _notify_on) or utime.ticks_diff(now, _last_read_ms) >= READ_FALLBACK_MS):
        _set_read_value(_full_snapshot_line())
        _last_read_ms = now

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

    # 单键轮换: 每次 send() 发一个 KEY:value\n 帧(<=11B, QBTGATSNOD 硬上限).
    # SEND_INTERVAL_MS 已把节奏限到每键 500ms, 无需再单独 NOTIFY_INTERVAL 门控.
    # quectel.BLE.notify(short_uuid, byte_len, raw_string) 签名于 2026-06-13 实机核实.
    # CCCD 未使能时 notify 可能返回 -5, 不锁死: 每 tick 重试(READ 值上面已刷).
    global _notify_probe_done
    if NOTIFY_PROBE and not _notify_probe_done:
        _notify_probe_done = True
        _run_notify_probe()

    frame = _next_rotation_frame()
    if not frame:
        return True
    # notify 值: hex 模式下编码成 hex(\n->0a, AT 安全); 字节长度仍是原始帧长.
    val = _str_to_hex(frame) if _notify_hex else frame
    try:
        _ble.notify(TELEM_UUID, len(frame), val)
        _tx_count += 1
        if (_tx_count % 10) == 1:
            _log("notify tx#{} hex={} {}".format(_tx_count, _notify_hex, frame.strip()))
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
