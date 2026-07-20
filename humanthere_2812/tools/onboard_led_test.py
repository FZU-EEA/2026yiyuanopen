# 板载 RGB LED 自检 —— 不接任何外部线,验证 MicroPython + neopixel 栈是否 OK。
# ESP32-S3-DevKitC-1 (N16R8) 板载 WS2812 在 GPIO48;个别老板子是 GPIO38。
# 跑法: mpremote connect COM71 run tools/onboard_led_test.py
import machine
import neopixel
import time

PIN = 48        # 板载灯脚;若不亮试 38
np = neopixel.NeoPixel(machine.Pin(PIN), 1)
print("onboard LED on GPIO%d — 应看到 红→绿→蓝 循环" % PIN)
for _ in range(8):
    for c in ((60, 0, 0), (0, 60, 0), (0, 0, 60)):
        np[0] = c
        np.write()
        time.sleep_ms(400)
np[0] = (0, 0, 0)
np.write()
print("done")
