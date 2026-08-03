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
api.gpio(1)
api.pwm(1)
api.fengmingqi(1)
api.i2c(1)
api.spi(1)
api.lcd(1)
api.uart(1)
api.ble(1, "server", "Uniknect_BLE_DEMO")
api.cunchu(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}
    key_event = None
    adc_samples = []
    count = 0
    uart_rx = None
    ble_rx = None
    report_cmd = False
    saved = ""

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        key_event = api.readanjian()
        key_adc = api.readanjianadc()
        uart_rx = api.readuarttext()
        ble_rx = api.readbledata()
        u_report = api.wenbenbaohan(uart_rx, "REPORT")
        b_report = api.wenbenbaohan(ble_rx, "REPORT")
        report_cmd = api.luoji(u_report, "or", b_report)
        if report_cmd == True:
            saved = api.readfile("SD:q07_diag.txt", 1024)
            api.senduart(saved)
            api.senduart("\r\n")
            api.sendble(saved)
            api.showlcdtemp(saved, 10000, 0, 0)
        if key_event and key_event[0] == "up" and key_event[1] == "press":
            api.startpwm("D3", 1000, 25)
        if key_event and key_event[0] == "down" and key_event[1] == "press":
            api.startpwm("D3", 4000, 75)
        if key_event and key_event[0] == "center" and key_event[1] == "press":
            api.stoppwm()
        if key_event and key_event[0] == "left" and key_event[1] == "press":
            api.setgpio("D3", 1)
        if key_event and key_event[0] == "right" and key_event[1] == "press":
            api.setgpio("D3", 0)
        if key_event and key_event[0] == "user" and key_event[1] == "press":
            api.beep()
            api.writefile("SD:q07_diag.txt", diag_line)
        adc_samples.append(key_adc)
        count += 1
        if count >= 6:
            ordered = api.shuzipaixu(adc_samples, False)
            adc_min = api.zuixiao(adc_samples)
            adc_max = api.zuidazhi(adc_samples)
            adc_avg = api.pingjunzhi(adc_samples)
            saved = api.pin_jie("ADC:", ordered, " AVG:", adc_avg, "", "")
            api.writefile("SD:q07_adc.txt", saved)
            adc_samples = []
            count = 0
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            gpio_value = api.readgpio("D3")
            i2c_addrs = api.scani2c()
            spi_result = api.sendspi("Q07_BUS")
            adc_text = api.baoliuxiaoshu(key_adc, 2)
            diag_line = api.pin_jie("GPIO:", gpio_value, " ADC:", adc_text, " I2C:", i2c_addrs)
            spi_line = api.pin_jie("SPI:", spi_result, "", "", "", "")
            api.senduart(diag_line)
            api.senduart("\r\n")
            api.sendble(diag_line)
            api.senduart(spi_line)
            api.senduart("\r\n")
            api.sendble(spi_line)
            if not api.lcdtempactive():
                api.clearlcd()
                api.showlcd(diag_line, 0, 0)
                api.showlcd(spi_line, 1, 0)
                api.showlcd(saved, 2, 0)

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
