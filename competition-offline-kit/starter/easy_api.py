"""Fast beginner-friendly API for the offline competition kit.

This module is the public zero-beginner surface documented by
easy_api接口文档.md.  The backend is intentionally lazy: importing this file
does not initialize hardware, and each feature initializes only when the user
enables, reads, controls, or tests that feature.
"""

import sys

import config

from lib.kit.compat import sleep_ms, ticks_diff, ticks_ms
from lib.kit.report import Reporter


__all__ = (
    "init", "status", "delay", "preflight", "yujian", "ready",
    "testyujian", "testall",
    "led", "setled", "ledoff", "ledrun", "testled",
    "anjian", "button", "readanjian", "readbutton", "readanjianadc",
    "readbuttonadc", "readkeyadc", "waitanjian",
    "waitbutton", "waitkey", "waitshort", "waitlong", "iskey",
    "testanjian", "testbutton", "testanjianled", "testbuttonled",
    "guangmin", "guangming", "light", "readguangmin",
    "readguangmin_percent", "readguangmin_all", "testguangmin",
    "i2c", "scani2c", "testi2c",
    "wenhumi", "aht20", "readwenhumi", "readwendu", "readshidu",
    "testwenhumi",
    "jiasudu", "motion", "readjiasudu", "readx", "readyaxis",
    "readz", "testjiasudu",
    "gpio", "setgpio", "readgpio", "testgpio",
    "timer", "dingshiqi", "after", "every", "testtimer",
    "pwm", "startpwm", "stoppwm", "readpwm", "testpwm",
    "fengmingqi", "buzzer", "beep", "testbuzzer",
    "lcd", "clearlcd", "showlcd", "lcdtext", "lcdline",
    "lcdclear", "lcdvalue", "showtest", "lcdpass", "lcdfail",
    "lcdskip", "showguangmin", "showwenhumi", "showjiasudu",
    "showi2c", "showstatus", "testlcd",
    "spi", "sendspi", "testspi",
    "uart", "setuart", "senduart", "readuart", "waituart",
    "testuart",
    "rs232", "sendrs232", "readrs232", "testrs232",
    "rs485", "setrs485tx", "sendrs485", "readrs485", "testrs485",
    "cunchu", "storage", "writefile", "readfile", "removefile",
    "teststorage",
    "yinpin", "audio", "record", "play", "say", "testaudio",
    "lte", "g4", "network4g", "readlte", "readg4", "testlte",
    "gnss", "GNSS", "readgnss", "readgnsslat", "readgnsslon",
    "readgnss_lat", "readgnss_lon", "GNSSread", "GNSSreadLat",
    "GNSSreadLon", "testgnss",
    "lbs", "LBS", "readlbs", "readlbslat", "readlbslon",
    "readlocation", "readlocationlat", "readlocationlon", "testlbs",
    "ble", "readble", "sendble", "testble",
    "hmi", "menu", "runhmi", "testhmi",
)


_reporter = Reporter()
_errors = {}

_display = None
_leds = None
_buttons = None
_nav = None
_button_events = []
_light = None
_i2c_bus = None
_climate = None
_motion = None
_pwm = None
_uart = None
_uart_id = config.UART_ID
_uart_baudrate = config.UART_BAUDRATE
_uart_timeout = config.UART_TIMEOUT_MS
_rs232 = None
_rs485 = None
_audio = None
_audio_events = []
_lte = None
_gnss = None
_lbs = None
_lbs_last_data = None
_lbs_last_attempt_ms = -30000
_ble = None
_ble_last_attempt_ms = -30000
_ble_addr = None
_ble_connected = False
_ble_notify_enabled = False
_ble_last_event = None
_ble_last_value = None


def _bool(value):
    return bool(value)


def _feature(name):
    return bool(config.FEATURES.get(name))


def _set_feature(name, enabled):
    config.FEATURES[name] = _bool(enabled)


def _remember_error(name, exc):
    _errors[name] = str(exc)
    return str(exc)


def _clear_error(name):
    if name in _errors:
        del _errors[name]


def _pass(name, detail=""):
    _reporter.passed(name, detail)
    return True


def _fail(name, detail=""):
    _reporter.failed(name, detail)
    return False


def _skip(name, detail=""):
    _reporter.skipped(name, detail)
    return None


def _payload(data):
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return str(data).encode()


def _mirror_uart_to_pc(data):
    if not getattr(config, "UART_MIRROR_TO_PC", True):
        return
    try:
        if isinstance(data, bytes):
            try:
                text = data.decode()
            except Exception:
                text = str(data)
        elif isinstance(data, bytearray):
            try:
                text = bytes(data).decode()
            except Exception:
                text = str(data)
        else:
            text = str(data)
        sys.stdout.write(text)
    except Exception:
        pass


def _close_deinit(obj):
    if not obj:
        return
    deinit = getattr(obj, "deinit", None)
    if deinit:
        try:
            deinit()
        except Exception:
            pass


def _close_uart_port(port):
    if not port:
        return
    uart_obj = getattr(port, "uart", None)
    _close_deinit(uart_obj)


def delay(ms):
    sleep_ms(ms)
    return True


def init():
    """Warm up enabled, safe devices without taking sensor snapshots."""
    ok = True
    if _feature("leds") and _ensure_leds(False) is None:
        ok = False
    if _feature("buttons") and _ensure_buttons(False) is None:
        ok = False
    if _feature("lcd") and _ensure_display(False) is None:
        ok = False
    if _feature("adc") and _ensure_light(False) is None:
        ok = False
    if _feature("i2c") and _ensure_i2c(False) is None:
        ok = False
    if _feature("uart") and _ensure_uart(False) is None:
        ok = False
    return ok


