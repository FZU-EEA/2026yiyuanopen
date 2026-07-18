# main.py — E54-24LD12D 毫米波雷达 ESP32 桥:读雷达 + 换算走廊坐标(米) + netprov(App蓝牙配网)自动连 114
# ------------------------------------------------------------
# 雷达 --UART--> ESP32(本文件) --WiFi--> 云端中继 broker 114.66.31.212
#   topic: radar/<ID>/frame   payload: $M,x1,y1,v1,x2,y2,v2,x3,y3,v3 (米/m·s⁻¹)
# 板子后端订阅 radar/+/frame 做稳定ID+渲染。print 保留供串口调试。
# 配网: 首次开机没配过 WiFi -> 开 BLE 等 App 配网(netprov);配过 -> 自动连。broker/凭据由 netprov 内置(114)。
# 烧录: 本 main.py + 同目录 netprov.py 一起放进 ESP32。
# 接线: 雷达 5V->5V/VIN, GND->GND, TXD->GPIO16, RXD->GPIO17
# ------------------------------------------------------------
import time, struct, ubinascii, machine, netprov
from machine import UART

DEVICE_ID   = ubinascii.hexlify(machine.unique_id()).decode().upper()[-6:]
TOPIC       = "radar/%s/frame" % DEVICE_ID
CLIENT_ID   = "Radar-%s" % DEVICE_ID

# ---- 雷达 UART2 ----
radar = UART(2, baudrate=256000, bits=8, parity=None, stop=1,
             tx=17, rx=16, rxbuf=4096, timeout=0)
time.sleep_ms(200)
# 进入多目标检测模式(手册5.2.2, 掉电不保存, 每次上电发一次)
radar.write(bytes([0xFD, 0xFC, 0xFB, 0xFA, 0x02, 0x00, 0x90, 0x00, 0x04, 0x03, 0x02, 0x01]))
time.sleep_ms(150)
radar.read()                          # 丢弃 ACK

def dec(r):
    return (r - 0x8000) if (r & 0x8000) else -r

def fmt(b8):
    x, y, sp, dr = struct.unpack('<HHHH', b8)
    if x == 0 and y == 0 and sp == 0:
        return '0,0,0'                # 该目标不存在
    return '%.2f,%.2f,%.2f' % (dec(x) / 1000.0, dec(y) / 1000.0, dec(sp) / 100.0)

# ---- MQTT via netprov(broker/凭据内置=114 云端中继)----
mqtt = None
def mqtt_connect():
    global mqtt
    mqtt = netprov.connect_mqtt(CLIENT_ID)
    if mqtt:
        print("MQTT connected -> 114, topic", TOPIC)
    return mqtt is not None

# ---- 主循环 ----
print("Radar bridge", DEVICE_ID, "-> topic", TOPIC)
netprov.ensure_wifi(name=CLIENT_ID)   # 没配过→开 BLE 等 App 配网;配过→自动连 WiFi
mqtt_connect()

buf = b''
last_net = time.ticks_ms()
while True:
    n = radar.any()
    if n:
        buf += radar.read(n)
    else:
        time.sleep_ms(5)
    # 解析所有完整帧
    while True:
        i = buf.find(b'\xaa\xff\x03\x00')
        if i < 0 or len(buf) < i + 30:
            break
        if buf[i+28:i+30] == b'\x55\xcc':
            f = buf[i+4:i+28]; buf = buf[i+30:]
            line = '$M,' + ','.join(fmt(f[k*8:k*8+8]) for k in range(3))
            print(line)                                   # 串口调试保留
            if mqtt:
                try:
                    mqtt.publish(TOPIC, line)             # 发云端中继
                except Exception as e:
                    print("pub err:", e); mqtt = None
        else:
            buf = buf[i+1:]
    if len(buf) > 4096:
        buf = buf[-64:]
    # 每 3s 检查网络/MQTT, 断了重连(WiFi 由 netprov 自愈)
    now = time.ticks_ms()
    if time.ticks_diff(now, last_net) > 3000:
        last_net = now
        if not netprov.wifi_ok():
            netprov.wifi_kick(); mqtt = None
        if mqtt is None and netprov.wifi_ok():
            mqtt_connect()
