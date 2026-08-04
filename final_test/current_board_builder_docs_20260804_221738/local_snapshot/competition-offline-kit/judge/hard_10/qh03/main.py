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
api.cunchu(1)
api.uart(1)
api.lcd(1)
api.guangmin(1)
api.wenhumi(1)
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
            light_text = api.baoliuxiaoshu(light_value, 2)
            temp_text = api.baoliuxiaoshu(wendu, 2)
            humi_text = api.baoliuxiaoshu(shidu, 2)
            api.writefile("SD:qh03_log.txt", "QH03,BOOT,OK")
            file_text = api.readfile("SD:qh03_log.txt", 128)
            line_light = api.pin_jie("L:", light_text, "", "", "", "")
            line_temp = api.pin_jie("T:", temp_text, "", "", "", "")
            line_humi = api.pin_jie("H:", humi_text, "", "", "", "")
            line_sd = api.pin_jie("SD:", file_text, "", "", "", "")
            api.clearlcd()
            api.showlcd(line_light, 0, 0)
            api.showlcd(line_temp, 1, 0)
            api.showlcd(line_humi, 2, 0)
            api.showlcd(line_sd, 3, 0)
            api.senduart(line_light)
            api.senduart(" ")
            api.senduart(line_temp)
            api.senduart(" ")
            api.senduart(line_humi)
            api.senduart(" ")
            api.senduart(line_sd)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
