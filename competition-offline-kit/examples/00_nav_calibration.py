"""LCD Shield 五向键 ADC 校准。

上传 starter/lib、starter/config.py 后运行。依次按上/下/左/右/确认，
记录串口输出的 raw_u16 区间并回填 config.py 的 NAV_THRESHOLDS。
"""

import config
import machine
from lib.kit.compat import sleep_ms

adc = machine.ADC(machine.Pin(config.NAV_ADC_PIN))
print("[NAV_CAL] pin={}".format(config.NAV_ADC_PIN))
print("[NAV_CAL] release_min={}".format(config.NAV_RELEASE_MIN))
print("[NAV_CAL] Press each key and watch raw_u16 values. Ctrl+C to stop.")

while True:
    print("[NAV_CAL] raw_u16={}".format(adc.read_u16()))
    sleep_ms(200)

