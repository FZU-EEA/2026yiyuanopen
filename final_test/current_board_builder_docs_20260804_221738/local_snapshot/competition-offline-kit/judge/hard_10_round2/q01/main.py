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
api.jiasudu(1)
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
    samples = []
    sample_count = 0
    alarm = False
    saved = ""
    rx_notice = ""
    uart_rx = None
    ble_rx = None

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        light = api.readguangmin_percent()
        key_event = api.readanjian()
        api.updateaudio()
        uart_rx = api.readuarttext()
        if uart_rx is not None:
            rx_notice = api.pin_jie("UART:", uart_rx, "", "", "", "")
            api.showlcdtemp(rx_notice, 10000, 0, 0)
        ble_rx = api.readbledata()
        if ble_rx is not None:
            rx_notice = api.pin_jie("BLE:", ble_rx, "", "", "", "")
            api.showlcdtemp(rx_notice, 10000, 0, 0)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            samples.append(light)
            sample_count += 1
            if sample_count >= 10:
                ordered = api.shuzipaixu(samples, False)
                minimum = api.zuixiao(samples)
                maximum = api.zuidazhi(samples)
                average = api.pingjunzhi(samples)
                min_text = api.baoliuxiaoshu(minimum, 2)
                max_text = api.baoliuxiaoshu(maximum, 2)
                avg_text = api.baoliuxiaoshu(average, 2)
                saved = api.pin_jie("SORT:", ordered, " MIN:", min_text, " MAX/AVG:", max_text)
                api.writefile("SD:q01_env.txt", saved)
                api.senduart(saved)
                api.senduart("\r\n")
                api.sendble(saved)
                samples = []
                sample_count = 0
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q01_env.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
            api.showlcdtemp(saved, 10000, 0, 0)
        if key_event and key_event[0] in ("left", "right") and key_event[1] == "press":
            api.recordtimed("SD:q01.wav", 5000)
        if key_event and key_event[0] in ("up", "down") and key_event[1] == "press":
            api.playfile("SD:q01.wav", False)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            temp = api.readwendu()
            humi = api.readshidu()
            x = api.readx()
            y = api.readyaxis()
            z = api.readz()
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            x_text = api.baoliuxiaoshu(x, 2)
            y_text = api.baoliuxiaoshu(y, 2)
            z_text = api.baoliuxiaoshu(z, 2)
            line_env = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            line_xyz = api.pin_jie("X:", x_text, " Y:", y_text, " Z:", z_text)
            api.senduart(line_env)
            api.senduart("\r\n")
            api.sendble(line_env)
            api.senduart(line_xyz)
            api.senduart("\r\n")
            api.sendble(line_xyz)
            if light > 50:
                if alarm == False:
                    api.setled("red", 1)
                    api.beep()
                    api.tts("LIGHT ALARM", False)
                    alarm = True
            if light <= 50:
                api.setled("red", 0)
                alarm = False
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(line_env, 0, 0)
                api.showlcd(line_xyz, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
