"""定时器、PWM 和蜂鸣器示例。"""

import config
from lib.kit.io_tests import TimerProbe, PwmOutput, Buzzer
from lib.kit.compat import sleep_ms

ok, detail = TimerProbe().run()
print("[TIMER] ok={} {}".format(ok, detail))

if config.PWM_OUTPUT_PIN:
    pwm = PwmOutput(
        config.PWM_OUTPUT_PIN, 1000, 50,
        timer_id=config.PWM_TIMER_ID,
        timer_channel=config.PWM_TIMER_CHANNEL,
    )
    try:
        mode = pwm.start()
        print("[PWM] started mode={} pin={}".format(mode, config.PWM_OUTPUT_PIN))
        sleep_ms(1500)
    finally:
        pwm.stop()
else:
    print("[PWM] skipped: set PWM_OUTPUT_PIN in config.py")

if config.BUZZER_PIN:
    mode = Buzzer(config.BUZZER_PIN, config.BUZZER_ACTIVE).beep(500)
    print("[BUZZER] beep mode={}".format(mode))
else:
    print("[BUZZER] skipped: set BUZZER_PIN according to the official sample")