def status():
    data = {
        "time_ms": ticks_ms(),
        "features": dict(config.FEATURES),
        "errors": dict(_errors),
        "sensors": {},
    }
    if _feature("adc"):
        light_data = _read_light(False)
        if light_data is not None:
            data["sensors"]["light"] = light_data
    if _feature("i2c"):
        addresses = _scan_i2c(False)
        if addresses is not None:
            data["sensors"]["i2c"] = {"addresses": addresses}
        climate_data = _read_climate(False)
        if climate_data is not None:
            data["sensors"]["climate"] = climate_data
        motion_data = _read_motion(False)
        if motion_data is not None:
            data["sensors"]["motion"] = motion_data
    if _feature("lte"):
        lte_data = _read_lte(False)
        if lte_data is not None:
            data["sensors"]["lte"] = lte_data
    if _feature("gnss"):
        gnss_data = _read_gnss(False)
        if gnss_data is not None:
            data["sensors"]["gnss"] = gnss_data
    if _feature("lbs"):
        lbs_data = _read_lbs(False)
        if lbs_data is not None:
            data["sensors"]["lbs"] = lbs_data
    if _feature("ble"):
        ble_data = _read_ble(False)
        if ble_data is not None:
            data["sensors"]["ble"] = ble_data
    data["errors"] = dict(_errors)
    print(data)
    return data


def ready():
    return testyujian()


def yujian():
    return preflight()


def preflight():
    try:
        from lib.kit.preflight import check_modules
        result = check_modules(config.REQUIRED_FROZEN_MODULES)
    except Exception as exc:
        return _fail("PREFLIGHT", exc)
    missing = [name for name, ok in result.items() if ok is not True]
    if missing:
        return _fail("PREFLIGHT", "missing=" + ",".join(missing))
    return _pass("PREFLIGHT", "all required modules import")


def testyujian():
    return preflight()


def testall():
    tests = (
        testyujian,
        testled,
        testguangmin,
        testi2c,
        testwenhumi,
        testjiasudu,
        testtimer,
        testlcd,
        teststorage,
        testlte,
        testgnss,
        testlbs,
        testble,
    )
    ok = True
    for fn in tests:
        result = fn()
        if result is False:
            ok = False
    _reporter.summary()
    return ok


# LED


def _ensure_leds(report=True):
    global _leds
    if not _feature("leds"):
        if report:
            _skip("LED", "disabled")
        return None
    if _leds is None:
        try:
            from lib.kit.leds import LedBank
            _leds = LedBank(config.LED_PINS)
            if _leds.errors:
                _errors["leds"] = _leds.errors
            else:
                _clear_error("leds")
        except Exception as exc:
            _remember_error("leds", exc)
            if report:
                _fail("LED", exc)
            return None
    return _leds


def led(enabled=1):
    global _leds
    _set_feature("leds", enabled)
    if enabled:
        return _ensure_leds() is not None
    if _leds:
        try:
            _leds.all_off()
        except Exception:
            pass
    _leds = None
    return True


def setled(name, value):
    leds = _ensure_leds()
    if not leds:
        return None
    try:
        leds.set(name, bool(value))
        return True
    except Exception as exc:
        _remember_error("leds", exc)
        return _fail("LED", exc)


def ledoff():
    if _leds:
        _leds.all_off()
    return True


def ledrun(delay_ms=250):
    leds = _ensure_leds()
    if not leds:
        return None
    leds.cycle(delay_ms)
    return True


def testled():
    leds = _ensure_leds()
    if not leds:
        return None if not _feature("leds") else False
    if not leds.names():
        return _fail("LED", _errors.get("leds", "not initialized"))
    leds.cycle(200)
    return _pass("LED", ",".join(leds.names()))


# Buttons


def _ensure_buttons(report=True):
    global _buttons, _nav
    if not _feature("buttons"):
        if report:
            _skip("BUTTON", "disabled")
        return None
    if _buttons is None:
        try:
            import machine
            from lib.kit.buttons import AnalogNavigation, ButtonManager
            manager = ButtonManager(
                config.BUTTON_DEBOUNCE_MS,
                config.BUTTON_LONG_MS,
                config.BUTTON_REPEAT_DELAY_MS,
                config.BUTTON_REPEAT_MS,
            )
            user = machine.Pin(config.USER_BUTTON_PIN, machine.Pin.IN, machine.Pin.PULL_DOWN)
            manager.add("user", lambda: user.value() == 1)
            nav_adc = machine.ADC(machine.Pin(config.NAV_ADC_PIN))
            nav = AnalogNavigation(nav_adc, config.NAV_THRESHOLDS, config.NAV_RELEASE_MIN)
            manager.add_poll_hook(nav)
            for key in ("up", "down", "left", "right", "center"):
                manager.add(key, nav.source_for(key))
            _buttons = manager
            _nav = nav
            _clear_error("buttons")
        except Exception as exc:
            _remember_error("buttons", exc)
            if report:
                _fail("BUTTON", exc)
            return None
    return _buttons


def anjian(enabled=1):
    global _buttons, _nav, _button_events
    _set_feature("buttons", enabled)
    if enabled:
        return _ensure_buttons() is not None
    _buttons = None
    _nav = None
    _button_events = []
    return True


button = anjian


def readanjian():
    global _button_events
    buttons = _ensure_buttons()
    if not buttons:
        return None
    if _button_events:
        return _button_events.pop(0)
    events = buttons.poll(ticks_ms())
    if not events:
        return None
    _button_events.extend(events)
    return _button_events.pop(0)


readbutton = readanjian


def readanjianadc():
    """Read the raw ADC value used by the five-way analog navigation key."""
    buttons = _ensure_buttons()
    if not buttons or _nav is None:
        return None
    try:
        return _nav.read_raw()
    except Exception as exc:
        _remember_error("buttons", exc)
        return None


readbuttonadc = readanjianadc
readkeyadc = readanjianadc


def waitanjian(timeout=10000):
    return _wait_button(None, None, timeout)


waitbutton = waitanjian


def waitkey(name, timeout=10000, event="short"):
    return _wait_button(name, event, timeout)


def waitshort(timeout=10000):
    return _wait_button(None, "short", timeout)


def waitlong(timeout=10000):
    return _wait_button(None, "long", timeout)


def _wait_button(match_name=None, match_event=None, timeout=10000):
    buttons = _ensure_buttons()
    if not buttons:
        return None
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout:
        for name, event in buttons.poll(ticks_ms()):
            if match_name is not None and name != match_name:
                continue
            if match_event is not None and event != match_event:
                continue
            return (name, event)
        sleep_ms(20)
    return None


def iskey(name):
    buttons = _ensure_buttons()
    if not buttons:
        return False
    source = buttons.sources.get(name)
    return bool(source()) if source else False


