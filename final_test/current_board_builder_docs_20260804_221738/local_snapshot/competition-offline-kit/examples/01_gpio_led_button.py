"""GPIO、LED 和按键事件示例。"""

import config
from lib.kit.compat import ticks_ms, sleep_ms
from lib.kit.buttons import PRESS, SHORT, LONG, REPEAT
from lib.kit.leds import LedBank
from lib.kit.runtime import CompetitionRuntime

leds = LedBank(config.LED_PINS)
runtime = CompetitionRuntime(config)
buttons = runtime.init_buttons()

def log(name, event):
    print("[BUTTON][{}][{}]".format(name, event))
    if event in (SHORT, LONG, REPEAT) and leds.names():
        leds.cycle(100)

if buttons:
    for button in ("user", "up", "down", "left", "right", "center"):
        for event in (PRESS, SHORT, LONG, REPEAT):
            buttons.on(button, event, log)

print("Press NUCLEO USER or LCD navigation keys. Ctrl+C to stop.")
while True:
    if buttons:
        buttons.poll(ticks_ms())
    sleep_ms(20)

