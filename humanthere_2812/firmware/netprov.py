# netprov.py — sweet_home 设备通用网络模块:BLE 手机配网 + 自动连 114 云端 MQTT
# =====================================================================
# WiFi 凭据不写死:第一次没凭据时自动开 BLE,等安卓 App(设备直连配网)把 SSID/密码
# 写进来,存 flash,以后开机直接连。配合 netmqtt.py 用,几行就把一个本地设备联网。
#
# 直接用法:
#   import netprov
#   netprov.ensure_wifi(name="Door-XXXX")     # 没配过就开 BLE 等 App 配网(阻塞到配好)
#   mqtt = netprov.connect_mqtt("Door-XXXX")   # 连 114 云端中继,返回 MQTTClient(失败=None)
#   # 主循环里断线自愈(非阻塞):
#   if not netprov.wifi_ok(): netprov.wifi_kick()
#
# BLE 配网协议(和安卓 App EspProvBle.kt 对齐):
#   广播名=name;服务 6e401100…;写特征 6e401101…(写 UTF-8 "ssid\npassword");
#   通知特征 6e401102…(设备回 WAIT / CONNECTING / OK <ip> / FAIL:<原因>)。
# =====================================================================
import network, time, json, os

CFG_FILE    = "netcfg.json"                # flash 上存 WiFi 凭据
MQTT_BROKER = "114.66.31.212"              # ★自动连接的 114 云端中继(公网)
MQTT_PORT   = 1883
MQTT_USER   = b"dslamp"
MQTT_PASS   = b"Relay-DsLamp-2026"
WIFI_FALLBACK = None                       # 出厂兜底:例 ("AX6600_2.4G","neko114514");None=关

_UUID_SVC    = "6e401100-b5a3-f393-e0a9-e50e24dcca9e"
_UUID_CREDS  = "6e401101-b5a3-f393-e0a9-e50e24dcca9e"
_UUID_STATUS = "6e401102-b5a3-f393-e0a9-e50e24dcca9e"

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
        print("[netprov] save err:", e); return False

def have_creds():
    return _load()[0] is not None

def clear():
    """忘记 WiFi(下次开机重新 BLE 配网)。"""
    try: os.remove(CFG_FILE)
    except Exception: pass


# ---------------- WiFi ----------------
def wifi_ok():
    return _wlan.isconnected()

def wifi_kick():
    """非阻塞:用已存凭据踢一次连接(连不上不等,下个 tick 再看)。"""
    ssid, pw = _load()
    if not ssid:
        return False
    _wlan.active(True)
    if _wlan.isconnected():
        return True
    try: _wlan.connect(ssid, pw)
    except Exception: pass
    return _wlan.isconnected()

def _wifi_try(ssid, pw, secs=12):
    _wlan.active(True)
    if _wlan.isconnected():
        return True
    print("[netprov] WiFi 连接:", ssid)
    try: _wlan.connect(ssid, pw)
    except Exception as e: print("[netprov] connect err:", e)
    for _ in range(secs * 4):
        if _wlan.isconnected():
            print("[netprov] WiFi OK:", _wlan.ifconfig()[0]); return True
        time.sleep_ms(250)
    return False

def ensure_wifi(name="esp-prov", ble_timeout=0):
    """确保 WiFi:有存的凭据→只试连(连不上返回 False,交给主循环 wifi_kick 重试);
    完全没凭据→开 BLE 配网。★收到凭据后先存 netcfg.json 再重启,靠重启后无 BLE 的
    干净环境连 WiFi(和"电脑手动上传 netcfg.json"完全同一条路),避开 BLE/WiFi 共存连不上。"""
    ssid, pw = _load()
    if ssid:
        return _wifi_try(ssid, pw)
    if WIFI_FALLBACK and _wifi_try(WIFI_FALLBACK[0], WIFI_FALLBACK[1]):
        _save(*WIFI_FALLBACK); return True
    t0 = time.ticks_ms()
    while True:
        creds = _ble_provision(name, once_secs=20)
        if creds:
            ssid, pw = creds
            _save(ssid, pw)                 # ★ 先落盘(= 手动上传 netcfg.json,已验证能连)
            _ble_status("OK")               # 通知 App:已收到并保存,即将重启联网
            time.sleep_ms(700)              # 等 BLE Notify 真正发出去
            import machine
            machine.reset()                 # ★ 重启:无 BLE 干净连 WiFi
        if ble_timeout and time.ticks_diff(time.ticks_ms(), t0) > ble_timeout * 1000:
            _ble_stop(); return False


