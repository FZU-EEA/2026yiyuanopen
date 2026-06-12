"""
Death Stranding Table Lamp - XIAO ESP32-C6 / MicroPython
- Always-on BLE GATT service (provisioning + control)
- Concurrent Wi-Fi + MQTT (when provisioned)
- 5 strips x 16 WS2812 on D0/D1/D2/D3/D4
"""
import time, json, ubinascii, machine, network, gc, os
from machine import Pin
import neopixel
import bluetooth
from micropython import const

# ============= USER CONFIG =============
# Per-strip LED counts, left -> right (strips wired to D0/D1/D2/D3/D4).
STRIP_LENS = (16, 16, 14, 16, 16)
PINS = (0, 1, 2, 21, 22)              # XIAO ESP32-C6: D0 D1 D2 D3 D4
DEFAULT_BRIGHTNESS = 0.3
LED_ORDER = "GRB"                      # standard WS2812(B) byte order

MQTT_BROKER = "192.168.3.193"          # WSL2 Mosquitto broker on the LAN
MQTT_PORT = 1883
MQTT_SOCK_TIMEOUT = 5                   # s — bound the MQTT connect/IO so an
                                       # unreachable broker can't wedge the main
                                       # loop in a blocking C call (that wedge is
                                       # what stops Ctrl-C landing → "serial
                                       # locked out on power-up").
WDT_TIMEOUT_MS = 20000                  # hardware watchdog window (auto-reboot)

# Default Wi-Fi network. Used when no wifi.json has been provisioned
# over BLE, so the lamp joins the network straight after flashing.
DEFAULT_WIFI_SSID = "watermelon_2.4G"
DEFAULT_WIFI_PASSWORD = "watermelon"

WIFI_FILE = "wifi.json"
WIFI_TIMEOUT = 20
WIFI_RETRY = 15
MQTT_RETRY = 10
FRAME_MS = 30
# =======================================

mac = ubinascii.hexlify(machine.unique_id()).decode().upper()
SUFFIX = mac[-6:]
DEVICE_NAME = "DSLamp-" + SUFFIX
TOPIC_CMD = "lamp/" + SUFFIX + "/cmd"
TOPIC_STATE = "lamp/" + SUFFIX + "/state"
print("===", DEVICE_NAME, "===")
print("MQTT cmd  :", TOPIC_CMD)
print("MQTT state:", TOPIC_STATE)

_ORDER_MAP = {
    "RGB": (0, 1, 2, 3), "GRB": (1, 0, 2, 3), "BGR": (2, 1, 0, 3),
    "GBR": (1, 2, 0, 3), "BRG": (2, 0, 1, 3), "RBG": (0, 2, 1, 3),
}
neopixel.NeoPixel.ORDER = _ORDER_MAP[LED_ORDER]
strips = [neopixel.NeoPixel(Pin(p), n) for p, n in zip(PINS, STRIP_LENS)]
boot_btn = Pin(9, Pin.IN, Pin.PULL_UP)

# XIAO ESP32-C6 RF antenna switch — route RF to the onboard ceramic
# antenna. Out of reset the RF switch is undefined, leaving Wi-Fi weak
# and association flaky/timeout-prone; this is the documented Seeed fix.
try:
    Pin(3, Pin.OUT).value(0)      # enable the RF switch control
    time.sleep_ms(100)
    Pin(14, Pin.OUT).value(0)     # 0 = onboard antenna, 1 = external U.FL
    print("antenna: onboard")
except Exception as _e:
    print("antenna init:", _e)

NUM_STRIPS = len(STRIP_LENS)

def _new_strip_state():
    return {
        "power": False,
        "color": [135, 206, 235],
        "brightness": DEFAULT_BRIGHTNESS,
        "effect": "static",
        "_step": 0,
    }

# Per-strip control state, index 0 = leftmost strip (D0).
lamp_strips = [_new_strip_state() for _ in range(NUM_STRIPS)]
# Global (non-per-strip) connectivity state.
lamp = {
    "wifi": False,
    "mqtt": False,
}
pending = {}
ble = None
ble_conn = None
H_CMD = None
H_STATE = None
mqtt_client = None

