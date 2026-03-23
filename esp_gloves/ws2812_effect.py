from machine import Pin
from neopixel import NeoPixel
import time

# ============================================================
# WS2812 黄色流光动效
# 信号线: GPIO12 (标准 ESP32-S3)
# LED 数量: 10
# 效果: 黄色光点从头到尾依次点亮，循环往复
# ============================================================

NUM_LEDS = 10
PIN_NUM = 12  # D0 = GPIO1

np = NeoPixel(Pin(PIN_NUM, Pin.OUT), NUM_LEDS)

# 黄色基础色 (R, G, B)
# WS2812 全亮太刺眼，这里用适中亮度
YELLOW = (180, 120, 0)

# 流光尾巴的亮度衰减系数（越小尾巴越暗）
TRAIL = [1.0, 0.5, 0.25, 0.1]

def clear():
    for i in range(NUM_LEDS):
        np[i] = (0, 0, 0)

def apply_brightness(color, factor):
    return (
        int(color[0] * factor),
        int(color[1] * factor),
        int(color[2] * factor),
    )

def sweep():
    """黄色光点从第0颗扫到第9颗，带渐隐拖尾"""
    for pos in range(NUM_LEDS):
        clear()
        # 画拖尾 + 头部
        for t, factor in enumerate(TRAIL):
            idx = pos - t
            if 0 <= idx < NUM_LEDS:
                np[idx] = apply_brightness(YELLOW, factor)
        np.write()
        time.sleep_ms(80)

    # 扫到末尾后，让尾巴也渐渐消失
    for fade_step in range(1, len(TRAIL)):
        clear()
        for t in range(fade_step, len(TRAIL)):
            idx = NUM_LEDS - 1 - (t - fade_step)
            if 0 <= idx < NUM_LEDS:
                np[idx] = apply_brightness(YELLOW, TRAIL[t])
        np.write()
        time.sleep_ms(80)

    # 全灭短暂停顿后重新开始
    clear()
    np.write()
    time.sleep_ms(120)

# 主循环
while True:
    sweep()
