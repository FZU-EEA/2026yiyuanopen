from machine import Pin, I2C
from neopixel import NeoPixel
import time
import math
import struct

# ============================================================
# MPU6050 水平转动 (Yaw) 控制 WS2812 灯条位置
# + 猛烈冲击检测 -> 全部红色闪烁 5 秒
# 芯片面朝上水平放置，绕竖直轴旋转
# ============================================================

# ----- 硬件配置 -----
NUM_LEDS = 10
WS2812_PIN = 1   # D0 = GPIO1
I2C_SDA = 5      # D4 = GPIO5
I2C_SCL = 6      # D5 = GPIO6
MPU6050_ADDR = 0x68

# ----- 初始化 WS2812 -----
np = NeoPixel(Pin(WS2812_PIN, Pin.OUT), NUM_LEDS)

# ----- 初始化 I2C -----
i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)

# ----- 颜色配置 -----
YELLOW = (180, 120, 0)
RED = (255, 0, 0)

# ----- 冲击检测阈值 -----
# 加速度合力超过此值视为猛烈冲击 (单位: g)
# 正常静止 = 1g，轻拍 ≈ 2-3g，猛烈冲击 > 4g
IMPACT_THRESHOLD = 3.0
IMPACT_DURATION_MS = 5000  # 红色闪烁持续时间 (毫秒)
IMPACT_FLASH_MS = 150      # 闪烁间隔 (毫秒)

def apply_brightness(color, factor):
    factor = max(0.0, min(1.0, factor))
    return (
        int(color[0] * factor),
        int(color[1] * factor),
        int(color[2] * factor),
    )

# ============================================================
# MPU6050 驱动
# ============================================================

def mpu_init():
    """初始化 MPU6050"""
    # 唤醒
    i2c.writeto_mem(MPU6050_ADDR, 0x6B, b'\x00')
    time.sleep_ms(100)
    # 陀螺仪量程 ±250°/s (灵敏度 131 LSB/°/s)
    i2c.writeto_mem(MPU6050_ADDR, 0x1B, b'\x00')
    # 加速度计量程 ±4g (灵敏度 8192 LSB/g)
    i2c.writeto_mem(MPU6050_ADDR, 0x1C, b'\x08')
    # 低通滤波器 ~20Hz
    i2c.writeto_mem(MPU6050_ADDR, 0x1A, b'\x04')

def mpu_read_gyro_z():
    """读取陀螺仪 Z 轴，返回角速度 (°/s)"""
    data = i2c.readfrom_mem(MPU6050_ADDR, 0x47, 2)
    gz_raw = struct.unpack('>h', data)[0]
    return gz_raw / 131.0

def mpu_read_accel():
    """读取加速度计 XYZ，返回 (ax, ay, az) 单位 g"""
    data = i2c.readfrom_mem(MPU6050_ADDR, 0x3B, 6)
    ax, ay, az = struct.unpack('>hhh', data)
    # ±4g 量程，灵敏度 8192 LSB/g
    return ax / 8192.0, ay / 8192.0, az / 8192.0

def accel_magnitude(ax, ay, az):
    """计算加速度合力 (g)"""
    return math.sqrt(ax * ax + ay * ay + az * az)

def calibrate_gyro(samples=200):
    """静止状态下校准陀螺仪零偏"""
    print("校准中... 请保持 MPU6050 静止")
    total = 0.0
    for _ in range(samples):
        total += mpu_read_gyro_z()
        time.sleep_ms(5)
    offset = total / samples
    print("校准完成, Z轴零偏: {:.2f} °/s".format(offset))
    return offset

# ============================================================
# LED 显示逻辑
# ============================================================

def clear():
    for i in range(NUM_LEDS):
        np[i] = (0, 0, 0)

def show_position(pos):
    """在指定位置点亮两颗黄色 LED，带光晕"""
    clear()
    pos = max(0.0, min(NUM_LEDS - 1.0, pos))

    left = int(pos)
    right = left + 1
    frac = pos - left

    if 0 <= left < NUM_LEDS:
        np[left] = apply_brightness(YELLOW, 1.0 - frac * 0.5)
    if 0 <= right < NUM_LEDS:
        np[right] = apply_brightness(YELLOW, 0.5 + frac * 0.5)
    if left - 1 >= 0:
        np[left - 1] = apply_brightness(YELLOW, 0.15 * (1.0 - frac))
    if right + 1 < NUM_LEDS:
        np[right + 1] = apply_brightness(YELLOW, 0.15 * frac)

    np.write()

def show_red_flash():
    """全部红色闪烁 5 秒"""
    print("冲击检测! 红色警报!")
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
    # 闪烁结束后熄灭
    clear()
    np.write()

def angle_to_position(angle):
    """Yaw 角度映射到 LED 位置, 0° -> 居中 (4.5)"""
    angle = max(-90.0, min(90.0, angle))
    pos = (angle + 90.0) / 180.0 * 9.0
    return pos

# ============================================================
# 主程序
# ============================================================

print("初始化 MPU6050...")
mpu_init()

# 验证连接
devices = i2c.scan()
if MPU6050_ADDR in devices:
    print("MPU6050 已连接 (0x{:02X})".format(MPU6050_ADDR))
else:
    print("未检测到 MPU6050! 检查接线。找到的设备:", [hex(d) for d in devices])

# 校准陀螺仪零偏
gz_offset = calibrate_gyro()

print("运行中: 水平转动控制灯条 / 冲击触发红色警报")

# ----- 状态变量 -----
yaw_angle = 0.0
SMOOTH = 0.3
smooth_pos = 4.5
DEAD_ZONE = 1.5
DRIFT_DECAY = 0.998

last_time = time.ticks_us()

while True:
    try:
        # --- 冲击检测 ---
        ax, ay, az = mpu_read_accel()
        mag = accel_magnitude(ax, ay, az)

        if mag > IMPACT_THRESHOLD:
            show_red_flash()
            # 闪烁结束后重置状态，重新开始
            yaw_angle = 0.0
            smooth_pos = 4.5
            last_time = time.ticks_us()
            continue

        # --- Yaw 旋转检测 ---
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

        target_pos = angle_to_position(yaw_angle)
        smooth_pos = smooth_pos + SMOOTH * (target_pos - smooth_pos)

        show_position(smooth_pos)
        time.sleep_ms(20)

    except OSError:
        time.sleep_ms(10)
