# -*- coding: utf-8 -*-
import easy_api as api


# 下面为参数区：比赛现场通常只需要改这里的数字。
DISPLAY_CYCLES = None      # 慢刷新次数；None 表示一直运行，不自动停止。
BUTTON_POLL_MS = 20        # 快轮询间隔，单位 ms；按键和 GPIO 要频繁检查，短按才不容易漏掉。
SENSOR_REFRESH_MS = 1000   # 慢刷新间隔，单位 ms；传感器、LCD、整页串口输出不用每 20ms 都刷新。
UART_ID = 2                # UART2；请按板卡丝印/原理图连接 TX 和 RX。
UART_BAUDRATE = 115200     # 串口波特率，需要和串口助手一致。
UART_TIMEOUT_MS = 1000     # 串口读取超时，单位 ms。


# 下面为模块启停区：1=开启，0=关闭；直接调用 easy_api，不再套 USE_xxx 开关。
api.init()                 # 初始化系统；会准备 easy_api 内部状态。
api.led(1)                 # LED；开启后可用 api.setled("red", 1) 控制红灯。
api.anjian(1)              # 按键；开启后可用 api.readanjian() / api.waitanjian()。
api.guangmin(1)            # 光敏 ADC；开启后可用 api.readguangmin()。
api.i2c(1)                 # I2C 总线；温湿度、加速度等 I2C 传感器会用到。
api.wenhumi(1)             # 温湿度 AHT20；开启后可用 api.readwendu() / api.readshidu()。
api.jiasudu(1)             # 三轴加速度 LIS2DH12；开启后可用 api.readx() / api.readyaxis() / api.readz()。
api.gpio(1)                # GPIO；需要按题目接线，可用 api.readgpio("D3") / api.setgpio(...)。
api.timer(1)               # 定时器；开启后可用 api.after(...) / api.every(...)。
api.pwm(1)                 # PWM；需要配置输出脚，可用 api.startpwm(...)。
api.fengmingqi(1)          # 蜂鸣器；需要在 config.py 配置蜂鸣器引脚。
api.lcd(1)                 # LCD；开启后可用 api.clearlcd() / api.showlcd(...)。
api.spi(1)                 # SPI；做回环测试时需要 MOSI 接 MISO。
api.uart(1)                # TTL UART；需要 TX/RX 交叉连接或接串口工具。
api.rs232(1)               # RS232；必须外接 RS232 电平转换模块。
api.rs485(1)               # RS485；必须外接 RS485 模块并配置方向控制脚。
api.cunchu(1)              # 存储；开启后可用 api.writefile(...) / api.readfile(...)。
api.yinpin(1)              # 音频；需要确认音频硬件后再使用录音/播放接口。
api.hmi(1)                 # HMI；LCD + 按键组合菜单能力。
api.lte(1)                 # 4G/LTE；开启后可用 api.readlte() 读取状态。
api.ble(1)                 # BLE；开启后可用 api.readble() / api.sendble(...)。
api.gnss(1)                # GNSS；开启后可用 api.readgnsslat() / api.readgnsslon()。
api.lbs(1)                 # LBS 基站定位；GNSS 没有坐标时可用作备用定位。

api.setuart(UART_ID, UART_BAUDRATE, UART_TIMEOUT_MS)


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_lat_lon_key(key):
    if key is None:
        return False
    key = str(key).lower()
    return key in ("lat", "latitude", "lon", "longitude")


def format_value(value, key=None):
    """Lat/Lon 保留完整值；其它数字统一两位小数。"""
    if is_number(value):
        if is_lat_lon_key(key):
            return value
        return "{:.2f}".format(value)
    if isinstance(value, dict):
        items = []
        for item_key, item_value in value.items():
            items.append("{}:{}".format(item_key, format_value(item_value, item_key)))
        return "{" + ", ".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(str(format_value(item)) for item in value) + "]"
    return value


