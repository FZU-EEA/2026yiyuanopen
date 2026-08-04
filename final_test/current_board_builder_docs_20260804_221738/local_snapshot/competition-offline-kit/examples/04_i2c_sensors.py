"""I2C 扫描、温湿度和三轴传感器示例。"""

import config
from lib.kit.sensors import I2CBus, ClimateSensor, MotionSensor
from lib.kit.compat import sleep_ms

bus = I2CBus(config.I2C_ID, config.I2C_FREQ)
print("[I2C] scan=", [hex(x) for x in bus.scan()])

climate = ClimateSensor(bus.bus)
motion = MotionSensor(bus.bus)

while True:
    print("[AHT20]", climate.read())
    print("[LIS2DH12]", motion.read())
    sleep_ms(1000)

