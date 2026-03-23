from machine import Pin, ADC
import time

# ADC 输入 - D0 (GPIO1), 用于测量电压
adc = ADC(Pin(1))
adc.atten(ADC.ATTN_11DB)  # 满量程 ~2500mV

# 板载用户指示灯 - GPIO21 (低电平点亮)
led = Pin(21, Pin.OUT)
led.value(1)  # 默认熄灭

while True:
    raw = adc.read_uv()        # 读取微伏值
    voltage = raw / 1_000_000  # 转换为伏特
    print("电压: {:.2f}V".format(voltage))

    if voltage >= 3.0:
        led.value(0)  # 点亮 (active LOW)
    else:
        led.value(1)  # 熄灭

    time.sleep(0.2)
