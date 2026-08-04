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
api.anjian(1)
api.guangmin(1)
api.wenhumi(1)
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
    read_cmd = False
    delete_cmd = False
    volup_cmd = False
    voldown_cmd = False
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        api.updateaudio()
        u_read = api.wenbenbaohan(uart_rx, "READ")
        b_read = api.wenbenbaohan(ble_rx, "READ")
        u_del = api.wenbenbaohan(uart_rx, "DELETE")
        b_del = api.wenbenbaohan(ble_rx, "DELETE")
        u_up = api.wenbenbaohan(uart_rx, "VOLUP")
        b_up = api.wenbenbaohan(ble_rx, "VOLUP")
        u_down = api.wenbenbaohan(uart_rx, "VOLDOWN")
        b_down = api.wenbenbaohan(ble_rx, "VOLDOWN")
        read_cmd = api.luoji(u_read, "or", b_read)
        delete_cmd = api.luoji(u_del, "or", b_del)
        volup_cmd = api.luoji(u_up, "or", b_up)
        voldown_cmd = api.luoji(u_down, "or", b_down)
        if read_cmd == True:
            saved = api.readfile("SD:q06_env.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
            api.showlcdtemp(saved, 10000, 0, 0)
        if delete_cmd == True:
            api.removefile("SD:q06_env.txt")
        if volup_cmd == True:
            api.setvolume(10)
        if voldown_cmd == True:
            api.setvolume(4)
        if key_event and key_event[0] == "left" and key_event[1] == "press":
            api.recordstart()
        if key_event and key_event[0] == "right" and key_event[1] == "press":
            api.recordstop()
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            api.playfile()
        if key_event and key_event[0] == "up" and key_event[1] == "press":
            api.stopplay()
        if key_event and key_event[0] == "down" and key_event[1] == "press":
            api.tts()
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            api.writefile("SD:q06_env.txt", env_line)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light = api.readguangmin_percent()
            temp = api.readwendu()
            humi = api.readshidu()
            audio_volume = api.readvolume()
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            audio_volume_text = api.baoliuxiaoshu(audio_volume, 2)
            env_line = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            volume_line = api.pin_jie("VOLUME:", audio_volume_text, "", "", "", "")
            saved = api.readfile("SD:q06_env.txt", 256)
            api.senduart(env_line)
            api.senduart("\r\n")
            api.sendble(env_line)
            api.senduart(volume_line)
            api.senduart("\r\n")
            api.sendble(volume_line)
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(env_line, 0, 0)
                api.showlcd(volume_line, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
