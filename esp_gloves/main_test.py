from machine import Pin
import neopixel

NUM_LEDS = 16
# XIAO ESP32-C6 丝印 D0-D4 对应 GPIO
PINS = (0,1,2,21, 22)        # D0, D1, D2, D3, D4
SKY_BLUE = (200, 2, 200)      # 天蓝色 (R, G, B)

strips = [neopixel.NeoPixel(Pin(p), NUM_LEDS) for p in PINS]

for strip in strips:
    for i in range(NUM_LEDS):
        strip[i] = SKY_BLUE
    strip.write()

print("点亮 5 条 x {} 颗 = {} 颗 LED".format(NUM_LEDS, 5 * NUM_LEDS))