# main.py  —  MicroPython 版 E54-24LD12D 雷达 USB 透传桥
# 用 Thonny 烧录到 ESP32-S3 时使用 (文件名保存为 main.py, 开机自动运行)
# --------------------------------------------------------------
# 作用: 把雷达 256000bps UART 数据原样转发到 USB(电脑)。
# 接线(与 C++ 版一致):
#   雷达 VCC -> ESP32 5V
#   雷达 GND -> ESP32 GND
#   雷达 TX  -> ESP32 GPIO18   (本脚本 UART 的 rx)   ★5V供电注意电平
#   雷达 RX  -> ESP32 GPIO17   (本脚本 UART 的 tx)
#
# 使用步骤(Thonny):
#   1. Thonny > 工具 > 选项 > 解释器 > 选 "MicroPython (ESP32)" > 安装/烧录 MicroPython 固件
#      (S3 请选 ESP32-S3 对应固件)
#   2. 把本文件另存到设备, 命名为 main.py
#   3. ★关闭 Thonny(释放 COM 口), 再在电脑运行 radar_monitor.py 读取数据
#      (同一个 COM 口不能被 Thonny 和 Python 脚本同时占用)

from machine import UART
import sys
import time

# UART1: tx=GPIO17 -> 雷达RX,  rx=GPIO18 <- 雷达TX
radar = UART(1, baudrate=256000, bits=8, parity=None, stop=1,
             tx=17, rx=18, rxbuf=2048, timeout=0)

out = sys.stdout.buffer   # USB-CDC(即 REPL 串口)的二进制输出

while True:
    n = radar.any()
    if n:
        out.write(radar.read(n))      # 雷达 -> 电脑
    else:
        time.sleep_ms(1)
