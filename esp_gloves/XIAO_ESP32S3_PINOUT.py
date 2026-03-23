# ============================================================
# XIAO ESP32-S3 引脚索引 (MicroPython)
# Seeed Studio XIAO ESP32-S3 / S3 Sense / S3 Plus
# ============================================================
# 参考来源:
#   https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/
#   https://espboards.dev
#
# 使用方法:
#   from XIAO_ESP32S3_PINOUT import *
#   from machine import Pin, I2C, SPI
#   led = Pin(LED, Pin.OUT)
#   i2c = I2C(0, scl=Pin(SCL), sda=Pin(SDA))
# ============================================================

# ---------------------- 基本引脚映射 ----------------------
# 板载标签 -> ESP32-S3 GPIO 编号
D0  = 1    # GPIO1  | ADC, Touch1
D1  = 2    # GPIO2  | ADC, Touch2
D2  = 3    # GPIO3  | ADC, Touch3         | Sense: SD卡 CS
D3  = 4    # GPIO4  | ADC, Touch4
D4  = 5    # GPIO5  | ADC, Touch5, I2C SDA
D5  = 6    # GPIO6  | ADC, Touch6, I2C SCL
D6  = 43   # GPIO43 | UART TX
D7  = 44   # GPIO44 | UART RX
D8  = 7    # GPIO7  | ADC, Touch7, SPI SCK | Sense: SD卡 SCK
D9  = 8    # GPIO8  | ADC, Touch8, SPI MISO| Sense: SD卡 MISO
D10 = 9    # GPIO9  | ADC, Touch9, SPI MOSI| Sense: SD卡 MOSI

# ---------------------- 模拟输入引脚 ----------------------
# 所有 A0-A5, A8-A10 支持 ADC (0-2500mV)
A0  = 1    # GPIO1
A1  = 2    # GPIO2
A2  = 3    # GPIO3
A3  = 4    # GPIO4
A4  = 5    # GPIO5
A5  = 6    # GPIO6
A8  = 7    # GPIO7
A9  = 8    # GPIO8
A10 = 9    # GPIO9
# 注意: A11(GPIO41) 和 A12(GPIO42) 不支持 ADC 功能

# ---------------------- I2C 默认引脚 ----------------------
SDA = 5    # GPIO5  (D4)
SCL = 6    # GPIO6  (D5)

# ---------------------- SPI 默认引脚 ----------------------
SPI_SCK  = 7   # GPIO7  (D8)
SPI_MISO = 8   # GPIO8  (D9)
SPI_MOSI = 9   # GPIO9  (D10)

# ---------------------- UART 默认引脚 ----------------------
UART_TX = 43   # GPIO43 (D6)
UART_RX = 44   # GPIO44 (D7)

# ---------------------- 板载 LED ----------------------
LED = 21       # GPIO21 | 低电平点亮 (active LOW)

# ---------------------- 触摸引脚 ----------------------
TOUCH1 = 1     # GPIO1  (D0)
TOUCH2 = 2     # GPIO2  (D1)
TOUCH3 = 3     # GPIO3  (D2)
TOUCH4 = 4     # GPIO4  (D3)
TOUCH5 = 5     # GPIO5  (D4)
TOUCH6 = 6     # GPIO6  (D5)
TOUCH7 = 7     # GPIO7  (D8)
TOUCH8 = 8     # GPIO8  (D9)
TOUCH9 = 9     # GPIO9  (D10)

# ---------------------- 电源引脚 ----------------------
# 5V   -> USB VBUS 供电
# 3V3  -> 板载稳压输出, 最大 700mA
# GND  -> 地

# ============================================================
# Sense 版本专用引脚 (摄像头 / 麦克风 / SD卡)
# ============================================================
# 摄像头 (OV3660)
CAM_VSYNC  = 38
CAM_HREF   = 47
CAM_PCLK   = 13
CAM_XCLK   = 10
CAM_SIOD   = 40   # 摄像头 I2C SDA
CAM_SIOC   = 39   # 摄像头 I2C SCL
CAM_D0     = 15
CAM_D1     = 17
CAM_D2     = 18
CAM_D3     = 16
CAM_D4     = 14
CAM_D5     = 12
CAM_D6     = 11
CAM_D7     = 48

# 数字麦克风 (PDM)
MIC_CLK  = 42     # GPIO42
MIC_DATA = 41     # GPIO41

# SD 卡 (SPI 模式)
SD_CS   = 21      # GPIO21
SD_SCK  = 7       # GPIO7  (D8)
SD_MISO = 8       # GPIO8  (D9)
SD_MOSI = 9       # GPIO9  (D10)

# ============================================================
# 安全使用备注
# ============================================================
# 安全 GPIO (可自由使用，无启动冲突):
#   GPIO2, GPIO4, GPIO5, GPIO6, GPIO7, GPIO8, GPIO21
#
# 需谨慎使用的引脚:
#   GPIO0         -> Strapping pin, 影响启动模式
#   GPIO3         -> Strapping pin, JTAG 选择
#   GPIO45, GPIO46 -> Strapping pin, Flash 电压配置
#   GPIO19, GPIO20 -> USB D-/D+, 占用会影响 USB 通信
#
# 所有 D0-D10 均支持 PWM 输出
# ============================================================

# ============================================================
# 快速使用示例
# ============================================================
#
# --- LED 闪烁 ---
# from machine import Pin
# import time
# led = Pin(LED, Pin.OUT)
# led.value(0)  # 点亮 (active LOW)
# led.value(1)  # 熄灭
#
# --- I2C 扫描设备 ---
# from machine import Pin, I2C
# i2c = I2C(0, scl=Pin(SCL), sda=Pin(SDA), freq=400000)
# devices = i2c.scan()
# print("I2C 设备地址:", [hex(d) for d in devices])
#
# --- SPI 通信 ---
# from machine import Pin, SPI
# spi = SPI(1, baudrate=1000000, sck=Pin(SPI_SCK),
#           mosi=Pin(SPI_MOSI), miso=Pin(SPI_MISO))
#
# --- UART 通信 ---
# from machine import UART
# uart = UART(1, baudrate=115200, tx=UART_TX, rx=UART_RX)
# uart.write("Hello\n")
#
# --- ADC 读取模拟值 ---
# from machine import Pin, ADC
# adc = ADC(Pin(A0))
# adc.atten(ADC.ATTN_11DB)  # 满量程 ~2500mV
# value = adc.read()
# print("ADC:", value)
#
# --- 触摸检测 ---
# from machine import TouchPad, Pin
# touch = TouchPad(Pin(TOUCH1))
# print("Touch:", touch.read())
# ============================================================
