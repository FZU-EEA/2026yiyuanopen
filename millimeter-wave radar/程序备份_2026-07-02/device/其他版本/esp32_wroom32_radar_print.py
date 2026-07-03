# main.py  —  ESP32-WROOM-32D 上直接解析并打印雷达目标 (MicroPython)
# 用 Thonny 另存到设备命名为 main.py。运行后直接在 Thonny 的 Shell 看结果,
# 不需要电脑端脚本, 也没有波特率/二进制乱码问题。
# ------------------------------------------------------------
# 接线:
#   雷达 5V  -> ESP32 5V/VIN
#   雷达 GND -> ESP32 GND
#   雷达 TXD -> ESP32 GPIO16  (UART2 rx)   ★接 TXD
#   雷达 RXD -> ESP32 GPIO17  (UART2 tx)
from machine import UART
import time, math, struct

radar = UART(2, baudrate=256000, bits=8, parity=None, stop=1,
             tx=17, rx=16, rxbuf=4096, timeout=0)

def dec(r):
    return (r - 0x8000) if (r & 0x8000) else -r

def show(f):
    out = []
    for i in range(3):
        x, y, sp, dr = struct.unpack('<HHHH', f[i*8:i*8+8])
        if x == 0 and y == 0 and sp == 0:
            out.append('T%d:-' % (i+1))
        else:
            X, Y, V = dec(x), dec(y), dec(sp)
            dist = math.sqrt(X*X + Y*Y) / 1000.0
            ang = math.degrees(math.atan2(X, Y))
            out.append('T%d %.2fm %+.1fdeg %+dcm/s' % (i+1, dist, ang, V))
    print('  '.join(out))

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
            show(buf[i+4:i+28]); buf = buf[i+30:]
        else:
            buf = buf[i+1:]
    if len(buf) > 4096:
        buf = buf[-64:]
