# 全点亮流动幻彩自检 —— 验证接线/供电/数据/灯序。
# 跑法(不写盘,直接在设备上执行,Ctrl-C 停):
#   mpremote connect COM71 run tools/rainbow_test.py
import machine
import neopixel
import time

PIN   = 2        # 信号脚 GPIO2=D1(与 config.LED_PIN 一致);换脚改这里
N     = 180      # 灯珠数;台架只接了几颗就改小
LEVEL = 80       # 亮度上限 0..255(3.3V 供电别拉满,控电流/发热)


def wheel(pos):
    """0..255 → 彩虹 RGB"""
    pos &= 255
    if pos < 85:
        return (pos * 3, 255 - pos * 3, 0)
    if pos < 170:
        pos -= 85
        return (255 - pos * 3, 0, pos * 3)
    pos -= 170
    return (0, pos * 3, 255 - pos * 3)


def scale(c, lv):
    return (c[0] * lv // 255, c[1] * lv // 255, c[2] * lv // 255)


np = neopixel.NeoPixel(machine.Pin(PIN), N)
print("rainbow on GPIO%d, %d px, level %d  (Ctrl-C 停)" % (PIN, N, LEVEL))

j = 0
while True:
    for i in range(N):
        np[i] = scale(wheel((i * 256 // N + j) & 255), LEVEL)
    np.write()
    j = (j + 2) & 255
    time.sleep_ms(20)
