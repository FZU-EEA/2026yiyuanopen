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
api.led(1)
api.anjian(1)
api.timer(1)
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
api.ble(1)
api.gnss(1)
api.lbs(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        if key_event:
            api.senduart("KEY:")
            api.senduart(key_event)
            api.senduart("\\r\\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light_value = api.readguangmin()
            light_text = api.baoliuxiaoshu(light_value, 2)
            wendu = api.readwendu()
            wendu_text = api.baoliuxiaoshu(wendu, 2)
            shidu = api.readshidu()
            shidu_text = api.baoliuxiaoshu(shidu, 2)
            x = api.readx()
            x_text = api.baoliuxiaoshu(x, 2)
            y = api.readyaxis()
            y_text = api.baoliuxiaoshu(y, 2)
            z = api.readz()
            z_text = api.baoliuxiaoshu(z, 2)
            key_adc = api.readanjianadc()
            key_adc_text = api.baoliuxiaoshu(key_adc, 2)
            lte_read_text = api.readlte()
            ble_read_text = api.readble()
            location_data = api.readlocation()
            location_source = location_data.get("source") if location_data else "NONE"
            lat_value = location_data.get("latitude") if location_data else ""
            lon_value = location_data.get("longitude") if location_data else ""
            lcd_row0a = api.pin_jie("L:", light_text, " T:")
            lcd_row0b = api.pin_jie(lcd_row0a, wendu_text, " H:")
            lcd_row0 = api.pin_jie(lcd_row0b, shidu_text, "")
            lcd_row1a = api.pin_jie("X:", x_text, " Y:")
            lcd_row1b = api.pin_jie(lcd_row1a, y_text, " Z:")
            lcd_row1 = api.pin_jie(lcd_row1b, z_text, "")
            lcd_row2a = api.pin_jie("SRC:", location_source, " Lat:")
            lcd_row2b = api.pin_jie(lcd_row2a, lat_value, " Lon:")
            lcd_row2 = api.pin_jie(lcd_row2b, lon_value, "")
            lcd_row3a = api.pin_jie("ADC:", key_adc_text, " LTE:")
            lcd_row3b = api.pin_jie(lcd_row3a, lte_read_text, " BLE:")
            lcd_row3 = api.pin_jie(lcd_row3b, ble_read_text, "")
            api.clearlcd()
            api.showlcd(lcd_row0, 0, 0)
            api.showlcd(lcd_row1, 1, 0)
            api.showlcd(lcd_row2, 2, 0)
            api.showlcd(lcd_row3, 3, 0)
            api.senduart(lcd_row0)
            api.senduart(" ")
            api.senduart(lcd_row1)
            api.senduart(" ")
            api.senduart(lcd_row2)
            api.senduart(" ")
            api.senduart(lcd_row3)
            api.senduart("\\r\\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
