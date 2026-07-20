import machine
import neopixel
import time

# ================= 配置参数 =================
PIN_NUM = 8       # 灯带连接的引脚
NUM_LEDS = 100    # 灯珠总数
BRIGHTNESS = 0.2  # 亮度控制:0.0 到 1.0

pin = machine.Pin(PIN_NUM, machine.Pin.OUT)
np = neopixel.NeoPixel(pin, NUM_LEDS)


def get_wheel_color(pos, brightness=0.2):
    pos = pos % 256
    if pos < 85:
        r, g, b = 255 - pos * 3, pos * 3, 0
    elif pos < 170:
        pos -= 85
        r, g, b = 0, 255 - pos * 3, pos * 3
    else:
        pos -= 170
        r, g, b = pos * 3, 0, 255 - pos * 3
    return (int(r * brightness), int(g * brightness), int(b * brightness))


print("100颗 WS2812 幻彩流水灯开始运行(mpremote run 方式,约8秒自动停)...")

offset = 0
for _ in range(400):   # 约 400*20ms = 8s 后自动停,替代 while True 方便测试
    for i in range(NUM_LEDS):
        np[i] = get_wheel_color((i * 5 + offset) % 256, BRIGHTNESS)
    np.write()
    offset = (offset + 2) % 256
    time.sleep_ms(20)

np.fill((0, 0, 0))
np.write()
print("test done")
