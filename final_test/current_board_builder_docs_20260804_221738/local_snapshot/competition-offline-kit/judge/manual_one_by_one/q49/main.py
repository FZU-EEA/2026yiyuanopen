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
api.gnss(1)
api.lbs(1)
api.ble(1)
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
            location_source = location_data.get("source") if location_data else "NONE"
            lat_value = location_data.get("latitude") if location_data else ""
            lon_value = location_data.get("longitude") if location_data else ""
            ble_read_text = api.readble()
            lcd_row0 = api.pin_jie("SRC:", location_source, "")
            lcd_row1 = api.pin_jie("Lat:", lat_value, "")
            lcd_row2 = api.pin_jie("Lon:", lon_value, "")
            lcd_row3 = api.pin_jie("BLE:", ble_read_text, "")
            api.clearlcd()
            api.showlcd(lcd_row0, 0, 0)
            api.showlcd(lcd_row1, 1, 0)
            api.showlcd(lcd_row2, 2, 0)
            api.showlcd(lcd_row3, 3, 0)
            api.senduart("SRC:")
            api.senduart(location_source)
            api.senduart(" Lat:")
            api.senduart(lat_value)
            api.senduart(" Lon:")
            api.senduart(lon_value)
            api.senduart(" BLE:")
            api.senduart(ble_read_text)
            api.senduart("\\r\\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