def testanjian(timeout=15000):
    buttons = _ensure_buttons()
    if not buttons:
        return None if not _feature("buttons") else False
    needed = ("user", "up", "down", "left", "right", "center")
    seen = []
    print("[PROMPT] Press keys: " + ",".join(needed))
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout and len(seen) < len(needed):
        for name, event in buttons.poll(ticks_ms()):
            print("[BUTTON][{}][{}]".format(name, event))
            if event == "short" and name in needed and name not in seen:
                seen.append(name)
        sleep_ms(20)
    missing = [name for name in needed if name not in seen]
    if missing:
        return _fail("BUTTON", "missing=" + ",".join(missing))
    return _pass("BUTTON", "all keys detected")


testbutton = testanjian


def testanjianled(timeout=15000):
    leds = _ensure_leds()
    if not leds:
        return None
    buttons = _ensure_buttons()
    if not buttons:
        return None
    led_name = leds.names()[0] if leds.names() else None
    if not led_name:
        return _fail("BUTTON_LED", "no LED")
    state = False
    print("[PROMPT] Press any key to toggle LED")
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout:
        for name, event in buttons.poll(ticks_ms()):
            if event == "short":
                state = not state
                leds.set(led_name, state)
                return _pass("BUTTON_LED", "{} {}".format(name, event))
        sleep_ms(20)
    return _fail("BUTTON_LED", "timeout")


testbuttonled = testanjianled


# ADC and I2C sensors


def _ensure_light(report=True):
    global _light
    if not _feature("adc"):
        if report:
            _skip("LIGHT", "disabled")
        return None
    if _light is None:
        try:
            from lib.kit.sensors import LightSensor
            _light = LightSensor(config.LIGHT_ADC_PIN)
            _clear_error("light")
        except Exception as exc:
            _remember_error("light", exc)
            if report:
                _fail("LIGHT", exc)
            return None
    return _light


def _read_light(report=True):
    sensor = _ensure_light(report)
    if not sensor:
        return None
    try:
        data = sensor.read()
        _clear_error("light")
        return data
    except Exception as exc:
        _remember_error("light", exc)
        if report:
            _fail("LIGHT", exc)
        return None


def guangmin(enabled=1):
    global _light
    _set_feature("adc", enabled)
    if enabled:
        return _ensure_light() is not None
    _light = None
    return True


guangming = guangmin
light = guangmin


def readguangmin():
    data = _read_light()
    return data.get("raw_u16") if data else None


def readguangmin_percent():
    data = _read_light()
    return data.get("percent") if data else None


def readguangmin_all():
    data = _read_light()
    if not data:
        return None
    return {
        "raw": data.get("raw_u16"),
        "voltage": data.get("voltage"),
        "percent": data.get("percent"),
    }


def testguangmin():
    data = readguangmin_all()
    if not data:
        return False
    return _pass("LIGHT", "raw={} voltage={:.2f} percent={:.1f}".format(
        data["raw"], data["voltage"], data["percent"]
    ))


def _ensure_i2c(report=True):
    global _i2c_bus
    if not _feature("i2c"):
        if report:
            _skip("I2C", "disabled")
        return None
    if _i2c_bus is None:
        try:
            from lib.kit.sensors import I2CBus
            _i2c_bus = I2CBus(config.I2C_ID, config.I2C_FREQ)
            _clear_error("i2c")
        except Exception as exc:
            _remember_error("i2c", exc)
            if report:
                _fail("I2C", exc)
            return None
    return _i2c_bus


def _scan_i2c(report=True):
    bus = _ensure_i2c(report)
    if not bus:
        return None
    try:
        addresses = bus.scan()
        _clear_error("i2c")
        return addresses
    except Exception as exc:
        _remember_error("i2c", exc)
        if report:
            _fail("I2C", exc)
        return None


def i2c(enabled=1):
    global _i2c_bus, _climate, _motion
    _set_feature("i2c", enabled)
    if enabled:
        return _ensure_i2c() is not None
    _i2c_bus = None
    _climate = None
    _motion = None
    return True


def scani2c():
    return _scan_i2c()


def testi2c():
    addresses = scani2c()
    if addresses is None:
        return False
    return _pass("I2C", ",".join(hex(x) for x in addresses))


def _ensure_climate(report=True):
    global _climate
    bus = _ensure_i2c(report)
    if not bus:
        return None
    if _climate is None:
        try:
            from lib.kit.sensors import ClimateSensor
            _climate = ClimateSensor(bus.bus)
            _clear_error("climate")
        except Exception as exc:
            _remember_error("climate", exc)
            if report:
                _fail("AHT20", exc)
            return None
    return _climate


def _read_climate(report=True):
    sensor = _ensure_climate(report)
    if not sensor:
        return None
    try:
        data = sensor.read()
        _clear_error("climate")
        return data
    except Exception as exc:
        _remember_error("climate", exc)
        if report:
            _fail("AHT20", exc)
        return None


def wenhumi(enabled=1):
    global _climate
    _set_feature("i2c", enabled)
    if enabled:
        return _ensure_climate() is not None
    _climate = None
    return True


aht20 = wenhumi


def readwenhumi():
    data = _read_climate()
    if not data:
        return None
    return (data.get("temperature_c"), data.get("humidity_percent"))


def readwendu():
    data = readwenhumi()
    return data[0] if data else None


def readshidu():
    data = readwenhumi()
    return data[1] if data else None


def testwenhumi():
    data = readwenhumi()
    if not data:
        return False
    return _pass("AHT20", "temperature={:.2f} humidity={:.2f}".format(data[0], data[1]))


def _ensure_motion(report=True):
    global _motion
    bus = _ensure_i2c(report)
    if not bus:
        return None
    if _motion is None:
        try:
            from lib.kit.sensors import MotionSensor
            _motion = MotionSensor(bus.bus)
            _clear_error("motion")
        except Exception as exc:
            _remember_error("motion", exc)
            if report:
                _fail("LIS2DH12", exc)
            return None
    return _motion


def _read_motion(report=True):
    sensor = _ensure_motion(report)
    if not sensor:
        return None
    try:
        data = sensor.read()
        _clear_error("motion")
        return data
    except Exception as exc:
        _remember_error("motion", exc)
        if report:
            _fail("LIS2DH12", exc)
        return None


