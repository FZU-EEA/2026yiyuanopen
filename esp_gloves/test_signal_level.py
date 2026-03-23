from machine import Pin
import time

# 压敏电阻数字信号输入 - D1 (GPIO2)
# 先用 PULL_DOWN 测试，如果结果反了换成 PULL_UP
sig = Pin(2, Pin.IN, Pin.PULL_UP)

while True:
    print("状态:", sig.value())
    time.sleep(0.5)
