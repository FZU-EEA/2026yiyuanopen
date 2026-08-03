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
api.jiasudu(1)
api.gpio(1)
api.pwm(1)
api.fengmingqi(1)
api.lcd(1)
api.uart(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.cunchu(1)
api.yinpin(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    key_event = None
    totals = []
    count = 0
    alarm = False
    uart_rx = None
    ble_rx = None
    reset_cmd = False
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        api.updateaudio()
        uart_reset = api.wenbenbaohan(uart_rx, "RESET")
        ble_reset = api.wenbenbaohan(ble_rx, "RESET")
        reset_cmd = api.luoji(uart_reset, "or", ble_reset)
        if reset_cmd == True:
            totals = []
            count = 0
            alarm = False
            api.ledoff()
            api.stoppwm()
            notice = api.pin_jie("Q02 RESET", "", "", "", "", "")
            api.showlcdtemp(notice, 10000, 0, 0)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            totals.append(total)
            count += 1
            if count >= 8:
                ordered = api.shuzipaixu(totals, True)
                saved = api.pin_jie("TILT:", ordered, "", "", "", "")
                api.writefile("SD:q02_tilt.txt", saved)
                totals = []
                count = 0
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q02_tilt.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            x = api.readx()
            y = api.readyaxis()
            z = api.readz()
            abs_x = api.shuxue("abs", x)
            abs_y = api.shuxue("abs", y)
            abs_z = api.shuxue("abs", z)
            xy = api.yunsuan(abs_x, "+", abs_y)
            total = api.yunsuan(xy, "+", abs_z)
            x_text = api.baoliuxiaoshu(x, 2)
            y_text = api.baoliuxiaoshu(y, 2)
            z_text = api.baoliuxiaoshu(z, 2)
            total_text = api.baoliuxiaoshu(total, 2)
            line_xyz = api.pin_jie("X:", x_text, " Y:", y_text, " Z:", z_text)
            line_total = api.pin_jie("TOTAL:", total_text, "", "", "", "")
            api.senduart(line_xyz)
            api.senduart("\r\n")
            api.sendble(line_xyz)
            api.senduart(line_total)
            api.senduart("\r\n")
            api.sendble(line_total)
            if total > 2.5:
                if alarm == False:
                    api.startpwm("D3", 2000, 80)
                    api.setled("red", 1)
                    api.beep()
                    api.tts("TILT ALARM", False)
                    api.writefile("SD:q02_alarm.txt", "TILT")
                    alarm = True
            if total < 1.2:
                api.stoppwm()
                api.setled("red", 0)
                alarm = False
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(line_xyz, 0, 0)
                api.showlcd(line_total, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