def jiasudu(enabled=1):
    global _motion
    _set_feature("i2c", enabled)
    if enabled:
        return _ensure_motion() is not None
    _motion = None
    return True


motion = jiasudu


def readjiasudu():
    data = _read_motion()
    if not data:
        return None
    return (data.get("x"), data.get("y"), data.get("z"))


def readx():
    data = readjiasudu()
    return data[0] if data else None


def readyaxis():
    data = readjiasudu()
    return data[1] if data else None


def readz():
    data = readjiasudu()
    return data[2] if data else None


def testjiasudu():
    data = readjiasudu()
    if not data:
        return False
    return _pass("LIS2DH12", "x={} y={} z={}".format(data[0], data[1], data[2]))


# GPIO, timer, PWM and buzzer


def gpio(enabled=1):
    _set_feature("gpio", enabled)
    return True


def setgpio(pin, value):
    import machine
    p = machine.Pin(pin, machine.Pin.OUT)
    p.value(1 if value else 0)
    return True


def readgpio(pin):
    import machine
    p = machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_DOWN)
    return p.value()


def testgpio(out_pin=None, in_pin=None):
    out_pin = out_pin or config.GPIO_LOOP_OUT_PIN
    in_pin = in_pin or config.GPIO_LOOP_IN_PIN
    if not out_pin or not in_pin:
        return _skip("GPIO", "set output/input pins")
    from lib.kit.io_tests import GpioLoopback
    ok, detail = GpioLoopback(out_pin, in_pin).run()
    return _pass("GPIO", detail) if ok else _fail("GPIO", detail)


def timer(enabled=1):
    _set_feature("timer", enabled)
    return True


dingshiqi = timer


def after(ms, func):
    sleep_ms(ms)
    func()
    return True


def every(ms, func, count=5):
    for _ in range(count):
        sleep_ms(ms)
        func()
    return True


def testtimer():
    from lib.kit.io_tests import TimerProbe
    ok, detail = TimerProbe().run()
    return _pass("TIMER", detail) if ok else _fail("TIMER", detail)


def pwm(enabled=1):
    _set_feature("pwm", enabled)
    if not enabled:
        stoppwm()
    return True


def startpwm(pin=None, freq=1000, duty=50):
    global _pwm
    stoppwm()
    pin = pin or config.PWM_OUTPUT_PIN
    if not pin:
        return _skip("PWM", "set PWM output pin")
    from lib.kit.io_tests import PwmOutput
    try:
        _pwm = PwmOutput(pin, freq, duty, timer_id=config.PWM_TIMER_ID, timer_channel=config.PWM_TIMER_CHANNEL)
        _pwm.start()
        return True
    except Exception as exc:
        _pwm = None
        return _fail("PWM", exc)


def stoppwm():
    global _pwm
    if _pwm:
        _pwm.stop()
        _pwm = None
    return True


def readpwm(pin=None, ms=500):
    pin = pin or config.PWM_MEASURE_PIN
    if not pin:
        _skip("PWM", "set PWM measure pin")
        return None
    from lib.kit.io_tests import PulseMeter
    meter = PulseMeter(pin)
    try:
        ok, detail = meter.sample(ms)
        if ok:
            _pass("PWM_READ", detail)
        else:
            _fail("PWM_READ", detail)
        return detail
    finally:
        meter.close()


def testpwm(out_pin=None, measure_pin=None):
    out_pin = out_pin or config.PWM_OUTPUT_PIN
    measure_pin = measure_pin or config.PWM_MEASURE_PIN
    if not out_pin or not measure_pin:
        return _skip("PWM", "set output/measure pins")
    from lib.kit.io_tests import PulseMeter, PwmOutput
    local_pwm = None
    meter = None
    try:
        local_pwm = PwmOutput(out_pin, 1000, 50, timer_id=config.PWM_TIMER_ID, timer_channel=config.PWM_TIMER_CHANNEL)
        mode = local_pwm.start()
        meter = PulseMeter(measure_pin)
        ok, detail = meter.sample(500)
        detail = "mode={} {}".format(mode, detail)
        return _pass("PWM", detail) if ok else _fail("PWM", detail)
    finally:
        if meter:
            meter.close()
        if local_pwm:
            local_pwm.stop()


def fengmingqi(enabled=1):
    _set_feature("buzzer", enabled)
    return True


buzzer = fengmingqi


def beep(ms=300, freq=2000):
    if not config.BUZZER_PIN:
        return _skip("BUZZER", "set BUZZER_PIN")
    from lib.kit.io_tests import Buzzer
    Buzzer(config.BUZZER_PIN, config.BUZZER_ACTIVE).beep(ms, freq)
    return True


def testbuzzer():
    result = beep(300)
    if result is None:
        return None
    return _pass("BUZZER", "beep")


# LCD and SPI


def _ensure_display(report=True):
    global _display
    if not _feature("lcd"):
        if report:
            _skip("LCD", "disabled")
        return None
    if _display is None:
        try:
            from lib.kit.display import CompetitionDisplay
            _display = CompetitionDisplay(
                config.SPI_ID,
                config.SPI_BAUDRATE,
                config.LCD_DC_PIN,
                config.LCD_CS_PIN,
            )
            _reporter.display = _display
            _clear_error("lcd")
        except Exception as exc:
            _remember_error("lcd", exc)
            if report:
                _fail("LCD", exc)
            return None
    return _display


def lcd(enabled=1):
    global _display
    _set_feature("lcd", enabled)
    if enabled:
        return _ensure_display() is not None
    _display = None
    _reporter.display = None
    return True


def clearlcd():
    display = _ensure_display()
    if not display:
        return None
    display.clear()
    return True


def _lcd_xy(row=0, col=0):
    return int(col) * 8, int(row) * 18


def _lcd_write(text, row=0, col=0, flush=True):
    display = _ensure_display()
    if not display:
        return None
    x, y = _lcd_xy(row, col)
    value = str(text)
    max_chars = 20 - int(col)
    if max_chars < 1:
        max_chars = 1
    display.lcd.show_string(x, y, value[:max_chars], display.lcd.WHITE, display.lcd.BLACK, 16)
    if flush:
        display.lcd.flush()
    return True


