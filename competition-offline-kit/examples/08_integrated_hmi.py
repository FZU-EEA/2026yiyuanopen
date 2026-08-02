"""综合人机交互示例。"""

import config
from lib.kit.compat import ticks_ms, sleep_ms
from lib.kit.menu import Menu
from lib.kit.runtime import CompetitionRuntime

runtime = CompetitionRuntime(config).init_all()

def show_sensors():
    snap = runtime.snapshot()
    print("[MENU][SENSORS]", snap)
    return snap

def cycle_leds():
    if runtime.leds:
        runtime.leds.cycle(150)
        return "cycled"
    return "unavailable"

def show_errors():
    print("[MENU][ERRORS]", runtime.errors)
    return runtime.errors

runtime.reporter.passed("INTEGRATED_BOOT", "UP/DOWN select, CENTER run")
if runtime.display and runtime.buttons:
    menu = Menu(runtime.display, (
        ("Sensors", show_sensors),
        ("LED cycle", cycle_leds),
        ("Errors", show_errors),
    ))
    menu.bind(runtime.buttons)
    while True:
        runtime.buttons.poll(ticks_ms())
        sleep_ms(20)
else:
    runtime.run_snapshot_loop(30)
    runtime.reporter.summary()
