from machine import Pin, I2C
from neopixel import NeoPixel
import time
import math
import struct

# ============================================================
# XIAO ESP32-S3 智能手套综合程序
# 压敏电阻 + 马达 + MPU6050 + WS2812 灯条
# 三种模式: 冲击 > 按压 > 待机(Yaw)
# ============================================================

# ----- 硬件配置 -----
NUM_LEDS = 10
WS2812_PIN = 44    # D7 = GPIO44
I2C_SDA = 5        # D4 = GPIO5
I2C_SCL = 6        # D5 = GPIO6
PRESSURE_PIN = 2   # D1 = GPIO2  压敏电阻
MOTOR_PIN = 1      # D0 = GPIO1  马达
MPU6050_ADDR = 0x68

# ----- 初始化外设 -----
np = NeoPixel(Pin(WS2812_PIN, Pin.OUT), NUM_LEDS)
i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)
pressure = Pin(PRESSURE_PIN, Pin.IN, Pin.PULL_UP)
motor = Pin(MOTOR_PIN, Pin.OUT)
motor.value(0)

# ----- 颜色配置 -----
GREEN = (0, 180, 0)
CYAN = (0, 180, 220)
YELLOW = (180, 120, 0)
RED = (255, 0, 0)

# ----- 冲击检测参数 -----
IMPACT_THRESHOLD = 2.0
IMPACT_DURATION_MS = 3000
IMPACT_FLASH_MS = 100

# ----- Yaw 参数 -----
DEAD_ZONE = 1.5
DRIFT_DECAY = 0.998

# ============================================================
# MPU6050 驱动（复用自 mpu_led.py）
# ============================================================

def mpu_init():
    i2c.writeto_mem(MPU6050_ADDR, 0x6B, b'\x00')
    time.sleep_ms(100)
    i2c.writeto_mem(MPU6050_ADDR, 0x1B, b'\x00')   # ±250°/s
    i2c.writeto_mem(MPU6050_ADDR, 0x1C, b'\x08')   # ±4g
    i2c.writeto_mem(MPU6050_ADDR, 0x1A, b'\x04')   # LPF ~20Hz

def mpu_read_gyro_z():
    data = i2c.readfrom_mem(MPU6050_ADDR, 0x47, 2)
    gz_raw = struct.unpack('>h', data)[0]
    return gz_raw / 131.0

def mpu_read_accel():
    data = i2c.readfrom_mem(MPU6050_ADDR, 0x3B, 6)
    ax, ay, az = struct.unpack('>hhh', data)
    return ax / 8192.0, ay / 8192.0, az / 8192.0

def accel_magnitude(ax, ay, az):
    return math.sqrt(ax * ax + ay * ay + az * az)

def calibrate_gyro(samples=200):
    print("校准中... 请保持静止")
    total = 0.0
    for _ in range(samples):
        total += mpu_read_gyro_z()
        time.sleep_ms(5)
    offset = total / samples
    print("校准完成, Z轴零偏: {:.2f} °/s".format(offset))
    return offset

def apply_brightness(color, factor):
    factor = max(0.0, min(1.0, factor))
    return (
        int(color[0] * factor),
        int(color[1] * factor),
        int(color[2] * factor),
    )

# ============================================================
# LED 显示函数
# ============================================================

def clear():
    for i in range(NUM_LEDS):
        np[i] = (0, 0, 0)

def lerp_color(c1, c2, t):
    """线性插值两个颜色, t=0 返回 c1, t=1 返回 c2"""
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )

def show_impact():
    """冲击模式: 全红闪烁 + 马达震动, 持续 3 秒"""
    print("冲击检测! 红色警报!")
    motor.value(1)
    start = time.ticks_ms()
    on = True
    while time.ticks_diff(time.ticks_ms(), start) < IMPACT_DURATION_MS:
        if on:
            for i in range(NUM_LEDS):
                np[i] = RED
        else:
            for i in range(NUM_LEDS):
                np[i] = (0, 0, 0)
        np.write()
        on = not on
        time.sleep_ms(IMPACT_FLASH_MS)
    motor.value(0)
    clear()
    np.write()

def show_pressure(tick):
    """按压模式: 黄色从 LED0 向 LED9 逐步扩展"""
    # tick 每帧递增, 控制扩展速度
    count = min(tick // 3 + 1, NUM_LEDS)  # 每 3 帧多亮一颗
    clear()
    for i in range(count):
        np[i] = YELLOW
    np.write()

def show_yaw(yaw_angle):
    """待机模式: 绿色居中, Yaw 扩展并渐变为天蓝"""
    clear()
    abs_yaw = min(abs(yaw_angle), 180.0)
    # 扩展比例: 0° -> 0.0, 90° -> 1.0
    expand = abs_yaw / 90.0
    # 总共亮的灯数: 2 (居中) ~ 10 (全亮)
    lit_count = 2 + expand * 8
    half = lit_count / 2.0
    # 中心位置
    center = 4.5
    # 颜色: 绿色 -> 天蓝
    color = lerp_color(GREEN, CYAN, expand)

    for i in range(NUM_LEDS):
        dist = abs(i - center)
        if dist < half:
            # 在亮灯范围内
            if dist > half - 1.0:
                # 边缘渐弱
                brightness = half - dist
                np[i] = apply_brightness(color, brightness)
            else:
                np[i] = color
    np.write()

# ============================================================
# 主程序
# ============================================================

print("初始化 MPU6050...")
mpu_init()

devices = i2c.scan()
if MPU6050_ADDR in devices:
    print("MPU6050 已连接 (0x{:02X})".format(MPU6050_ADDR))
else:
    print("未检测到 MPU6050! 找到:", [hex(d) for d in devices])

gz_offset = calibrate_gyro()

print("运行中: 冲击/按压/Yaw 三模式")

# ----- 状态变量 -----
yaw_angle = 0.0
last_time = time.ticks_us()
press_tick = 0  # 按压持续帧计数

while True:
    try:
        # 1. 读取加速度 -> 冲击检测（最高优先级）
        ax, ay, az = mpu_read_accel()
        mag = accel_magnitude(ax, ay, az)

        if mag > IMPACT_THRESHOLD:
            show_impact()
            # 冲击结束后重置状态
            yaw_angle = 0.0
            press_tick = 0
            last_time = time.ticks_us()
            continue

        # 2. 读取陀螺仪 -> 积分 Yaw
        now = time.ticks_us()
        dt = time.ticks_diff(now, last_time) / 1_000_000.0
        last_time = now
        if dt > 0.1:
            dt = 0.03

        gz = mpu_read_gyro_z() - gz_offset
        if abs(gz) > DEAD_ZONE:
            yaw_angle += gz * dt
        else:
            yaw_angle *= DRIFT_DECAY

        yaw_angle = max(-90.0, min(90.0, yaw_angle))

        # 3. 读取压敏电阻
        if pressure.value() == 0:
            # 按压模式（中优先级）
            show_pressure(press_tick)
            press_tick += 1
        else:
            # 待机模式（低优先级）- Yaw 灯效
            press_tick = 0
            show_yaw(yaw_angle)

        time.sleep_ms(30)

    except OSError:
        time.sleep_ms(10)
