# 板载黄灯闪烁自检(Seeed XIAO ESP32-S3)—— 不接任何外部线,验证 MicroPython 跑起来了。
# 注意:XIAO ESP32-S3 板载不是可寻址 RGB,只有一颗黄色用户 LED 在 GPIO21,且【低电平点亮】。
#   (若换成 ESP32-S3-DevKitC-1,板载 WS2812 在 GPIO48,改用 neopixel 那套。)
# 跑法: mpremote connect COM<口> run tools/onboard_led_test.py
import machine
import time

LED = 21                    # XIAO ESP32-S3 板载黄灯
led = machine.Pin(LED, machine.Pin.OUT)
print("XIAO 板载黄灯(GPIO%d, 低电平亮)闪烁 10 次 — 看到闪 = MicroPython OK" % LED)
for _ in range(10):
    led.value(0)            # 低=亮
    time.sleep_ms(200)
    led.value(1)            # 高=灭
    time.sleep_ms(200)
led.value(1)                # 收尾熄灭
print("done")
