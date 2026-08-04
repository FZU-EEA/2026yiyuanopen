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
api.anjian(1)
api.gpio(1)
api.pwm(1)
api.lcd(1)
api.uart(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_adc = api.readanjianadc()
        if key_adc > 2600:
            api.setgpio("D3", 1)
            api.startpwm("D3", 2000, 80)
            api.senduart("QH01:HI\r\n")
        if key_adc < 1800:
            api.setgpio("D3", 0)
            api.stoppwm()
            api.senduart("QH01:LO\r\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            key_adc_text = api.baoliuxiaoshu(key_adc, 2)
            show_text = api.pin_jie("ADC:", key_adc_text, "", "", "", "")
            api.clearlcd()
            api.showlcd(show_text, 0, 0)
            api.senduart(show_text)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