# ============= LED =============
def _scale(rgb, b):
    return (int(rgb[0]*b), int(rgb[1]*b), int(rgb[2]*b))

def fill_all(color):
    for s in strips:
        for i in range(len(s)):
            s[i] = color
        s.write()

def fill_strip(s, color):
    for i in range(len(s)):
        s[i] = color
    s.write()

def wheel(pos, b=1.0):
    pos &= 255
    if pos < 85:
        rgb = (255 - pos*3, pos*3, 0)
    elif pos < 170:
        pos -= 85
        rgb = (0, 255 - pos*3, pos*3)
    else:
        pos -= 170
        rgb = (pos*3, 0, 255 - pos*3)
    return _scale(rgb, b)

def render():
    for idx in range(NUM_STRIPS):
        st = lamp_strips[idx]
        s = strips[idx]
        if not st["power"] or st["effect"] == "off":
            fill_strip(s, (0, 0, 0))
            continue
        eff = st["effect"]
        b = st["brightness"]
        step = st["_step"]
        if eff == "static":
            fill_strip(s, _scale(st["color"], b))
        elif eff == "rainbow_cycle":
            fill_strip(s, wheel(step, b))
            st["_step"] = (step + 2) & 255
        elif eff == "rainbow_chase":
            n = len(s)
            for i in range(n):
                s[i] = wheel((i*256//n + step) & 255, b)
            s.write()
            st["_step"] = (step + 4) & 255
        elif eff == "breath":
            f = abs((step % 200) - 100) / 100.0
            fill_strip(s, _scale(st["color"], b * f))
            st["_step"] = (step + 3) % 200
        else:
            fill_strip(s, _scale(st["color"], b))

# ============= Wi-Fi =============
def load_wifi():
    try:
        with open(WIFI_FILE) as f:
            return json.load(f)
    except:
        # No BLE-provisioned creds — fall back to the compiled-in
        # default network so the lamp connects right after flashing.
        if DEFAULT_WIFI_SSID:
            return {"ssid": DEFAULT_WIFI_SSID,
                    "password": DEFAULT_WIFI_PASSWORD}
        return None

def save_wifi(ssid, password):
    with open(WIFI_FILE, "w") as f:
        json.dump({"ssid": ssid, "password": password}, f)

def clear_wifi():
    try:
        os.remove(WIFI_FILE)
    except OSError:
        pass

_WIFI_IDLE, _WIFI_CONNECTING, _WIFI_CONNECTED = 0, 1, 2
wifi_state = _WIFI_IDLE
wifi_t0 = 0  # last state change tick

def wifi_tick():
    """Non-blocking Wi-Fi state machine; call from main loop."""
    global wifi_state, wifi_t0
    wlan = network.WLAN(network.STA_IF)
    now = time.ticks_ms()

    if wifi_state == _WIFI_CONNECTING:
        if wlan.isconnected():
            wifi_state = _WIFI_CONNECTED
            wifi_t0 = now
            lamp["wifi"] = True
            print("Wi-Fi:", wlan.ifconfig())
            push_state()
        elif time.ticks_diff(now, wifi_t0) > WIFI_TIMEOUT * 1000:
            print("Wi-Fi timeout")
            try: wlan.disconnect()
            except: pass
            wifi_state = _WIFI_IDLE
            wifi_t0 = now
        return

    if wifi_state == _WIFI_CONNECTED:
        if not wlan.isconnected():
            print("Wi-Fi lost")
            wifi_state = _WIFI_IDLE
            wifi_t0 = now
            lamp["wifi"] = False
            push_state()
        return

    # _WIFI_IDLE
    if time.ticks_diff(now, wifi_t0) < WIFI_RETRY * 1000:
        return
    creds = load_wifi()
    if not creds or not creds.get("ssid"):
        wifi_t0 = now
        return
    try:
        wlan.active(True)
        # Disable Wi-Fi power-save — the default power-save mode makes
        # association on the ESP32-C6 flaky/timeout-prone, especially
        # with BLE advertising sharing the 2.4 GHz radio.
        try:
            wlan.config(pm=0)
        except Exception:
            pass
        print("Wi-Fi connecting:", creds["ssid"])
        wlan.connect(creds["ssid"], creds.get("password", ""))
        wifi_state = _WIFI_CONNECTING
        wifi_t0 = now
    except OSError as e:
        print("wlan.connect err:", e)
        wifi_t0 = now

def wifi_drop():
    """Force disconnect (used after Wi-Fi creds change)."""
    global wifi_state, wifi_t0
    wlan = network.WLAN(network.STA_IF)
    try:
        if wlan.isconnected():
            wlan.disconnect()
    except:
        pass
    lamp["wifi"] = False
    wifi_state = _WIFI_IDLE
    wifi_t0 = 0  # allow immediate retry on next tick

# ============= Command handler =============
def state_payload():
    s0 = lamp_strips[0]
    any_on = False
    strips_arr = []
    for st in lamp_strips:
        if st["power"]:
            any_on = True
        strips_arr.append({
            "power": st["power"],
            "color": st["color"],
            "brightness": st["brightness"],
            "effect": st["effect"],
        })
    return json.dumps({
        "online": True,
        "name": DEVICE_NAME,
        # Top-level summary kept for backward compatibility:
        # power = OR of all strips; color/brightness/effect = strip 0.
        "power": any_on,
        "color": s0["color"],
        "brightness": s0["brightness"],
        "effect": s0["effect"],
        "wifi": lamp["wifi"],
        "mqtt": lamp["mqtt"],
        "strips": strips_arr,
    })

def push_state():
    payload = state_payload().encode()
    if ble and H_STATE is not None:
        try:
            ble.gatts_write(H_STATE, payload)
            if ble_conn is not None:
                ble.gatts_notify(ble_conn, H_STATE)
        except Exception as e:
            print("ble notify:", e)
    if mqtt_client and lamp["mqtt"]:
        try:
            mqtt_client.publish(TOPIC_STATE.encode(), payload, retain=True)
        except Exception as e:
            print("mqtt pub:", e)
            lamp["mqtt"] = False

def _apply_strip_cmd(st, cmd):
    if "power" in cmd:
        st["power"] = bool(cmd["power"])
    if "color" in cmd:
        c = cmd["color"]
        if isinstance(c, list) and len(c) == 3:
            st["color"] = [int(c[0]) & 255, int(c[1]) & 255, int(c[2]) & 255]
    if "brightness" in cmd:
        try:
            st["brightness"] = max(0.0, min(1.0, float(cmd["brightness"])))
        except:
            pass
    if "effect" in cmd:
        st["effect"] = str(cmd["effect"])
        st["_step"] = 0
        if st["effect"] != "off" and not st["power"]:
            st["power"] = True

def handle_cmd(cmd, source):
    print("[%s]" % source, cmd)
    # Maintenance fields stay global — ignore "strip" for them.
    if "wifi" in cmd and isinstance(cmd["wifi"], dict):
        pending["wifi"] = cmd["wifi"]
    if cmd.get("clear_wifi"):
        pending["clear_wifi"] = True
    if cmd.get("reboot"):
        pending["reboot"] = True
    # Control fields: optional "strip" (0..NUM_STRIPS-1) targets one strip,
    # otherwise the command applies to all strips (backward compatible).
    targets = lamp_strips
    if "strip" in cmd:
        try:
            n = int(cmd["strip"])
        except:
            n = -1
        if 0 <= n < NUM_STRIPS:
            targets = [lamp_strips[n]]
    for st in targets:
        _apply_strip_cmd(st, cmd)
    push_state()

# ============= BLE =============
_IRQ_CONNECT = const(1)
_IRQ_DISCONNECT = const(2)
_IRQ_WRITE = const(3)
_IRQ_MTU = const(21)

_FLAG_READ = const(0x0002)
_FLAG_WRITE_NR = const(0x0004)
_FLAG_WRITE = const(0x0008)
_FLAG_NOTIFY = const(0x0010)

SVC_UUID = bluetooth.UUID("4f4f4d43-4c41-4d50-0001-000000000000")
CMD_UUID = bluetooth.UUID("4f4f4d43-4c41-4d50-0001-000000000001")
STATE_UUID = bluetooth.UUID("4f4f4d43-4c41-4d50-0001-000000000002")

def adv_payload():
    p = bytearray()
    p += bytes([2, 0x01, 0x06])              # flags: LE general discoverable
    nb = DEVICE_NAME.encode()
    p += bytes([len(nb) + 1, 0x09]) + nb     # complete local name
    return p

def scan_resp():
    p = bytearray()
    u = bytes(SVC_UUID)
    p += bytes([len(u) + 1, 0x07]) + u       # complete 128-bit UUID list
    return p

def ble_irq(event, data):
    global ble_conn
    if event == _IRQ_CONNECT:
        ch, _, _ = data
        ble_conn = ch
        print("BLE central connected")
        push_state()
    elif event == _IRQ_DISCONNECT:
        ble_conn = None
        print("BLE central disconnected, re-advertising")
        try:
            ble.gap_advertise(100_000, adv_data=adv_payload(), resp_data=scan_resp())
        except Exception as e:
            print("re-adv:", e)
    elif event == _IRQ_WRITE:
        _, vh = data
        if vh == H_CMD:
            try:
                raw = ble.gatts_read(vh)
                cmd = json.loads(raw)
                handle_cmd(cmd, "ble")
            except Exception as e:
                print("ble parse:", e)
    elif event == _IRQ_MTU:
        _, mtu = data
        print("MTU =", mtu)

def setup_ble():
    global ble, H_CMD, H_STATE
    ble = bluetooth.BLE()
    ble.active(True)
    try:
        ble.config(gap_name=DEVICE_NAME, mtu=247)
    except:
        ble.config(gap_name=DEVICE_NAME)
    ble.irq(ble_irq)
    services = (
        (SVC_UUID, (
            (CMD_UUID, _FLAG_WRITE | _FLAG_WRITE_NR),
            (STATE_UUID, _FLAG_READ | _FLAG_NOTIFY),
        )),
    )
    ((H_CMD, H_STATE),) = ble.gatts_register_services(services)
    ble.gatts_set_buffer(H_CMD, 512, False)
    ble.gatts_set_buffer(H_STATE, 256, False)
    ble.gatts_write(H_STATE, state_payload().encode())
    ble.gap_advertise(100_000, adv_data=adv_payload(), resp_data=scan_resp())
    print("BLE advertising:", DEVICE_NAME)

# ============= MQTT =============
def _tcp_reachable(host, port, tout):
    """Bounded TCP probe. The stock umqtt.simple has no socket_timeout, so its
    connect() can block ~25 s on an unreachable broker — longer than the WDT
    window, which would turn 'broker down' into a reboot loop. Probing with our
    own socket (settimeout) first means the blocking connect only ever runs
    against a host that is already answering."""
    import socket
    try:
        ai = socket.getaddrinfo(host, port)[0][-1]
    except OSError:
        return False
    s = socket.socket()
    s.settimeout(tout)
    try:
        s.connect(ai)
        return True
    except OSError:
        return False
    finally:
        s.close()

def setup_mqtt():
    global mqtt_client
    from umqtt.simple import MQTTClient
    if not _tcp_reachable(MQTT_BROKER, MQTT_PORT, MQTT_SOCK_TIMEOUT):
        raise OSError("broker %s:%d unreachable (tcp probe)" % (MQTT_BROKER, MQTT_PORT))
    def cb(_topic, msg):
        try:
            handle_cmd(json.loads(msg), "mqtt")
        except Exception as e:
            print("mqtt parse:", e)
    try:
        cli = MQTTClient(client_id=DEVICE_NAME, server=MQTT_BROKER,
                         port=MQTT_PORT, keepalive=60,
                         socket_timeout=MQTT_SOCK_TIMEOUT)
    except TypeError:
        # Older umqtt.simple without socket_timeout: connect may block until
        # the OS TCP timeout, but the early WDT still backstops a long wedge.
        cli = MQTTClient(client_id=DEVICE_NAME, server=MQTT_BROKER,
                         port=MQTT_PORT, keepalive=60)
    cli.set_callback(cb)
    cli.set_last_will(TOPIC_STATE.encode(),
                      json.dumps({"online": False, "name": DEVICE_NAME}).encode(),
                      retain=True, qos=0)
    cli.connect()
    cli.subscribe(TOPIC_CMD.encode())
    mqtt_client = cli
    lamp["mqtt"] = True
    print("MQTT connected, sub:", TOPIC_CMD)
    push_state()

# ============= Main =============
def process_pending():
    global mqtt_client
    if "wifi" in pending:
        creds = pending.pop("wifi")
        ssid = creds.get("ssid", "").strip()
        if ssid:
            save_wifi(ssid, creds.get("password", ""))
            print("Wi-Fi creds saved:", ssid)
            if mqtt_client:
                try: mqtt_client.disconnect()
                except: pass
                mqtt_client = None
            lamp["mqtt"] = False
            wifi_drop()
            push_state()
    if pending.pop("clear_wifi", False):
        clear_wifi()
        if mqtt_client:
            try: mqtt_client.disconnect()
            except: pass
            mqtt_client = None
        lamp["mqtt"] = False
        wifi_drop()
        print("Wi-Fi cleared")
        push_state()
    if pending.pop("reboot", False):
        push_state()
        time.sleep(1)
        machine.reset()

def boot_button_held():
    if boot_btn.value() != 0:
        return False
    held = 0
    for _ in range(20):
        if boot_btn.value() == 0:
            held += 1
        time.sleep_ms(50)
    return held > 15

def main():
    # Hardware watchdog FIRST — armed before BLE/network setup so a wedge
    # anywhere downstream auto-reboots within WDT_TIMEOUT_MS and frees the
    # serial/REPL, instead of locking the board out ("can't get in on
    # power-up"). The blocking MQTT connect is now bounded (socket_timeout),
    # so the window leaves ample margin for every normal step. Guarded so the
    # firmware still runs on a build without machine.WDT.
    # NOTE: on ESP32 a WDT cannot be stopped once armed — every path below
    # must stay either fast or watchdog-fed.
    try:
        wdt = machine.WDT(timeout=WDT_TIMEOUT_MS)
    except Exception as e:
        wdt = None
        print("WDT unavailable:", e)

    if boot_button_held():
        print("BOOT held → clearing Wi-Fi")
        clear_wifi()

    setup_ble()

    last_mqtt = 0
    last_frame = 0

    while True:
        if wdt:
            wdt.feed()
        now = time.ticks_ms()

        process_pending()
        wifi_tick()

        if lamp["wifi"] and not lamp["mqtt"]:
            if time.ticks_diff(now, last_mqtt) > MQTT_RETRY * 1000:
                last_mqtt = now
                if wdt:
                    wdt.feed()  # full WDT budget for probe (5s) + connect
                try:
                    setup_mqtt()
                except Exception as e:
                    print("mqtt setup:", e)

        if lamp["mqtt"] and mqtt_client:
            try:
                mqtt_client.check_msg()
            except Exception as e:
                print("mqtt poll:", e)
                lamp["mqtt"] = False
                try: mqtt_client.disconnect()
                except: pass

        if time.ticks_diff(now, last_frame) > FRAME_MS:
            last_frame = now
            try:
                render()
            except Exception as e:
                print("render:", e)

        time.sleep_ms(5)
        gc.collect()

try:
    main()
except KeyboardInterrupt:
    fill_all((0, 0, 0))
    print("stopped")
except Exception as e:
    print("FATAL:", e)
    time.sleep(5)
    machine.reset()
