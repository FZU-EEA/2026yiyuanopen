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
api.gpio(1)
api.pwm(1)
api.spi(1)
api.i2c(1)
api.uart(1)
api.lcd(1)
api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        gpio_value = api.readgpio("D3")
        if gpio_value == 1:
            api.startpwm("D2", 1000, 50)
            spi_fast = api.sendspi("FAST_H")
            api.senduart("GPIO:H\r\n")
        if gpio_value == 0:
            api.stoppwm()
            api.senduart("GPIO:L\r\n")
        sensor_timer += BUTTON_POLL_MS

        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1
            i2c_addrs = api.scani2c()
            spi_result = api.sendspi("SLOW_PING")
            line_i2c = api.pin_jie("I2C:", i2c_addrs, "", "", "", "")
            line_spi = api.pin_jie("SPI:", spi_result, "", "", "", "")
            api.clearlcd()
            api.showlcd(line_i2c, 0, 0)
            api.showlcd(line_spi, 1, 0)
            api.senduart(line_i2c)
            api.senduart(" ")
            api.senduart(line_spi)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
