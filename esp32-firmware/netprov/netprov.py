# netprov.py — 可插拔网络模块:BLE 手机配网 + 连 WiFi + 自动连 114 云端 MQTT
# =====================================================================
# 目的:把"连 WiFi + 连 MQTT"从每个固件里抽出来,做成一个模块,几行就能插进
#       现有 MQTT 固件。WiFi 凭据不再写死——第一次没凭据时自动开 BLE,等安卓 App
#       (蓝牙配网)把 SSID/密码写进来,存到 flash,以后开机直接连。
#
# 用法(替换固件里原来的 wifi_connect()/mqtt_connect()):
#   import netprov
#   netprov.ensure_wifi(name="Radar-%s" % DEV)     # 有存的凭据就连;没有就开 BLE 等 App 配网
#   mqtt = netprov.connect_mqtt("Radar-%s" % DEV)  # 连 114 云端中继,返回已连接的 MQTTClient(失败=None)
#   ...主循环里正常 mqtt.publish(...)...
#   # 断线自愈(放在你 3s 定时里):
#   if not netprov.wifi_ok():   netprov.ensure_wifi(name=...); mqtt=None
#   if mqtt is None and netprov.wifi_ok(): mqtt = netprov.connect_mqtt(...)
#
# 蓝牙配网协议(App 端按此实现,和安卓 App 的直连配网一致):
#   广播名 = 传入的 name;服务/特征 UUID 见下 _UUID_*。
#   写特征(CREDS):App 写 UTF-8  "ssid\npassword"(第一个换行分隔)。
#   通知特征(STATUS):设备回文本  WAIT / CONNECTING / OK <ip> / FAIL:<原因>。
# =====================================================================
import network, time, json, os

CFG_FILE   = "netcfg.json"                 # flash 上存 WiFi 凭据
MQTT_BROKER = "114.66.31.212"              # ★自动连接的 114 云端中继(公网)
MQTT_PORT   = 1883
MQTT_USER   = b"dslamp"
MQTT_PASS   = b"Relay-DsLamp-2026"

# 出厂兜底(可选):没存凭据、也没人 BLE 配网时先试这个;设 None 关闭
WIFI_FALLBACK = None                       # 例:("AX6600_2.4G", "neko114514")

# BLE 配网 UUID(和安卓 App EspProvBle 对齐)
_UUID_SVC    = "6e401100-b5a3-f393-e0a9-e50e24dcca9e"
_UUID_CREDS  = "6e401101-b5a3-f393-e0a9-e50e24dcca9e"   # WRITE:  ssid\npassword
_UUID_STATUS = "6e401102-b5a3-f393-e0a9-e50e24dcca9e"   # NOTIFY: 状态文本

_wlan = network.WLAN(network.STA_IF)


# ---------------- 凭据存取 ----------------
def _load():
    try:
        with open(CFG_FILE) as f:
            d = json.load(f)
        return d.get("ssid"), d.get("pass")
    except Exception:
        return None, None


def _save(ssid, pw):
    try:
        with open(CFG_FILE, "w") as f:
            json.dump({"ssid": ssid, "pass": pw}, f)
        return True
    except Exception as e:
        print("[netprov] save cfg err:", e)
        return False


def clear():
    """忘记已存的 WiFi(下次开机会重新进 BLE 配网)。"""
    try:
        os.remove(CFG_FILE)
    except Exception:
        pass


# ---------------- WiFi ----------------
def wifi_ok():
    return _wlan.isconnected()


def _wifi_try(ssid, pw, secs=12):
    _wlan.active(True)
    if _wlan.isconnected():
        return True
    print("[netprov] WiFi 连接:", ssid)
    try:
        _wlan.connect(ssid, pw)
    except Exception as e:
        print("[netprov] connect err:", e)
    for _ in range(secs * 4):
        if _wlan.isconnected():
            print("[netprov] WiFi OK:", _wlan.ifconfig()[0])
            return True
        time.sleep_ms(250)
    return False


