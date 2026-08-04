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
api.wenhumi(1)
api.jiasudu(1)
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
            temp_text = api.baoliuxiaoshu(wendu, 2)
            humi_text = api.baoliuxiaoshu(shidu, 2)
            x_text = api.baoliuxiaoshu(x, 2)
            y_text = api.baoliuxiaoshu(y, 2)
            z_text = api.baoliuxiaoshu(z, 2)
            line_l = api.pin_jie("L:", light_text, "", "", "", "")
            line_t = api.pin_jie("T:", temp_text, "", "", "", "")
            line_h = api.pin_jie("H:", humi_text, "", "", "", "")
            line_x = api.pin_jie("X:", x_text, "", "", "", "")
            line_y = api.pin_jie("Y:", y_text, "", "", "", "")
            line_z = api.pin_jie("Z:", z_text, "", "", "", "")
            if light_value > 100 and wendu > 30 and shidu > 70:
                api.setgpio("D3", 1)
                api.startpwm("D3", 500, 60)
                api.senduart("FUSION:ALARM\r\n")
            api.clearlcd()
            api.showlcd(line_l, 0, 0)
            api.showlcd(line_t, 1, 0)
            api.showlcd(line_h, 2, 0)
            api.showlcd(line_x, 3, 0)
            api.showlcd(line_y, 4, 0)
            api.showlcd(line_z, 5, 0)
            api.senduart(line_l)
            api.senduart(" ")
            api.senduart(line_t)
            api.senduart(" ")
            api.senduart(line_h)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
