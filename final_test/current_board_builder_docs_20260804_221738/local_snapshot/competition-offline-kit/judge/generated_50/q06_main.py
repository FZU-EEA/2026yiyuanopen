# -*- coding: utf-8 -*-
import easy_api as api

# 参数设置
DISPLAY_CYCLES = 3
BUTTON_POLL_MS = 20
SENSOR_REFRESH_MS = 1000
UART_ID = 2                 # fixed UART2 / USART_B, PC COM43
UART_BAUDRATE = 115200
UART_TIMEOUT_MS = 1000

# 启用或关闭模块
api.init()                 # initialize easy_api
api.gpio(1)
api.lcd(1)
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
            gpio_value = api.readgpio("D3")
            gpio_text = api.baoliuxiaoshu(gpio_value, 0)
            api.clearlcd()
            api.showlcd("D3:", 0, 0)
            api.showlcd(gpio_text, 0, 3)
            api.senduart("GPIO D3:")
            api.senduart(gpio_text)
            api.senduart(" ")
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