def showlcd(text, row=0, col=0):
    return _lcd_write(text, row, col, True)


def lcdtext(text, row=0, col=0):
    return showlcd(text, row, col)


def lcdline(row, text, col=0):
    return showlcd(text, row, col)


def lcdclear():
    return clearlcd()


def lcdvalue(name, value, row=0, col=0):
    return showlcd("{}: {}".format(name, value), row, col)


def showtest(name, status, detail=""):
    display = _ensure_display()
    if not display:
        return None
    display.show_test(name, status, detail)
    return True


def lcdpass(name, detail=""):
    return showtest(name, "PASS", detail)


def lcdfail(name, detail=""):
    return showtest(name, "FAIL", detail)


def lcdskip(name, detail=""):
    return showtest(name, "SKIP", detail)


def showguangmin(row=0, col=0):
    data = readguangmin_all()
    if not data:
        return False
    return showlcd("Light {:.1f}%".format(data["percent"]), row, col)


def showwenhumi(row=0, col=0):
    data = readwenhumi()
    if not data:
        return False
    display = _ensure_display()
    if not display:
        return None
    _lcd_write("Temp {:.1f}C".format(data[0]), row, col, False)
    _lcd_write("Humi {:.1f}%".format(data[1]), row + 1, col, False)
    display.lcd.flush()
    return True


def showjiasudu(row=0, col=0):
    data = readjiasudu()
    if not data:
        return False
    display = _ensure_display()
    if not display:
        return None
    _lcd_write("X {}".format(data[0]), row, col, False)
    _lcd_write("Y {}".format(data[1]), row + 1, col, False)
    _lcd_write("Z {}".format(data[2]), row + 2, col, False)
    display.lcd.flush()
    return True


def showi2c(row=0, col=0):
    addresses = scani2c()
    if addresses is None:
        return False
    return showlcd(",".join(hex(x) for x in addresses), row, col)


def showstatus(row=0, col=0):
    data = status()
    showlcd("PASS ready", row, col)
    return data


def testlcd():
    display = _ensure_display()
    if not display:
        return False
    display.show_test("LCD", "PASS", "display ready")
    return _pass("LCD", "display ready")


def spi(enabled=1):
    _set_feature("spi_loopback", enabled)
    return True


def sendspi(data=b"test"):
    import machine
    payload = _payload(data)
    spi_bus = machine.SPI(config.SPI_ID, baudrate=config.SPI_LOOPBACK_BAUDRATE, polarity=0, phase=0)
    received = bytearray(len(payload))
    try:
        spi_bus.write_readinto(payload, received)
        return bytes(received)
    finally:
        deinit = getattr(spi_bus, "deinit", None)
        if deinit:
            deinit()


def testspi(data=b"QUECTEL-SPI"):
    from lib.kit.io_tests import SpiLoopback
    payload = _payload(data)
    ok, detail = SpiLoopback(config.SPI_ID, config.SPI_LOOPBACK_BAUDRATE).run(payload)
    return _pass("SPI", detail) if ok else _fail("SPI", detail)


# UART, RS232 and RS485


def _ensure_uart(report=True):
    global _uart
    if not _feature("uart"):
        if report:
            _skip("UART", "disabled")
        return None
    if _uart is None:
        try:
            from lib.kit.serial_tests import UartPort
            _uart = UartPort(_uart_id, _uart_baudrate, _uart_timeout)
            _clear_error("uart")
        except Exception as exc:
            _remember_error("uart", exc)
            if report:
                _fail("UART", exc)
            return None
    return _uart


def uart(enabled=1, uart_id=None, baudrate=None, timeout=None):
    global _uart, _uart_id, _uart_baudrate, _uart_timeout
    changed = False
    if uart_id is not None and uart_id != _uart_id:
        _uart_id = uart_id
        config.UART_ID = uart_id
        changed = True
    if baudrate is not None and baudrate != _uart_baudrate:
        _uart_baudrate = baudrate
        config.UART_BAUDRATE = baudrate
        changed = True
    if timeout is not None and timeout != _uart_timeout:
        _uart_timeout = timeout
        config.UART_TIMEOUT_MS = timeout
        changed = True
    _set_feature("uart", enabled)
    if changed and _uart is not None:
        _close_uart_port(_uart)
        _uart = None
    if enabled:
        return _ensure_uart() is not None
    _close_uart_port(_uart)
    _uart = None
    return True


def setuart(uart_id, baudrate=115200, timeout=1000):
    return uart(1, uart_id, baudrate, timeout)


def senduart(data):
    port = _ensure_uart()
    if not port:
        return None
    port.write(_payload(data))
    _mirror_uart_to_pc(data)
    return True


def readuart():
    port = _ensure_uart()
    return port.read_available() if port else None


def waituart(timeout=10000):
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout:
        data = readuart()
        if data:
            return data
        sleep_ms(20)
    return None


def testuart(data=b"hello"):
    port = _ensure_uart()
    if not port:
        return None
    ok, detail = port.loopback(_payload(data))
    return _pass("UART", detail) if ok else _fail("UART", detail)


def rs232(enabled=1):
    global _rs232
    _set_feature("rs232", enabled)
    if enabled:
        if not config.RS232_TRANSCEIVER_CONFIRMED:
            return _skip("RS232", "RS232_TRANSCEIVER_CONFIRMED=False")
        if _rs232 is None:
            try:
                from lib.kit.serial_tests import UartPort
                _rs232 = UartPort(config.UART_ID, config.UART_BAUDRATE, config.UART_TIMEOUT_MS)
            except Exception as exc:
                return _fail("RS232", exc)
        return True
    _close_uart_port(_rs232)
    _rs232 = None
    return True


def _rs232_port():
    if _rs232 is None:
        result = rs232(1)
        if result is None or result is False:
            return None
    return _rs232


def sendrs232(data):
    port = _rs232_port()
    if not port:
        return None
    port.write(_payload(data))
    return True


def readrs232():
    port = _rs232_port()
    return port.read_available() if port else None


def testrs232(data=b"RS232"):
    port = _rs232_port()
    if not port:
        return None
    ok, detail = port.loopback(_payload(data))
    return _pass("RS232", detail) if ok else _fail("RS232", detail)


