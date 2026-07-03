# main.py  —  ESP32-WROOM-32D: 解析雷达帧, 向电脑发送紧凑CSV (MicroPython)
# 用 Thonny 另存到设备命名为 main.py。
# 输出格式(每帧一行, 115200):  $,x1,y1,v1,x2,y2,v2,x3,y3,v3
#   x,y 单位 mm(前向y/横向x, 0,0=该目标不存在), v 单位 cm/s
# 配套电脑端: radar_view.py
# ------------------------------------------------------------
# 接线: 雷达 5V->5V/VIN, GND->GND, TXD->GPIO16, RXD->GPIO17
from machine import UART
import time, struct

radar = UART(2, baudrate=256000, bits=8, parity=None, stop=1,
             tx=17, rx=16, rxbuf=4096, timeout=0)

# 进入多目标检测模式(手册5.2.2, 掉电不保存, 每次上电发一次)
time.sleep_ms(200)
radar.write(bytes([0xFD, 0xFC, 0xFB, 0xFA, 0x02, 0x00, 0x90, 0x00, 0x04, 0x03, 0x02, 0x01]))
time.sleep_ms(150)
radar.read()          # 丢弃ACK, 避免混进数据流

def dec(r):
    return (r - 0x8000) if (r & 0x8000) else -r

buf = b''
while True:
    n = radar.any()
    if n:
        buf += radar.read(n)
    else:
        time.sleep_ms(5)
    while True:
        i = buf.find(b'\xaa\xff\x03\x00')
        if i < 0 or len(buf) < i + 30:
            break
        if buf[i+28:i+30] == b'\x55\xcc':
            f = buf[i+4:i+28]; buf = buf[i+30:]
            vals = []
            for k in range(3):
                x, y, sp, dr = struct.unpack('<HHHH', f[k*8:k*8+8])
                if x == 0 and y == 0 and sp == 0:
                    vals += [0, 0, 0]
                else:
                    vals += [dec(x), dec(y), dec(sp)]
            print('$,' + ','.join(str(v) for v in vals))
        else:
            buf = buf[i+1:]
    if len(buf) > 4096:
        buf = buf[-64:]
