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
api.uart(1)
api.lcd(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    value_a = 7
    received_text = None

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        received_text = api.readuarttext()
        if received_text is not None:
            received_length = api.wenbenchangdu(received_text)
            api.clearlcd()
            api.showlcd(received_text, 0, 0)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            sum_value = api.yunsuan(value_a, "+", 2)
            random_value = api.suijishu(1, 6)
            root_value = api.shuxue("sqrt", 81)
            large_value = api.bijiao(sum_value, ">", 5)
            both_true = api.luoji(large_value, "and", True)
            inverted = api.luoji(both_true, "not")
            second_letter = api.wenbenzifu("ABC", 2)
            contains_ok = api.wenbenbaohan("UniKnect", "knect")
            number_value = api.zhuanshuzi("12.5")
            display_value = api.zhuanwenzi(sum_value)
            api.senduart(display_value)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
