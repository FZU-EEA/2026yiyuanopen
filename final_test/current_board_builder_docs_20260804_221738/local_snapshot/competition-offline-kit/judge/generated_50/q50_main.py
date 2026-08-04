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
api.led(1)
api.anjian(1)
api.timer(1)
api.hmi(1)
api.guangmin(1)
api.i2c(1)
api.wenhumi(1)
api.jiasudu(1)
api.gpio(1)
api.pwm(1)
api.fengmingqi(1)
api.lcd(1)
api.spi(1)
api.uart(1)
api.rs232(1)
api.rs485(1)
api.cunchu(1)
api.yinpin(1)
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
        key_event = api.readanjian()
        key_adc = api.readanjianadc()
        api.senduart("KEY:")
        api.senduart(key_event)
        api.senduart(" ADC:")
        api.senduart(key_adc)
        api.senduart("\r\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light = api.readguangmin()
            light_text = api.baoliuxiaoshu(light, 2)
            temp = api.readwendu()
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi = api.readshidu()
            humi_text = api.baoliuxiaoshu(humi, 2)
            x = api.readx()
            x_text = api.baoliuxiaoshu(x, 2)
            y = api.readyaxis()
            y_text = api.baoliuxiaoshu(y, 2)
            z = api.readz()
            z_text = api.baoliuxiaoshu(z, 2)
            location_data = api.readlocation()
            loc_src = location_data.get("source") if location_data else "NONE"
            loc_src_text = str(loc_src)
            lat_value = location_data.get("latitude") if location_data else ""
            lat_text = str(lat_value)
            lon_value = location_data.get("longitude") if location_data else ""
            lon_text = str(lon_value)
            lte_info = api.readlte()
            ble_info = api.readble()
            api.clearlcd()
            api.showlcd("L:", 0, 0)
            api.showlcd(light_text, 0, 2)
            api.showlcd("T:", 1, 0)
            api.showlcd(temp_text, 1, 2)
            api.showlcd("H:", 2, 0)
            api.showlcd(humi_text, 2, 2)
            api.showlcd("X:", 3, 0)
            api.showlcd(x_text, 3, 2)
            api.showlcd("LAT:", 4, 0)
            api.showlcd(lat_text, 4, 4)
            api.showlcd("LON:", 5, 0)
            api.showlcd(lon_text, 5, 4)
            api.senduart("L:")
            api.senduart(light_text)
            api.senduart(" ")
            api.senduart("T:")
            api.senduart(temp_text)
            api.senduart(" ")
            api.senduart("H:")
            api.senduart(humi_text)
            api.senduart(" ")
            api.senduart("X:")
            api.senduart(x_text)
            api.senduart(" ")
            api.senduart("Y:")
            api.senduart(y_text)
            api.senduart(" ")
            api.senduart("Z:")
            api.senduart(z_text)
            api.senduart(" ")
            api.senduart("SRC:")
            api.senduart(loc_src_text)
            api.senduart(" ")
            api.senduart("LAT:")
            api.senduart(lat_text)
            api.senduart(" ")
            api.senduart("LON:")
            api.senduart(lon_text)
            api.senduart(" ")
            api.senduart("LTE:")
            api.senduart(lte_info)
            api.senduart(" ")
            api.senduart("BLE:")
            api.senduart(ble_info)
            api.senduart(" ")
            api.senduart("\r\n")
            api.showlcd("Y:", 6, 0)
            api.showlcd(y_text, 6, 2)
            api.showlcd("Z:", 7, 0)
            api.showlcd(z_text, 7, 2)
            api.showlcd("SRC:", 8, 0)
            api.showlcd(loc_src_text, 8, 4)
            api.showlcd("LTE:", 9, 0)
            api.showlcd(lte_info, 9, 4)
            api.showlcd("BLE:", 10, 0)
            api.showlcd(ble_info, 10, 4)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
