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
api.i2c(1)
api.wenhumi(1)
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
            temp = api.readwendu()
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi = api.readshidu()
            humi_text = api.baoliuxiaoshu(humi, 2)
            api.clearlcd()
            api.showlcd("T:", 0, 0)
            api.showlcd(temp_text, 0, 2)
            api.showlcd("H:", 1, 0)
            api.showlcd(humi_text, 1, 2)
            api.senduart("T:")
            api.senduart(temp_text)
            api.senduart(" ")
            api.senduart("H:")
            api.senduart(humi_text)
            api.senduart(" ")
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