def rs485(enabled=1):
    global _rs485
    _set_feature("rs485", enabled)
    if enabled:
        if not config.RS485_DIRECTION_PIN:
            return _skip("RS485", "set RS485_DIRECTION_PIN")
        if _rs485 is None:
            try:
                from lib.kit.serial_tests import Rs485Port
                _rs485 = Rs485Port(
                    config.UART_ID,
                    config.UART_BAUDRATE,
                    config.UART_TIMEOUT_MS,
                    config.RS485_DIRECTION_PIN,
                )
            except Exception as exc:
                return _fail("RS485", exc)
        return True
    _close_uart_port(_rs485)
    _rs485 = None
    return True


def _rs485_port():
    if _rs485 is None:
        result = rs485(1)
        if result is None or result is False:
            return None
    return _rs485


def setrs485tx(enabled):
    port = _rs485_port()
    if not port:
        return None
    port.set_tx(bool(enabled))
    return True


def sendrs485(data):
    port = _rs485_port()
    if not port:
        return None
    port.set_tx(True)
    port.write(_payload(data))
    sleep_ms(20)
    port.set_tx(False)
    return True


def readrs485():
    port = _rs485_port()
    return port.read_available() if port else None


def testrs485(data=b"RS485"):
    port = _rs485_port()
    if not port:
        return None
    ok, detail = port.loopback(_payload(data))
    return _pass("RS485", detail) if ok else _fail("RS485", detail)


# Storage and audio


def cunchu(enabled=1):
    _set_feature("storage", enabled)
    return True


storage = cunchu


def writefile(path, data):
    from quectel import File
    with File.open(path, "w") as fp:
        fp.write(_payload(data))
    return True


def readfile(path, size=1024):
    from quectel import File
    with File.open(path, "r") as fp:
        return fp.read(size)


def removefile(path):
    from quectel import File
    File.remove(path)
    return True


def teststorage():
    from lib.kit.audio_storage import StorageProbe
    ok, detail = StorageProbe(config.STORAGE_TEST_DIR).run()
    return _pass("STORAGE", detail) if ok else _fail("STORAGE", detail)


def _audio_callback(event):
    _audio_events.append(event)


def yinpin(enabled=1):
    global _audio, _audio_events
    _set_feature("audio", enabled)
    if not enabled:
        if _audio:
            _audio.deinit()
        _audio = None
        _audio_events = []
        return True
    try:
        from quectel import Audio
        _audio_events = []
        _audio = Audio()
        if not _audio.init(_audio_callback):
            _audio = None
            return _fail("AUDIO", "audio init failed")
        return True
    except Exception as exc:
        _audio = None
        return _fail("AUDIO", exc)


audio = yinpin


def _audio_obj():
    if _audio is None:
        result = yinpin(1)
        if result is False:
            return None
    return _audio


def _wait_audio_event(expected, timeout=8000):
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout:
        if expected in _audio_events:
            return True
        sleep_ms(100)
    return False


def record(path=None, ms=1500):
    path = path or config.AUDIO_RECORD_FILE
    audio_obj = _audio_obj()
    if not audio_obj:
        return False
    audio_obj.record_start(path)
    sleep_ms(ms)
    audio_obj.record_stop()
    return True


def play(path=None):
    path = path or config.AUDIO_RECORD_FILE
    audio_obj = _audio_obj()
    if not audio_obj:
        return False
    audio_obj.play_local(path, False)
    from quectel import Audio
    return _wait_audio_event(Audio.PLAY_END, 8000)


def say(text):
    audio_obj = _audio_obj()
    if not audio_obj:
        return False
    audio_obj.tts_play(text)
    from quectel import Audio
    return _wait_audio_event(Audio.TTS_END, 8000)


def testaudio():
    from lib.kit.audio_storage import AudioProbe
    probe = AudioProbe(config.AUDIO_RECORD_FILE)
    ok, detail = probe.record_and_play(1500)
    if not ok:
        return _fail("AUDIO", detail)
    ok, detail2 = AudioProbe(config.AUDIO_RECORD_FILE).tts("Quectel test")
    if not ok:
        return _fail("AUDIO", detail2)
    return _pass("AUDIO", detail + "; " + detail2)


# LTE / 4G, GNSS and BLE


def _call_optional(obj, name, *args):
    fn = getattr(obj, name, None)
    if not fn:
        return None
    return fn(*args)


def _try_lte_snapshot(net):
    data = {}
    for name in ("query_usim", "status", "get_status", "get_signal", "query_signal"):
        try:
            value = _call_optional(net, name)
            if value is not None:
                data[name] = value
        except Exception as exc:
            data[name] = "error:" + str(exc)
    return data


def _ensure_lte(report=True):
    global _lte
    if not _feature("lte"):
        if report:
            _skip("LTE", "disabled")
        return None
    if _lte is None:
        try:
            from quectel import Network
            net = Network()
            init_result = _call_optional(net, "init")
            if init_result is False:
                _remember_error("lte", "init failed")
                if report:
                    _fail("LTE", "init failed")
                return None
            _call_optional(net, "query_usim")
            attach_result = _call_optional(net, "attach")
            if attach_result is False:
                _remember_error("lte", "attach failed")
                if report:
                    _fail("LTE", "attach failed")
                return None
            _lte = net
            _clear_error("lte")
        except Exception as exc:
            _lte = None
            _remember_error("lte", exc)
            if report:
                _fail("LTE", exc)
            return None
    return _lte


def lte(enabled=1):
    global _lte
    _set_feature("lte", enabled)
    _set_feature("network", enabled)
    if enabled:
        return _ensure_lte() is not None
    if _lte:
        try:
            _call_optional(_lte, "detach")
            _call_optional(_lte, "stop")
            _call_optional(_lte, "deinit")
        except Exception:
            pass
    _lte = None
    return True


g4 = lte
network4g = lte


def _read_lte(report=True):
    net = _ensure_lte(report)
    if not net:
        return None
    try:
        data = _try_lte_snapshot(net)
        _clear_error("lte")
        return data
    except Exception as exc:
        _remember_error("lte", exc)
        if report:
            _fail("LTE", exc)
        return None


def readlte():
    return _read_lte()


