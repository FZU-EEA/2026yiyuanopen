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
api.guangmin(1)
api.i2c(1)
api.wenhumi(1)
api.jiasudu(1)
api.lcd(1)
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
            light = api.readguangmin()
            light_text = api.baoliuxiaoshu(light, 2)
            temp = api.readwendu()
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi = api.readshidu()
            humi_text = api.baoliuxiaoshu(humi, 2)
            x = api.readx()
            x_text = api.baoliuxiaoshu(x, 2)
            y = api.readyaxis()
            y_text = api.baoliuxiaoshu(y, 2)
            z = api.readz()
            z_text = api.baoliuxiaoshu(z, 2)
            api.clearlcd()
            api.showlcd("L:", 0, 0)
            api.showlcd(light_text, 0, 2)
            api.showlcd("T:", 1, 0)
            api.showlcd(temp_text, 1, 2)
            api.showlcd("H:", 2, 0)
            api.showlcd(humi_text, 2, 2)
            api.showlcd("X:", 3, 0)
            api.showlcd(x_text, 3, 2)
            api.showlcd("Y:", 4, 0)
            api.showlcd(y_text, 4, 2)
            api.showlcd("Z:", 5, 0)
            api.showlcd(z_text, 5, 2)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
