# main.py — E54-24LD12D: 解析目标, 在ESP32上换算为"走廊二维坐标(米)"发给电脑
# ------------------------------------------------------------
# 安装: 传感器贴墙、位于走廊一侧【中点】=坐标原点。
#   X = 沿走廊方向(=雷达横向x, 传感器左右为 ±), 单位 m
#   Y = 离墙距离  (=雷达法线y, 朝走廊内为正),   单位 m
#   V = 速度(靠近雷达为负),                     单位 m/s
# 输出(每帧一行, 115200):
#   $M,x1,y1,v1,x2,y2,v2,x3,y3,v3    (均保留2位小数; 某目标不存在则其 x,y,v = 0,0,0)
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
radar.read()          # 丢弃ACK

def dec(r):
    # 手册编码: 最高位=符号(1正/0负), 低15位=绝对值
    return (r - 0x8000) if (r & 0x8000) else -r

def fmt(b8):
    x, y, sp, dr = struct.unpack('<HHHH', b8)
    if x == 0 and y == 0 and sp == 0:
        return '0,0,0'                       # 该目标不存在
    # 雷达原始 x(横向)/y(法线) 即为走廊(沿走廊/离墙)坐标, 传感器为原点; 换算成米
    return '%.2f,%.2f,%.2f' % (dec(x) / 1000.0, dec(y) / 1000.0, dec(sp) / 100.0)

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
            print('$M,' + ','.join(fmt(f[k*8:k*8+8]) for k in range(3)))
        else:
            buf = buf[i+1:]
    if len(buf) > 4096:
        buf = buf[-64:]