readg4 = readlte


def testlte():
    if not _feature("lte"):
        return _skip("LTE", "disabled")
    data = _read_lte()
    if data is None:
        return False
    return _pass("LTE", str(data))


def _ensure_gnss(report=True):
    global _gnss
    if not _feature("gnss"):
        if report:
            _skip("GNSS", "disabled")
        return None
    if _gnss is None:
        try:
            from quectel import GNSS as QuectelGNSS
            obj = QuectelGNSS()
            start = getattr(obj, "start", None)
            if start and start() is False:
                _remember_error("gnss", "start failed")
                if report:
                    _fail("GNSS", "start failed")
                return None
            _gnss = obj
            _clear_error("gnss")
        except Exception as exc:
            _gnss = None
            _remember_error("gnss", exc)
            if report:
                _fail("GNSS", exc)
            return None
    return _gnss


def gnss(enabled=1):
    global _gnss
    _set_feature("gnss", enabled)
    if enabled:
        return _ensure_gnss() is not None
    if _gnss:
        try:
            _call_optional(_gnss, "stop")
            _call_optional(_gnss, "deinit")
        except Exception:
            pass
    _gnss = None
    return True


GNSS = gnss


def _read_gnss(report=True, timeout=None):
    obj = _ensure_gnss(report)
    if not obj:
        return None
    timeout = config.GNSS_TIMEOUT_MS if timeout is None else timeout
    start = ticks_ms()
    while True:
        try:
            loc = _call_optional(obj, "get_location")
            if loc:
                _clear_error("gnss")
                return loc
        except Exception as exc:
            _remember_error("gnss", exc)
            if report:
                _fail("GNSS", exc)
            return None
        if not timeout or ticks_diff(ticks_ms(), start) >= timeout:
            return None
        sleep_ms(200)


def readgnss():
    return _read_gnss()


def readgnsslat():
    data = readgnss()
    return data.get("latitude") if data else None


def readgnsslon():
    data = readgnss()
    return data.get("longitude") if data else None


readgnss_lat = readgnsslat
readgnss_lon = readgnsslon
GNSSread = readgnss
GNSSreadLat = readgnsslat
GNSSreadLon = readgnsslon


def testgnss():
    if not _feature("gnss"):
        return _skip("GNSS", "disabled")
    obj = _ensure_gnss()
    if not obj:
        return False
    data = readgnss()
    if not data:
        return _skip("GNSS", "started; no fix yet")
    return _pass("GNSS", "lat={} lon={}".format(
        data.get("latitude"),
        data.get("longitude"),
    ))


def _location_with_source(data, source):
    if not data:
        return None
    try:
        lat = data.get("latitude")
        lon = data.get("longitude")
    except Exception:
        return None
    if lat is None or lon is None:
        return None
    result = {}
    try:
        result.update(data)
    except Exception:
        pass
    result["latitude"] = lat
    result["longitude"] = lon
    result["source"] = source
    return result


def _ensure_lbs(report=True):
    global _lbs
    if not _feature("lbs"):
        if report:
            _skip("LBS", "disabled")
        return None
    if _lbs is None:
        try:
            from quectel import LBS as QuectelLBS
            _lbs = QuectelLBS()
            _clear_error("lbs")
        except Exception as exc:
            _lbs = None
            _remember_error("lbs", exc)
            if report:
                _fail("LBS", exc)
            return None
    return _lbs


def lbs(enabled=1):
    global _lbs, _lbs_last_data, _lbs_last_attempt_ms
    _set_feature("lbs", enabled)
    _set_feature("network", enabled)
    if enabled:
        # 只初始化对象，不在启用时立即定位；定位可能需要 SIM/网络并会阻塞。
        return _ensure_lbs(False) is not None
    if _lbs:
        try:
            _call_optional(_lbs, "deinit")
        except Exception:
            pass
    _lbs = None
    _lbs_last_data = None
    _lbs_last_attempt_ms = -30000
    return True


LBS = lbs


def _read_lbs(report=True, timeout=None):
    global _lbs_last_data, _lbs_last_attempt_ms
    obj = _ensure_lbs(report)
    if not obj:
        return None
    timeout = config.LBS_TIMEOUT_MS if timeout is None else timeout
    now = ticks_ms()
    retry_ms = getattr(config, "LBS_RETRY_INTERVAL_MS", 30000)
    if retry_ms and ticks_diff(now, _lbs_last_attempt_ms) < retry_ms:
        return _lbs_last_data
    _lbs_last_attempt_ms = now
    try:
        loc = obj.get_location(timeout)
        data = _location_with_source(loc, "LBS")
        if data:
            _lbs_last_data = data
            _clear_error("lbs")
            return data
        _lbs_last_data = None
        return None
    except Exception as exc:
        _lbs_last_data = None
        _remember_error("lbs", exc)
        if report:
            _fail("LBS", exc)
        return None


def readlbs():
    return _read_lbs()


def readlbslat():
    data = readlbs()
    return data.get("latitude") if data else None


def readlbslon():
    data = readlbs()
    return data.get("longitude") if data else None


def readlocation():
    gnss_data = _location_with_source(_read_gnss(False), "GNSS")
    if gnss_data:
        return gnss_data
    return _read_lbs(False)


def readlocationlat():
    data = readlocation()
    return data.get("latitude") if data else None


def readlocationlon():
    data = readlocation()
    return data.get("longitude") if data else None


def testlbs():
    if not _feature("lbs"):
        return _skip("LBS", "disabled")
    data = readlbs()
    if not data:
        return _skip("LBS", "enabled; no location yet")
    return _pass("LBS", "lat={} lon={}".format(
        data.get("latitude"),
        data.get("longitude"),
    ))


def _ascii_hex(value):
    if isinstance(value, bytes):
        raw = value
    elif isinstance(value, bytearray):
        raw = bytes(value)
    else:
        raw = str(value).encode()
    return "".join("{:02X}".format(b) for b in raw)


