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
api.ble(1, "client", "Uniknect_BLE_DEMO")
api.anjian(1)
api.guangmin(1)
api.wenhumi(1)
api.lcd(1)
api.uart(1)
api.cunchu(1)
api.lte(1)
api.gnss(1)
api.lbs(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    key_event = None
    first_cycle = 0
    uart_rx = None
    saved = ""
    summary = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_rx = api.readuarttext()
        report_cmd = api.wenbenbaohan(uart_rx, "REPORT")
        if report_cmd == True:
            saved = api.readfile("SD:q09_ble.txt", 1024)
            api.senduart(saved)
            api.showlcdtemp(saved, 10000, 0, 0)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            scan_result = api.scanble(5000, "Uniknect_BLE_DEMO")
            api.writefile("SD:q09_ble.txt", summary)
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            connect_result = api.connectble("Uniknect_BLE_DEMO", 10000)
            api.writefile("SD:q09_ble.txt", summary)
        if key_event and key_event[0] == "up" and key_event[1] == "press":
            discover_result = api.discoverble(5000)
            api.writefile("SD:q09_ble.txt", summary)
        if key_event and key_event[0] == "down" and key_event[1] == "press":
            handle_result = api.readblehandle()
            api.writefile("SD:q09_ble.txt", summary)
        if key_event and key_event[0] == "left" and key_event[1] == "press":
            write_result = api.writeblehandle(1, "Q09_PING")
            api.writefile("SD:q09_ble.txt", summary)
        if key_event and key_event[0] == "right" and key_event[1] == "press":
            api.sendble(summary)
            api.writefile("SD:q09_ble.txt", summary)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            if first_cycle == 0:
                scan_result = api.scanble(5000, "Uniknect_BLE_DEMO")
                connect_result = api.connectble("Uniknect_BLE_DEMO", 10000)
                discover_result = api.discoverble(5000)
                first_cycle = 1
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
            summary = api.pin_jie("BLE:", connect_result, " SRC:", source, " LAT:", lat)
            env_line = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            api.senduart(summary)
            api.senduart("\r\n")
            api.senduart(env_line)
            api.senduart("\r\n")
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(summary, 0, 0)
                api.showlcd(env_line, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
