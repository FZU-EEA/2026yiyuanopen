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
            sorted_scores = api.shuzipaixu([93, 88, 70, 99, 87, 95, 91, 76, 84, 100], True)
            max_score = api.zuidazhi([93, 88, 70, 99, 87, 95, 91, 76, 84, 100])
            min_score = api.zuixiao([93, 88, 70, 99, 87, 95, 91, 76, 84, 100])
            avg_score = api.pingjunzhi([93, 88, 70, 99, 87, 95, 91, 76, 84, 100])
            max_text = api.baoliuxiaoshu(max_score, 2)
            min_text = api.baoliuxiaoshu(min_score, 2)
            avg_text = api.baoliuxiaoshu(avg_score, 2)
            line_max = api.pin_jie("MAX:", max_text, "", "", "", "")
            line_min = api.pin_jie("MIN:", min_text, "", "", "", "")
            line_avg = api.pin_jie("AVG:", avg_text, "", "", "", "")
            line_sort = api.pin_jie("SORT:", sorted_scores, "", "", "", "")
            api.clearlcd()
            api.showlcd(line_max, 0, 0)
            api.showlcd(line_min, 1, 0)
            api.showlcd(line_avg, 2, 0)
            api.showlcd(line_sort, 3, 0)
            api.senduart(line_sort)
            api.senduart(" ")
            api.senduart(line_max)
            api.senduart(" ")
            api.senduart(line_min)
            api.senduart(" ")
            api.senduart(line_avg)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
