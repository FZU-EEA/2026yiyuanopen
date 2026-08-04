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
api.yinpin(1)
api.cunchu(1)
api.lcd(1)
api.uart(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        if key_event and key_event[0] == "up" and key_event[1] == "short":
            api.setvolume(10)
            api.tts("QH04 START")
            api.senduart("QH04:TTS\r\n")
        if key_event and key_event[0] == "center" and key_event[1] == "long":
            api.record("SD:qh04.wav", 2500)
            api.senduart("QH04:REC\r\n")
        if key_event and key_event[0] == "down" and key_event[1] == "short":
            api.playfile("SD:qh04.wav")
            api.senduart("QH04:PLAY\r\n")
        if key_event and key_event[0] == "right" and key_event[1] == "short":
            api.stopplay()
            api.senduart("QH04:STOP\r\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            key_text = api.pin_jie("KEY:", key_event, "", "", "", "")
            api.clearlcd()
            api.showlcd(key_text, 0, 0)
            api.senduart(key_text)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
