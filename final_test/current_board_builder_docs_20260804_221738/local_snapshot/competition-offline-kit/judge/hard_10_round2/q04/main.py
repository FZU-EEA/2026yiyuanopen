# -*- coding: utf-8 -*-
import easy_api as api

# 参数设置
DISPLAY_CYCLES = None
BUTTON_POLL_MS = 20
SENSOR_REFRESH_MS = 500
UART_ID = 2                 # fixed UART2 / USART_B, PC COM43
UART_BAUDRATE = 115200
UART_TIMEOUT_MS = 1000

# 启用或关闭模块
api.init()                 # initialize easy_api
api.led(1)
api.anjian(1)
api.lcd(1)
api.uart(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.cunchu(1)
api.yinpin(1)
api.lte(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    key_event = None
    uart_rx = None
    ble_rx = None
    uart_count = 0
    ble_count = 0
    last_message = ""
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        api.updateaudio()
        uart_rx = api.readuarttext()
        if uart_rx is not None:
            uart_len = api.wenbenchangdu(uart_rx)
            uart_save = api.wenbenbaohan(uart_rx, "SAVE")
            last_message = uart_rx
            uart_count += 1
            api.sendble(uart_rx)
            notice = api.pin_jie("UART(", uart_len, "):", uart_rx, "", "")
            api.showlcdtemp(notice, 10000, 0, 0)
            if uart_save == True:
                api.writefile("SD:q04_gateway.txt", uart_rx)
                api.setled("green", 1)
        ble_rx = api.readbledata()
        if ble_rx is not None:
            ble_len = api.wenbenchangdu(ble_rx)
            ble_play = api.wenbenbaohan(ble_rx, "PLAY")
            ble_tts = api.wenbenbaohan(ble_rx, "TTS")
            last_message = ble_rx
            ble_count += 1
            api.senduart(ble_rx)
            api.senduart("\r\n")
            notice = api.pin_jie("BLE(", ble_len, "):", ble_rx, "", "")
            api.showlcdtemp(notice, 10000, 0, 0)
            if ble_play == True:
                api.playfile("SD:q04.wav", False)
            if ble_tts == True:
                api.tts("MESSAGE RECEIVED", False)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            api.recordstart()
        if key_event and key_event[0] == "user" and key_event[1] == "release":
            api.recordstop()
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            api.playfile()
        if key_event and key_event[0] == "left" and key_event[1] == "press":
            api.removefile("SD:q04_gateway.txt")
        if key_event and key_event[0] == "right" and key_event[1] == "press":
            saved = api.readfile("SD:q04_gateway.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            lte_info = api.readlte()
            ble_info = api.readble()
            saved = api.readfile("SD:q04_gateway.txt", 256)
            count_line = api.pin_jie("UART:", uart_count, " BLE:", ble_count, "", "")
            last_line = api.pin_jie("LAST:", last_message, "", "", "", "")
            sd_line = api.pin_jie("SD:", saved, "", "", "", "")
            api.senduart(count_line)
            api.senduart("\r\n")
            api.sendble(count_line)
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(count_line, 0, 0)
                api.showlcd(last_line, 1, 0)
                api.showlcd(sd_line, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