def main():
    loop = 0
    sensor_timer = 0
    key_adc_at_press = {}  # 记录按下瞬间 ADC，避免短按松手后只看到 65535。

    while DISPLAY_CYCLES is None or loop < DISPLAY_CYCLES:
        # 快轮询区：每 20ms 执行一次。
        # 五向按键不能放在 1000ms 慢刷新里，因为用户短按可能只有几十到几百毫秒；
        # 如果 1 秒才读一次，程序很容易刚好错过按下和松开的过程。
        # readanjian() 不会卡住程序，适合放在主循环最前面高频检查。
        event = api.readanjian()
        if event:
            name, action = event
            current_adc = api.readanjianadc()
            if action == "press":
                key_adc_at_press[name] = current_adc
            if action not in ("short", "long", "repeat"):
                # press/release 是底层状态变化；比赛展示只输出已经消抖后的稳定动作。
                api.delay(BUTTON_POLL_MS)
                continue
            event_adc = key_adc_at_press.get(name, current_adc)
            api.senduart("KEY:")
            api.senduart(name)
            api.senduart(" ")
            api.senduart(action)
            api.senduart(" ADC:")
            api.senduart(format_value(event_adc))
            api.senduart("\r\n")

            # 示例：上键点亮红灯，下键关闭红灯；只响应消抖后的 short/long/repeat。
            if name == "up" and action in ("short", "long", "repeat"):
                api.setled("red", 1)
                api.senduart("up red on\r\n")

            if name == "down" and action in ("short", "long", "repeat"):
                api.setled("red", 0)
                api.senduart("down red off\r\n")

        # GPIO 也适合放在快轮询区；这里用 D3 做示例，比赛时按题目要求改成实际引脚。
        if api.readgpio("D3") == 1:
            api.setled("red", 1)
            api.senduart("D3 high red on\r\n")

        sensor_timer += BUTTON_POLL_MS

        # 慢刷新区：每 1000ms 执行一次。
        # 传感器读取、LCD 刷屏和整页串口输出比较慢，放这里可以避免拖慢按键响应。
        if sensor_timer >= SENSOR_REFRESH_MS:
            sensor_timer = 0
            loop += 1

            # 以下为可能的轮询读取部分
            wendu = api.readwendu()
            shidu = api.readshidu()
            guangmin_value = api.readguangmin()
            x = api.readx()
            y = api.readyaxis()
            z = api.readz()
            uart_read_text = api.readuart()

            lte_read_text = api.readlte()
            ble_read_text = api.readble()
            location_data = api.readlocation()
            location_source = location_data.get("source") if location_data else "NONE"
            lat_text = location_data.get("latitude") if location_data else None
            lon_text = location_data.get("longitude") if location_data else None

            # 除 Lat/Lon 以外，数值显示统一保留两位小数；Lat/Lon 保留原始完整值。
            guangmin_text = format_value(guangmin_value)
            wendu_text = format_value(wendu)
            shidu_text = format_value(shidu)
            x_text = format_value(x)
            y_text = format_value(y)
            z_text = format_value(z)
            uart_text = format_value(uart_read_text)
            lte_text = format_value(lte_read_text)
            ble_text = format_value(ble_read_text)

            # 以下为可能的轮询 LCD 显示部分：每次刷新前先清屏，避免上一页较长文字残留。
            api.clearlcd()
            api.showlcd("Light:", 0, 0)
            api.showlcd(guangmin_text, 0, 7)
            api.showlcd("T:", 1, 0)
            api.showlcd(wendu_text, 1, 3)
            api.showlcd("H:", 2, 0)
            api.showlcd(shidu_text, 2, 3)
            api.showlcd("x:", 3, 0)
            api.showlcd(x_text, 3, 3)
            api.showlcd("y:", 4, 0)
            api.showlcd(y_text, 4, 3)
            api.showlcd("z:", 5, 0)
            api.showlcd(z_text, 5, 3)
            api.showlcd("Lat:", 6, 0)
            api.showlcd(lat_text, 6, 5)
            api.showlcd("Lon:", 7, 0)
            api.showlcd(lon_text, 7, 5)

            # 以下为可能的轮询串口发送部分：标题和值分开发，更适合零基础用户照着改。
            api.senduart("Light:")
            api.senduart(guangmin_text)
            api.senduart(" T:")
            api.senduart(wendu_text)
            api.senduart(" H:")
            api.senduart(shidu_text)
            api.senduart(" x:")
            api.senduart(x_text)
            api.senduart(" y:")
            api.senduart(y_text)
            api.senduart(" z:")
            api.senduart(z_text)
            api.senduart(" LOC:")
            api.senduart(location_source)
            api.senduart(" Lat:")
            api.senduart(lat_text)
            api.senduart(" Lon:")
            api.senduart(lon_text)
            api.senduart(" UART:")
            api.senduart(uart_text)
            api.senduart(" LTE:")
            api.senduart(lte_text)
            api.senduart(" BLE:")
            api.senduart(ble_text)
            api.senduart("\r\n")

        api.delay(BUTTON_POLL_MS)


if __name__ == "__main__":
    main()
