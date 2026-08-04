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
api.anjian(1)
api.guangmin(1)
api.wenhumi(1)
api.gpio(1)
api.pwm(1)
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
    lights = []
    temps = []
    humis = []
    count = 0
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        api.updateaudio()
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            saved = api.readfile("SD:q08_stats.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            notice = api.pin_jie("COUNT:", count, "", "", "", "")
            api.showlcdtemp(notice, 10000, 0, 0)
        if key_event and key_event[0] == "left" and key_event[1] == "press":
            api.removefile("SD:q08_stats.txt")
        if key_event and key_event[0] == "right" and key_event[1] == "press":
            api.playfile("SD:q08.wav", False)
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            light = api.readguangmin_percent()
            temp = api.readwendu()
            humi = api.readshidu()
            lights.append(light)
            temps.append(temp)
            humis.append(humi)
            count += 1
            if count >= 10:
                ordered = api.shuzipaixu(lights, False)
                l_min = api.zuixiao(lights)
                l_max = api.zuidazhi(lights)
                l_avg = api.pingjunzhi(lights)
                t_avg = api.pingjunzhi(temps)
                h_avg = api.pingjunzhi(humis)
                light_range = api.yunsuan(l_max, "-", l_min)
                l_avg_text = api.baoliuxiaoshu(l_avg, 2)
                t_avg_text = api.baoliuxiaoshu(t_avg, 2)
                h_avg_text = api.baoliuxiaoshu(h_avg, 2)
                light_range_text = api.baoliuxiaoshu(light_range, 2)
                saved = api.pin_jie("LAVG:", l_avg_text, " TAVG:", t_avg_text, " HAVG:", h_avg_text)
                api.writefile("SD:q08_stats.txt", saved)
                api.senduart(saved)
                api.senduart("\r\n")
                api.sendble(saved)
                api.showlcdtemp(saved, 10000, 0, 0)
                if l_avg > 50:
                    api.tts("LIGHT AVERAGE HIGH", False)
                if t_avg > 30:
                    api.startpwm("D3", 2000, 80)
                lights = []
                temps = []
                humis = []
                count = 0
            light_text = api.baoliuxiaoshu(light, 2)
            temp_text = api.baoliuxiaoshu(temp, 2)
            humi_text = api.baoliuxiaoshu(humi, 2)
            current = api.pin_jie("L:", light_text, " T:", temp_text, " H:", humi_text)
            api.senduart(current)
            api.senduart("\r\n")
            api.sendble(current)
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(current, 0, 0)
                api.showlcd(saved, 1, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