# ---------------- MQTT(自动连 114) ----------------
def connect_mqtt(client_id, keepalive=60):
    try:
        from umqtt.simple import MQTTClient   # 缺库时也不炸 start(),本地控制照常
        c = MQTTClient(client_id=client_id, server=MQTT_BROKER, port=MQTT_PORT,
                       user=MQTT_USER, password=MQTT_PASS, keepalive=keepalive)
        c.connect()
        print("[netprov] MQTT 已连 ->", MQTT_BROKER)
        return c
    except Exception as e:
        print("[netprov] mqtt err:", e); return None


# ---------------- BLE 配网(GATT 外设) ----------------
_ble = None; _creds_handle = None; _status_handle = None; _got = None; _connected = False
_conn_handle = None

def _ble_status(text):
    global _ble, _status_handle, _connected
    if _ble and _status_handle is not None:
        try:
            _ble.gatts_write(_status_handle, text.encode())
            if _connected and _conn_handle is not None:
                _ble.gatts_notify(_conn_handle, _status_handle)
        except Exception: pass

def _ble_stop():
    global _ble
    if _ble:
        try: _ble.gap_advertise(None); _ble.active(False)
        except Exception: pass
        _ble = None

def _adv_payload(name):
    p = bytearray(b"\x02\x01\x06")
    nb = name.encode()
    p += bytes((len(nb) + 1, 0x09)) + nb
    return p

def _ble_provision(name, once_secs=20):
    global _ble, _creds_handle, _status_handle, _got, _connected
    import bluetooth
    from micropython import const
    _IRQ_CONNECT = const(1); _IRQ_DISCONNECT = const(2); _IRQ_WRITE = const(3)
    _F_READ = const(0x0002); _F_WRITE = const(0x0008); _F_NOTIFY = const(0x0010)
    _got = None; _connected = False
    if _ble is None:
        _ble = bluetooth.BLE(); _ble.active(True)
        def _irq(event, data):
            global _got, _connected, _conn_handle
            if event == _IRQ_CONNECT:
                _conn_handle = data[0]       # 记住连接句柄,Notify 要用
                _connected = True
            elif event == _IRQ_DISCONNECT:
                _connected = False; _conn_handle = None
                try: _ble.gap_advertise(100000, _adv_payload(name))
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
                        print("[netprov] parse err:", e)
        _ble.irq(_irq)
        SVC = (bluetooth.UUID(_UUID_SVC), (
            (bluetooth.UUID(_UUID_CREDS),  _F_WRITE),
            (bluetooth.UUID(_UUID_STATUS), _F_READ | _F_NOTIFY),
        ))
        ((_creds_handle, _status_handle),) = _ble.gatts_register_services((SVC,))
        try:
            _ble.gatts_set_buffer(_creds_handle, 256, True)   # ★ 收长凭据:默认缓冲太小会截断/拒收,开到 256B
        except Exception as e:
            print("[netprov] set_buffer err:", e)
    print("[netprov] BLE 配网广播中,名称:", name, "— 等手机 App 写 WiFi 凭据")
    _ble.gap_advertise(100000, _adv_payload(name)); _ble_status("WAIT")
    t0 = time.ticks_ms()
    while True:
        if _got:
            _ble_status("CONNECTING"); g = _got; _got = None; return g
        if time.ticks_diff(time.ticks_ms(), t0) > once_secs * 1000:
            return None
        time.sleep_ms(100)