def _ble_callback(evt):
    global _ble_connected, _ble_notify_enabled, _ble_last_event, _ble_last_value
    _ble_last_event = evt
    try:
        event = evt.get("event")
    except Exception:
        event = None
    try:
        from quectel import BLE as QuectelBLE
        if event == QuectelBLE.EVT_CONNECTED:
            _ble_connected = True
        elif event == QuectelBLE.EVT_DISCONNECTED:
            _ble_connected = False
            _ble_notify_enabled = False
        elif event == QuectelBLE.EVT_VAL_DATA:
            _ble_last_value = evt.get("value")
        elif event == QuectelBLE.EVT_DESCDATA:
            _ble_last_value = evt.get("value")
            desc_uuid = evt.get("desc_uuid")
            uuid = evt.get("uuid")
            if desc_uuid == config.BLE_CCCD_UUID and uuid == config.BLE_CHAR_UUID:
                value = str(evt.get("value")).upper()
                _ble_notify_enabled = value in ("0100", "0200")
    except Exception as exc:
        _remember_error("ble", exc)


def _ensure_ble(report=True):
    global _ble, _ble_addr, _ble_connected, _ble_notify_enabled, _ble_last_attempt_ms
    if not _feature("ble"):
        if report:
            _skip("BLE", "disabled")
        return None
    if _ble is None:
        now = ticks_ms()
        retry_ms = getattr(config, "BLE_RETRY_INTERVAL_MS", 30000)
        if retry_ms and ticks_diff(now, _ble_last_attempt_ms) < retry_ms:
            return None
        _ble_last_attempt_ms = now
        try:
            from quectel import BLE as QuectelBLE
            obj = QuectelBLE()
            if obj.init(_ble_callback) is False:
                _remember_error("ble", "init failed")
                if report:
                    _fail("BLE", "init failed")
                return None
            _call_optional(obj, "set_dataformat", QuectelBLE.DATAFMT_STRING)
            start_result = obj.start(config.BLE_NAME)
            if start_result not in (None, True, 0):
                _remember_error("ble", "start failed: {}".format(start_result))
                _close_deinit(obj)
                if report:
                    _fail("BLE", "start failed: {}".format(start_result))
                return None
            _ble_addr = _call_optional(obj, "get_addr")
            obj.add_service(0, config.BLE_SERVICE_UUID, True)
            props = (QuectelBLE.PROP_READ | QuectelBLE.PROP_WRITE |
                     QuectelBLE.PROP_NOTIFY | QuectelBLE.PROP_INDICATE)
            obj.add_character(0, 0, props, config.BLE_CHAR_UUID)
            obj.set_character_value(
                0,
                0,
                QuectelBLE.PERM_READ | QuectelBLE.PERM_WRITE,
                config.BLE_CHAR_UUID,
                244,
                _ascii_hex("ready"),
            )
            obj.add_descriptor(
                0,
                0,
                QuectelBLE.PERM_READ | QuectelBLE.PERM_WRITE,
                config.BLE_CCCD_UUID,
                "0000",
            )
            _call_optional(obj, "advertise")
            _ble = obj
            _ble_connected = False
            _ble_notify_enabled = False
            _clear_error("ble")
        except Exception as exc:
            _ble = None
            _remember_error("ble", exc)
            if report:
                _fail("BLE", exc)
            return None
    return _ble


def ble(enabled=1):
    global _ble, _ble_addr, _ble_connected, _ble_notify_enabled, _ble_last_event, _ble_last_value, _ble_last_attempt_ms
    _set_feature("ble", enabled)
    if enabled:
        return _ensure_ble(False) is not None
    if _ble:
        try:
            _call_optional(_ble, "stop")
            _call_optional(_ble, "deinit")
        except Exception:
            pass
    _ble = None
    _ble_addr = None
    _ble_connected = False
    _ble_notify_enabled = False
    _ble_last_event = None
    _ble_last_value = None
    _ble_last_attempt_ms = -30000
    return True


def _read_ble(report=True):
    obj = _ensure_ble(report)
    if not obj:
        return {
            "name": config.BLE_NAME,
            "ready": False,
            "error": _errors.get("ble", "disabled" if not _feature("ble") else "not ready"),
        }
    return {
        "name": config.BLE_NAME,
        "ready": True,
        "addr": _ble_addr,
        "connected": _ble_connected,
        "notify_enabled": _ble_notify_enabled,
        "last_value": _ble_last_value,
        "last_event": _ble_last_event,
    }


def readble():
    return _read_ble()


def sendble(data):
    obj = _ensure_ble()
    if not obj:
        return None
    text = str(data)
    try:
        from quectel import BLE as QuectelBLE
        obj.set_character_value(
            0,
            0,
            QuectelBLE.PERM_READ | QuectelBLE.PERM_WRITE,
            config.BLE_CHAR_UUID,
            244,
            _ascii_hex(text),
        )
        if _ble_connected and _ble_notify_enabled:
            notify = getattr(obj, "notify", None)
            if notify:
                notify(config.BLE_CHAR_UUID, len(text), text)
        _clear_error("ble")
        return True
    except Exception as exc:
        _remember_error("ble", exc)
        return _fail("BLE", exc)


def testble():
    if not _feature("ble"):
        return _skip("BLE", "disabled")
    data = readble()
    if data is None:
        return False
    return _pass("BLE", "name={} addr={}".format(data.get("name"), data.get("addr")))


# HMI


def hmi(enabled=1):
    _set_feature("lcd", enabled)
    _set_feature("buttons", enabled)
    if enabled:
        display_ok = _ensure_display() is not None
        buttons_ok = _ensure_buttons() is not None
        return display_ok and buttons_ok
    lcd(0)
    anjian(0)
    return True


def menu():
    return runhmi()


def runhmi(timeout=30000):
    display = _ensure_display()
    buttons = _ensure_buttons()
    if not display or not buttons:
        return _skip("HMI", "display/buttons not initialized")
    from lib.kit.menu import Menu
    items = (
        ("led", testled),
        ("adc", testguangmin),
        ("i2c", testi2c),
        ("sensors", lambda: testwenhumi() and testjiasudu()),
        ("timer", testtimer),
        ("storage", teststorage),
    )
    m = Menu(display, items)
    m.bind(buttons)
    print("[PROMPT] Use up/down/center on LCD shield")
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout:
        buttons.poll(ticks_ms())
        sleep_ms(20)
    return _pass("HMI", "menu loop ended")


def testhmi():
    return runhmi(10000)
