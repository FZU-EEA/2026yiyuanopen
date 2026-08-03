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
api.jiasudu(1)
api.gpio(1)
api.timer(1)
api.pwm(1)
api.fengmingqi(1)
api.i2c(1)
api.spi(1)
api.lcd(1)
api.uart(1)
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
    key_event = None
    uart_rx = None
    ble_rx = None
    alarm_cmd = False
    clear_cmd = False
    risk_samples = []
    count = 0
    risk = 0
    alarm = False
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        now_ms = api.millis()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        api.updateaudio()
        u_alarm = api.wenbenbaohan(uart_rx, "ALARM")
        b_alarm = api.wenbenbaohan(ble_rx, "ALARM")
        u_clear = api.wenbenbaohan(uart_rx, "CLEAR")
        b_clear = api.wenbenbaohan(ble_rx, "CLEAR")
        alarm_cmd = api.luoji(u_alarm, "or", b_alarm)
        clear_cmd = api.luoji(u_clear, "or", b_clear)
        if alarm_cmd == True:
            api.startpwm("D3", 2500, 90)
            api.setled("red", 1)
            api.tts("EMERGENCY", False)
            alarm = True
        if clear_cmd == True:
            api.stoppwm()
            api.ledoff()
            alarm = False
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            risk_samples.append(risk)
            count += 1
            if count >= 10:
                ordered = api.shuzipaixu(risk_samples, False)
                risk_min = api.zuixiao(risk_samples)
                risk_max = api.zuidazhi(risk_samples)
                risk_avg = api.pingjunzhi(risk_samples)
                risk_avg_text = api.baoliuxiaoshu(risk_avg, 2)
                saved = api.pin_jie("RISK:", ordered, " AVG:", risk_avg_text, "", "")
                api.writefile("SD:q10_risk.txt", saved)
                risk_samples = []
                count = 0
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q10_risk.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
            api.showlcdtemp(saved, 10000, 0, 0)
        if key_event and key_event[0] in ("left", "right") and key_event[1] == "press":
            api.recordtimed("SD:q10.wav", 5000)
        if key_event and key_event[0] == "up" and key_event[1] == "press":
            api.playfile("SD:q10.wav", False)
        if key_event and key_event[0] == "down" and key_event[1] == "press":
            api.stopplay()
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light = api.readguangmin_percent()
            temp = api.readwendu()
            humi = api.readshidu()
            x = api.readx()
            y = api.readyaxis()
            z = api.readz()
            location_data = api.readlocation()
            source = location_data.get("source") if location_data else "NONE"
            lat = location_data.get("latitude") if location_data else ""
            lon = location_data.get("longitude") if location_data else ""
            lte_info = api.readlte()
            ble_info = api.readble()
            gpio_value = api.readgpio("D3")
            i2c_addrs = api.scani2c()
            spi_result = api.sendspi("Q10")
            abs_x = api.shuxue("abs", x)
            abs_y = api.shuxue("abs", y)
            abs_z = api.shuxue("abs", z)
            risk_a = api.yunsuan(light, "+", temp)
            risk_b = api.yunsuan(abs_x, "+", abs_y)
            risk_c = api.yunsuan(risk_a, "+", risk_b)
            risk = api.yunsuan(risk_c, "+", abs_z)
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            risk_text = api.baoliuxiaoshu(risk, 2)
            env_line = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            risk_line = api.pin_jie("RISK:", risk_text, " GPIO:", gpio_value, "", "")
            loc_line = api.pin_jie("SRC:", source, " LAT:", lat, " LON:", lon)
            bus_line = api.pin_jie("I2C:", i2c_addrs, " SPI:", spi_result, "", "")
            api.senduart(env_line)
            api.senduart("\r\n")
            api.sendble(env_line)
            api.senduart(risk_line)
            api.senduart("\r\n")
            api.sendble(risk_line)
            api.senduart(loc_line)
            api.senduart("\r\n")
            api.sendble(loc_line)
            api.senduart(bus_line)
            api.senduart("\r\n")
            api.sendble(bus_line)
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(env_line, 0, 0)
                api.showlcd(risk_line, 1, 0)
                api.showlcd(loc_line, 2, 0)
                api.showlcd(bus_line, 3, 0)
                api.showlcd(saved, 4, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
