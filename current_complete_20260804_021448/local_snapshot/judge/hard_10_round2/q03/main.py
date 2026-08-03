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
api.guangmin(1)
api.wenhumi(1)
api.i2c(1)
api.spi(1)
api.gpio(1)
api.pwm(1)
api.fengmingqi(1)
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
    temps = []
    count = 0
    dry_alarm = False
    uart_rx = None
    ble_rx = None
    status_cmd = False
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        api.updateaudio()
        u_status = api.wenbenbaohan(uart_rx, "STATUS")
        b_status = api.wenbenbaohan(ble_rx, "STATUS")
        status_cmd = api.luoji(u_status, "or", b_status)
        if status_cmd == True:
            api.showlcdtemp(summary, 10000, 0, 0)
            api.senduart(summary)
            api.senduart("\r\n")
            api.sendble(summary)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            temps.append(temp)
            count += 1
            if count >= 10:
                temp_avg = api.pingjunzhi(temps)
                temp_avg_text = api.baoliuxiaoshu(temp_avg, 2)
                saved = api.pin_jie("TEMP AVG:", temp_avg_text, "", "", "", "")
                api.writefile("SD:q03_temp.txt", saved)
                temps = []
                count = 0
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q03_temp.txt", 256)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light = api.readguangmin_percent()
            temp = api.readwendu()
            humi = api.readshidu()
            lte_info = api.readlte()
            i2c_addrs = api.scani2c()
            spi_result = api.sendspi("Q03")
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            summary = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            bus_line = api.pin_jie("I2C:", i2c_addrs, " SPI:", spi_result, "", "")
            api.senduart(summary)
            api.senduart("\r\n")
            api.sendble(summary)
            api.senduart(bus_line)
            api.senduart("\r\n")
            api.sendble(bus_line)
            if temp > 30:
                api.startpwm("D3", 3000, 70)
            if temp < 27:
                api.stoppwm()
            if humi < 40:
                if dry_alarm == False:
                    api.setled("green", 1)
                    api.tts("LOW HUMIDITY", False)
                    dry_alarm = True
            if humi > 45:
                api.setled("green", 0)
                dry_alarm = False
            if light > 70:
                api.beep()
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(summary, 0, 0)
                api.showlcd(bus_line, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
