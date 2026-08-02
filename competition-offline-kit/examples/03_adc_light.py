"""ADC 和光敏电阻示例。"""

import config
from lib.kit.sensors import LightSensor
from lib.kit.compat import sleep_ms

sensor = LightSensor(config.LIGHT_ADC_PIN)
print("Cover/uncover the light sensor. Ctrl+C to stop.")
while True:
    data = sensor.read()
    print("[ADC] raw={raw_u16} voltage={voltage:.2f}V percent={percent:.1f}".format(**data))
    sleep_ms(500)

