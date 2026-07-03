# main.py  —  MicroPython 版 E54-24LD12D 雷达 USB 透传桥 (ESP32-WROOM-32D)
# 用 Thonny 烧录, 另存到设备命名为 main.py, 开机自动运行。
# ------------------------------------------------------------
# 接线:
#   雷达 5V   -> ESP32 5V / VIN
#   雷达 GND  -> ESP32 GND
#   雷达 TXD  -> ESP32 GPIO16  (UART2 rx)   ★接 TXD, 不是 DEBUG/DP/DM
#   雷达 RXD  -> ESP32 GPIO17  (UART2 tx)
#
# 用法: 烧好后关闭 Thonny(释放COM口), 在电脑运行:
#   python radar_monitor.py --port COMx
from machine import UART
import sys
import time

# UART2: tx=GPIO17 -> 雷达RXD,  rx=GPIO16 <- 雷达TXD
radar = UART(2, baudrate=256000, bits=8, parity=None, stop=1,
             tx=17, rx=16, rxbuf=2048, timeout=0)

out = sys.stdout.buffer   # UART0 -> 板载USB芯片 -> 电脑

while True:
    n = radar.any()
    if n:
        out.write(radar.read(n))
    else:
        time.sleep_ms(1)
