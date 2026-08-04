# -*- coding: utf-8 -*-
import easy_api as api

# 参数设置
DISPLAY_CYCLES = None
BUTTON_POLL_MS = 20
SENSOR_REFRESH_MS = 1000
UART_ID = 2                 # fixed UART2 / USART_B, PC COM43
UART_BAUDRATE = 115200
UART_TIMEOUT_MS = 1000

# 启用或关闭模块
api.init()                 # initialize easy_api
api.pwm(1)
api.anjian(1)
api.uart(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        if api.iskey("center"):
            api.startpwm("D3", 1000, 50)
            api.senduart("PWM ON\\r\\n")
        if api.iskey("left"):
            api.stoppwm()
            api.senduart("PWM OFF\\r\\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            # 慢速刷新区：传感器、LCD 和串口输出可以放在这里。

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
