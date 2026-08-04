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
api.uart(1)
api.lcd(1)
api.cunchu(1)
api.yinpin(1)
api.lte(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.gnss(1)
api.lbs(1)
api.guangmin(1)
api.wenhumi(1)
api.gpio(1)
api.pwm(1)
api.spi(1)
api.i2c(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_cmd = api.waituart(50)
        if key_event and key_event[0] == "right" and key_event[1] == "short":
            api.removefile("SD:qh10.txt")
            api.tts("RESET")
            api.senduart("QH10:RESET\r\n")
        if "UPLOAD" in str(uart_cmd).upper():
            api.writefile("SD:qh10.txt", "UPLOAD,OK")
            api.sendble("QH10_UPLOAD")
            api.setgpio("D3", 1)
            api.senduart("QH10:UPLOAD\r\n")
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
            light_value = api.readguangmin()
            wendu = api.readwendu()
            shidu = api.readshidu()
            source_text = str(location_source)
            lat_text = str(lat_value)
            lon_text = str(lon_value)
            lte_text = api.baoliuxiaoshu(lte_read_text, 2)
            ble_text = api.baoliuxiaoshu(ble_read_text, 2)
            light_text = api.baoliuxiaoshu(light_value, 2)
            temp_text = api.baoliuxiaoshu(wendu, 2)
            humi_text = api.baoliuxiaoshu(shidu, 2)
            file_text = api.readfile("SD:qh10.txt", 128)
            i2c_addrs = api.scani2c()
            spi_result = api.sendspi("QH10_SPI")
            sorted_values = api.shuzipaixu([12, 5, 18, 7, 30, 11], True)
            avg_value = api.pingjunzhi([12, 5, 18, 7, 30, 11])
            avg_text = api.baoliuxiaoshu(avg_value, 2)
            line_src = api.pin_jie("SRC:", source_text, "", "", "", "")
            line_lat = api.pin_jie("LAT:", lat_text, "", "", "", "")
            line_lon = api.pin_jie("LON:", lon_text, "", "", "", "")
            line_lte = api.pin_jie("LTE:", lte_text, "", "", "", "")
            line_ble = api.pin_jie("BLE:", ble_text, "", "", "", "")
            line_env_a = api.pin_jie("ENV:", light_text, "", "", "", "")
            line_env_b = api.pin_jie(line_env_a, temp_text, "", "", "", "")
            line_env = api.pin_jie(line_env_b, humi_text, "", "", "", "")
            line_sd = api.pin_jie("SD:", file_text, "", "", "", "")
            line_avg = api.pin_jie("AVG:", avg_text, "", "", "", "")
            api.clearlcd()
            api.showlcd(line_src, 0, 0)
            api.showlcd(line_lat, 1, 0)
            api.showlcd(line_lon, 2, 0)
            api.showlcd(line_lte, 3, 0)
            api.showlcd(line_ble, 4, 0)
            api.showlcd(line_env, 5, 0)
            api.showlcd(line_sd, 6, 0)
            api.showlcd(line_avg, 7, 0)
            api.senduart(line_src)
            api.senduart(" ")
            api.senduart(line_lat)
            api.senduart(" ")
            api.senduart(line_lon)
            api.senduart(" ")
            api.senduart(line_lte)
            api.senduart(" ")
            api.senduart(line_ble)
            api.senduart(" ")
            api.senduart(line_env)
            api.senduart(" ")
            api.senduart(line_sd)
            api.senduart(" ")
            api.senduart(line_avg)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