def ensure_wifi(name="esp-prov", ble_timeout=0):
    """确保 WiFi 连上:先试已存凭据 / 兜底,连不上就开 BLE 等手机配网。
    ble_timeout=0 表示一直等到配网成功;>0 秒则超时返回 False。"""
    ssid, pw = _load()
    if ssid and _wifi_try(ssid, pw):
        return True
    if WIFI_FALLBACK and _wifi_try(WIFI_FALLBACK[0], WIFI_FALLBACK[1]):
        _save(*WIFI_FALLBACK)
        return True
    # 进入 BLE 配网
    t0 = time.ticks_ms()
    while True:
        creds = _ble_provision(name, once_secs=20)      # 阻塞等一次写入(最多 20s 一轮)
        if creds:
            ssid, pw = creds
            if _wifi_try(ssid, pw):
                _save(ssid, pw)
                _ble_status("OK " + _wlan.ifconfig()[0])
                time.sleep_ms(400)                       # 让通知发出去
                _ble_stop()
                return True
            _ble_status("FAIL:wifi")
        if ble_timeout and time.ticks_diff(time.ticks_ms(), t0) > ble_timeout * 1000:
            _ble_stop()
            return False


# ---------------- MQTT(自动连 114) ----------------
def connect_mqtt(client_id, keepalive=60):
    from umqtt.simple import MQTTClient
    try:
        c = MQTTClient(client_id=client_id, server=MQTT_BROKER, port=MQTT_PORT,
                       user=MQTT_USER, password=MQTT_PASS, keepalive=keepalive)
        c.connect()
        print("[netprov] MQTT 已连 ->", MQTT_BROKER)
        return c
    except Exception as e:
        print("[netprov] mqtt err:", e)
        return None


# ---------------- BLE 配网(GATT 外设) ----------------
_ble = None
_creds_handle = None
_status_handle = None
_got = None            # 收到的 (ssid, pass)
_connected = False


def _ble_status(text):
    global _ble, _status_handle, _connected
    if _ble and _status_handle is not None:
        try:
            _ble.gatts_write(_status_handle, text.encode())
            if _connected:
                _ble.gatts_notify(0, _status_handle)
        except Exception:
            pass


def _ble_stop():
    global _ble
    if _ble:
        try:
            _ble.gap_advertise(None)
            _ble.active(False)
        except Exception:
            pass
        _ble = None


def _adv_payload(name):
    p = bytearray(b"\x02\x01\x06")                       # flags: LE general discoverable
    nb = name.encode()
    p += bytes((len(nb) + 1, 0x09)) + nb                 # complete local name
    return p


def _ble_provision(name, once_secs=20):
    """开 BLE 广播,等 App 写入一次凭据;返回 (ssid,pass) 或超时 None。"""
    global _ble, _creds_handle, _status_handle, _got, _connected
    import bluetooth
    from micropython import const
    _IRQ_CONNECT = const(1); _IRQ_DISCONNECT = const(2); _IRQ_WRITE = const(3)
    _F_READ = const(0x0002); _F_WRITE = const(0x0008); _F_NOTIFY = const(0x0010)

    _got = None; _connected = False
    if _ble is None:
        _ble = bluetooth.BLE()
        _ble.active(True)

        def _irq(event, data):
            global _got, _connected
            if event == _IRQ_CONNECT:
                _connected = True
            elif event == _IRQ_DISCONNECT:
                _connected = False
                try: _ble.gap_advertise(100000, _adv_payload(name))   # 断开后继续广播
                except Exception: pass
            elif event == _IRQ_WRITE:
                _, attr = data
                if attr == _creds_handle:
                    try:
                        raw = _ble.gatts_read(_creds_handle).decode()
                        if "\n" in raw:
                            s, p = raw.split("\n", 1)
                            _got = (s.strip(), p.strip("\r\n"))
                    except Exception as e:
                        print("[netprov] parse creds err:", e)

        _ble.irq(_irq)
        SVC = (bluetooth.UUID(_UUID_SVC), (
            (bluetooth.UUID(_UUID_CREDS),  _F_WRITE),
            (bluetooth.UUID(_UUID_STATUS), _F_READ | _F_NOTIFY),
        ))
        ((_creds_handle, _status_handle),) = _ble.gatts_register_services((SVC,))
    print("[netprov] BLE 配网广播中,名称:", name, "— 等手机 App 写 WiFi 凭据")
    _ble.gap_advertise(100000, _adv_payload(name))
    _ble_status("WAIT")

    t0 = time.ticks_ms()
    while True:
        if _got:
            _ble_status("CONNECTING")
            g = _got; _got = None
            return g
        if time.ticks_diff(time.ticks_ms(), t0) > once_secs * 1000:
            return None
        time.sleep_ms(100)
