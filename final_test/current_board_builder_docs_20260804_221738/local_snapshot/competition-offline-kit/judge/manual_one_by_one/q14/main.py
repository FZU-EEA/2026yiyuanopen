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
            light_value = api.readguangmin()
            wendu = api.readwendu()
            shidu = api.readshidu()
            x = api.readx()
            y = api.readyaxis()
            z = api.readz()
            light_text = api.baoliuxiaoshu(light_value, 2)
            wendu_text = api.baoliuxiaoshu(wendu, 2)
            shidu_text = api.baoliuxiaoshu(shidu, 2)
            x_text = api.baoliuxiaoshu(x, 2)
            y_text = api.baoliuxiaoshu(y, 2)
            z_text = api.baoliuxiaoshu(z, 2)
            lcd_row0_a = api.pin_jie("L:", light_text, " T:")
            lcd_row0 = api.pin_jie(lcd_row0_a, wendu_text, "")
            lcd_row1 = api.pin_jie("H:", shidu_text, "")
            lcd_row2_a = api.pin_jie("X:", x_text, " Y:")
            lcd_row2 = api.pin_jie(lcd_row2_a, y_text, "")
            lcd_row3 = api.pin_jie("Z:", z_text, "")
            api.clearlcd()
            api.showlcd(lcd_row0, 0, 0)
            api.showlcd(lcd_row1, 1, 0)
            api.showlcd(lcd_row2, 2, 0)
            api.showlcd(lcd_row3, 3, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
