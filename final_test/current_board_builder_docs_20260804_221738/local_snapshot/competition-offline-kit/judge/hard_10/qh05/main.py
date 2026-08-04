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
api.uart(1)
api.lcd(1)
api.lte(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.gnss(1)
api.lbs(1)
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
            location_data = api.readlocation()
            location_source = location_data.get("source") if location_data else "NONE"
            lat_value = location_data.get("latitude") if location_data else ""
            lon_value = location_data.get("longitude") if location_data else ""
            lte_read_text = api.readlte()
            ble_read_text = api.readble()
            source_text = str(location_source)
            lat_text = str(lat_value)
            lon_text = str(lon_value)
            lte_text = api.baoliuxiaoshu(lte_read_text, 2)
            ble_text = api.baoliuxiaoshu(ble_read_text, 2)
            line_src = api.pin_jie("SRC:", source_text, "", "", "", "")
            line_lat = api.pin_jie("LAT:", lat_text, "", "", "", "")
            line_lon = api.pin_jie("LON:", lon_text, "", "", "", "")
            line_lte = api.pin_jie("LTE:", lte_text, "", "", "", "")
            line_ble = api.pin_jie("BLE:", ble_text, "", "", "", "")
            api.clearlcd()
            api.showlcd(line_src, 0, 0)
            api.showlcd(line_lat, 1, 0)
            api.showlcd(line_lon, 2, 0)
            api.showlcd(line_lte, 3, 0)
            api.showlcd(line_ble, 4, 0)
            api.sendble("QH05_LOC")
            api.senduart(line_src)
            api.senduart(" ")
            api.senduart(line_lat)
            api.senduart(" ")
            api.senduart(line_lon)
            api.senduart(" ")
            api.senduart(line_lte)
            api.senduart(" ")
            api.senduart(line_ble)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
