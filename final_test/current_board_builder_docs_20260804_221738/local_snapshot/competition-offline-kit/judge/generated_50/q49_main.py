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
api.gnss(1)
api.lbs(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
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
            location_data = api.readlocation()
            loc_src = location_data.get("source") if location_data else "NONE"
            loc_src_text = str(loc_src)
            lat_value = location_data.get("latitude") if location_data else ""
            lat_text = str(lat_value)
            lon_value = location_data.get("longitude") if location_data else ""
            lon_text = str(lon_value)
            ble_info = api.readble()
            api.clearlcd()
            api.showlcd("SRC:", 0, 0)
            api.showlcd(loc_src_text, 0, 4)
            api.showlcd("LAT:", 1, 0)
            api.showlcd(lat_text, 1, 4)
            api.showlcd("LON:", 2, 0)
            api.showlcd(lon_text, 2, 4)
            api.showlcd("BLE:", 3, 0)
            api.showlcd(ble_info, 3, 4)
            api.senduart("SRC:")
            api.senduart(loc_src_text)
            api.senduart(" ")
            api.senduart("LAT:")
            api.senduart(lat_text)
            api.senduart(" ")
            api.senduart("LON:")
            api.senduart(lon_text)
            api.senduart(" ")
            api.senduart("BLE:")
            api.senduart(ble_info)
            api.senduart(" ")
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
