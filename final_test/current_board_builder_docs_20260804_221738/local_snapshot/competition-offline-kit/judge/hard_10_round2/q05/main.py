# -*- coding: utf-8 -*-
import easy_api as api

# 参数设置
DISPLAY_CYCLES = None
BUTTON_POLL_MS = 20
SENSOR_REFRESH_MS = 1000
UART_ID = 2                 # fixed UART2 / USART_B, PC COM43
UART_BAUDRATE = 115200
UART_TIMEOUT_MS = 1000

# 启用或关闭模块
api.init()                 # initialize easy_api
api.led(1)
api.anjian(1)
api.guangmin(1)
api.wenhumi(1)
api.lcd(1)
api.uart(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.cunchu(1)
api.yinpin(1)
api.lte(1)
api.gnss(1)
api.lbs(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    key_event = None
    uart_rx = None
    ble_rx = None
    loc_cmd = False
    low_visibility = False
    saved = ""
    location_line = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        api.updateaudio()
        u_loc = api.wenbenbaohan(uart_rx, "LOC")
        b_loc = api.wenbenbaohan(ble_rx, "LOC")
        loc_cmd = api.luoji(u_loc, "or", b_loc)
        if loc_cmd == True:
            api.showlcdtemp(location_line, 10000, 0, 0)
            api.senduart(location_line)
            api.senduart("\r\n")
            api.sendble(location_line)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            api.writefile("SD:q05_location.txt", location_line)
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q05_location.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
        if key_event and key_event[0] in ("left", "right") and key_event[1] == "press":
            api.recordtimed("SD:q05.wav", 5000)
        if key_event and key_event[0] in ("up", "down") and key_event[1] == "press":
            api.playfile("SD:q05.wav", False)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            location_data = api.readlocation()
            source = location_data.get("source") if location_data else "NONE"
            lat = location_data.get("latitude") if location_data else ""
            lon = location_data.get("longitude") if location_data else ""
            lte_info = api.readlte()
            light = api.readguangmin_percent()
            temp = api.readwendu()
            humi = api.readshidu()
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            location_line = api.pin_jie("SRC:", source, " LAT:", lat, " LON:", lon)
            env_line = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            lte_line = api.pin_jie("LTE:", lte_info, "", "", "", "")
            api.senduart(location_line)
            api.senduart("\r\n")
            api.sendble(location_line)
            api.senduart(env_line)
            api.senduart("\r\n")
            api.sendble(env_line)
            if light > 60:
                if low_visibility == False:
                    api.setled("red", 1)
                    api.tts("LOW VISIBILITY", False)
                    low_visibility = True
            if light <= 60:
                api.setled("red", 0)
                low_visibility = False
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(location_line, 0, 0)
                api.showlcd(env_line, 1, 0)
                api.showlcd(lte_line, 2, 0)
                api.showlcd(saved, 3, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
