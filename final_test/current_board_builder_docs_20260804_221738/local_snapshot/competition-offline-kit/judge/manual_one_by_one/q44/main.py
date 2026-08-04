# -*- coding: utf-8 -*-
import easy_api as api

# 参数设置
DISPLAY_CYCLES = 1
BUTTON_POLL_MS = 20
SENSOR_REFRESH_MS = 1000
UART_ID = 2                 # fixed UART2 / USART_B, PC COM43
UART_BAUDRATE = 115200
UART_TIMEOUT_MS = 1000

# 启用或关闭模块
api.init()                 # initialize easy_api
api.lcd(1)
api.guangmin(1)
api.uart(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        # 快速轮询区：按键和 GPIO 判断可以放在这里。
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light_value = api.readguangmin()
            light_text = api.baoliuxiaoshu(light_value, 2)
            row0 = api.pin_jie("COUNT:", loop, "")
            row1 = api.pin_jie("Light:", light_text, "")
            api.clearlcd()
            api.showlcd(row0, 0, 0)
            api.showlcd(row1, 1, 0)
            api.senduart(row0)
            api.senduart(" ")
            api.senduart(row1)
            api.senduart("\\r\\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
