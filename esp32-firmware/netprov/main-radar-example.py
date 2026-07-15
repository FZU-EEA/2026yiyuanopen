# main.py 示例 — E54-24LD12D 毫米波雷达桥,用 netprov 模块做 WiFi(BLE配网)+ 114 MQTT
# 对比原 radar-esp32-main.py:删掉了写死的 SSID/PASS + wifi_connect() + mqtt_connect(),
# 换成 netprov 的两行。其余雷达解析/发布逻辑一字不改。
import time, struct, ubinascii, machine
from machine import UART
import netprov                                    # ← 只多这一个 import

DEV       = ubinascii.hexlify(machine.unique_id()).decode().upper()[-6:]
TOPIC     = "radar/%s/frame" % DEV
CLIENT_ID = "Radar-%s" % DEV

# ---- 雷达 UART2(接线不变:TXD->GPIO16, RXD->GPIO17) ----
radar = UART(2, baudrate=256000, bits=8, parity=None, stop=1, tx=17, rx=16, rxbuf=4096, timeout=0)
time.sleep_ms(200)
radar.write(bytes([0xFD,0xFC,0xFB,0xFA,0x02,0x00,0x90,0x00,0x04,0x03,0x02,0x01]))   # 多目标模式
time.sleep_ms(150); radar.read()

def dec(r): return (r - 0x8000) if (r & 0x8000) else -r
def fmt(b8):
    x,y,sp,dr = struct.unpack('<HHHH', b8)
    if x==0 and y==0 and sp==0: return '0,0,0'
    return '%.2f,%.2f,%.2f' % (dec(x)/1000.0, dec(y)/1000.0, dec(sp)/100.0)

# ====== 网络:两行搞定(没配过就自动开 BLE 等手机 App 配网,连上再自动连 114)======
netprov.ensure_wifi(name=CLIENT_ID)               # 广播名 = Radar-XXXX,App 扫这个名配网
mqtt = netprov.connect_mqtt(CLIENT_ID)            # 连 114 云端中继
# ================================================================================

print("Radar bridge", DEV, "-> topic", TOPIC)
buf = b''; last_net = time.ticks_ms()
while True:
    n = radar.any()
    if n: buf += radar.read(n)
    else: time.sleep_ms(5)
    while True:
        i = buf.find(b'\xaa\xff\x03\x00')
        if i < 0 or len(buf) < i + 30: break
        if buf[i+28:i+30] == b'\x55\xcc':
            f = buf[i+4:i+28]; buf = buf[i+30:]
            line = '$M,' + ','.join(fmt(f[k*8:k*8+8]) for k in range(3))
            print(line)
            if mqtt:
                try: mqtt.publish(TOPIC, line)
                except Exception as e: print("pub err:", e); mqtt = None
        else:
            buf = buf[i+1:]
    if len(buf) > 4096: buf = buf[-64:]
    # 断线自愈
    now = time.ticks_ms()
    if time.ticks_diff(now, last_net) > 3000:
        last_net = now
        if not netprov.wifi_ok():
            netprov.ensure_wifi(name=CLIENT_ID); mqtt = None
        if mqtt is None and netprov.wifi_ok():
            mqtt = netprov.connect_mqtt(CLIENT_ID)
