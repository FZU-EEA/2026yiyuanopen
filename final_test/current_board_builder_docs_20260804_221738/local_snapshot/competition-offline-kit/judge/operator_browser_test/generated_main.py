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
api.uart(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        received_text = api.readuarttext()
        if received_text is not None:
            pass
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            product = api.yunsuan(7, "*", 6)
            root_value = api.shuxue("sqrt", 81)
            large_value = api.bijiao(product, ">", 10)
            contains_ok = api.wenbenbaohan("UniKnect", "knect")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
