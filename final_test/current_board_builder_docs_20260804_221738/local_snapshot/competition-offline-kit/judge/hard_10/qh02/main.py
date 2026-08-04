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
api.uart(1)
api.led(1)
api.gpio(1)
api.fengmingqi(1)
api.yinpin(1)
api.lcd(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        uart_cmd = api.waituart(50)
        if "ARM" in str(uart_cmd).upper():
            api.setled("green", 1)
            api.setgpio("D2", 1)
            api.senduart("ACK:ARM\r\n")
        if "BEEP" in str(uart_cmd).upper():
            api.beep()
            api.senduart("ACK:BEEP\r\n")
        if "SILENCE" in str(uart_cmd).upper():
            api.stopplay()
            api.setled("red", 0)
            api.senduart("ACK:SILENCE\r\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            cmd_text = api.pin_jie("CMD:", uart_cmd, "", "", "", "")
            api.clearlcd()
            api.showlcd(cmd_text, 0, 0)
            api.senduart(cmd_text)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
