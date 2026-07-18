# main.py — E54-24LD12B 人体存在传感器 XIAO ESP32-S3 桥:读 12B + netprov(App蓝牙配网)自动连 114 云端中继
# ------------------------------------------------------------
# 12B --UART--> XIAO ESP32-S3(本文件) --WiFi--> 云端中继 broker 114.66.31.212
#   topic: presence/<ID>/state
#   payload: {"present":true,"state":3,"mv_cm":400,"mv_e":100,"st_cm":150,"st_e":100}
# 板子后端订阅 presence/+/state。print 保留供串口调试。
# 配网: 首次开机没配过 WiFi -> 开 BLE 等 App 配网(netprov);配过 -> 自动连。broker/凭据由 netprov 内置(114)。
# 烧录: 本 main.py + 同目录 netprov.py 一起放进 XIAO ESP32-S3。
# 接线: 12B 5V->5V, GND->GND, TXD->D2(GPIO3), RXD->D3(GPIO4)
# ------------------------------------------------------------
import time, ubinascii, machine, json, netprov
from machine import UART

DEVICE_ID   = ubinascii.hexlify(machine.unique_id()).decode().upper()[-6:]
TOPIC       = "presence/%s/state" % DEVICE_ID
CLIENT_ID   = "Presence-%s" % DEVICE_ID
PUB_MS      = 200                    # 发布节流: 最快 5Hz(状态变化立即发)

# ---- 12B UART1 (XIAO: tx=D3/GPIO4, rx=D2/GPIO3) ----
uart = UART(1, baudrate=256000, bits=8, parity=None, stop=1,
            tx=4, rx=3, rxbuf=2048, timeout=0)

HEAD = b'\xF4\xF3\xF2\xF1'
TAIL = b'\xF8\xF7\xF6\xF5'
buf = bytearray()

def poll_12b():
    """吸收 UART 数据, 返回最新一帧 dict 或 None(协议同 mmwave_e54.E54_24LD12B)。"""
    global buf
    chunk = uart.read()
    if chunk:
        buf.extend(chunk)
    latest = None
    while True:
        i = buf.find(HEAD)
        if i < 0:
            buf = buf[-3:]
            break
        if i > 0:
            buf = buf[i:]
        if len(buf) < 6:
            break
        length = buf[4] | (buf[5] << 8)
        total = 4 + 2 + length + 4
        if len(buf) < total:
            break
        if bytes(buf[total - 4: total]) != TAIL:
            buf = buf[1:]
            continue
        d = bytes(buf[6: 6 + length])
        buf = buf[total:]
        # 正常模式: 0x02 0xAA state mv_d(2) mv_e st_d(2) st_e 0x55 0x00
        if len(d) >= 11 and d[0] == 0x02 and d[1] == 0xAA:
            latest = {
                'present': d[2] != 0,
                'state':   d[2],
                'mv_cm':   d[3] | (d[4] << 8),
                'mv_e':    d[5],
                'st_cm':   d[6] | (d[7] << 8),
                'st_e':    d[8],
            }
    return latest

# ---- MQTT via netprov(broker/凭据内置=114 云端中继)----
mqtt = None
def mqtt_connect():
    global mqtt
    mqtt = netprov.connect_mqtt(CLIENT_ID)
    if mqtt:
        print("MQTT connected -> 114, topic", TOPIC)
    return mqtt is not None

# ---- 主循环 ----
print("Presence bridge", DEVICE_ID, "-> topic", TOPIC)
netprov.ensure_wifi(name=CLIENT_ID)   # 没配过→开 BLE 等 App 配网;配过→自动连 WiFi
mqtt_connect()

last_pub = 0
last_state = -1
last_net = time.ticks_ms()
while True:
    s = poll_12b()
    now = time.ticks_ms()
    if s is not None:
        # 状态翻转立即发, 否则 5Hz 节流
        if s['state'] != last_state or time.ticks_diff(now, last_pub) >= PUB_MS:
            line = json.dumps(s)
            print(line)                                   # 串口调试保留
            if mqtt:
                try:
                    mqtt.publish(TOPIC, line)
                except Exception as e:
                    print("pub err:", e); mqtt = None
            last_pub = now
            last_state = s['state']
    else:
        time.sleep_ms(10)
    # 每 3s 检查网络/MQTT, 断了重连(WiFi 由 netprov 自愈)
    if time.ticks_diff(now, last_net) > 3000:
        last_net = now
        if not netprov.wifi_ok():
            netprov.wifi_kick(); mqtt = None
        if mqtt is None and netprov.wifi_ok():
            mqtt_connect()
