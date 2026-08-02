"""移远赛题离线裁判验收程序。"""

import config
from lib.kit.report import Reporter
from lib.kit.runtime import CompetitionRuntime
from lib.kit.compat import ticks_ms, ticks_diff, sleep_ms
from lib.kit.io_tests import GpioLoopback, TimerProbe, PwmOutput, PulseMeter, Buzzer, SpiLoopback
from lib.kit.preflight import check_modules
from lib.kit.serial_tests import UartPort, Rs485Port
from lib.kit.audio_storage import StorageProbe, AudioProbe


def record_bool(reporter, name, ok, detail=""):
    if ok:
        reporter.passed(name, detail)
    else:
        reporter.failed(name, detail)


def wait_for_buttons(reporter, runtime, names, timeout_ms=20000):
    if not runtime.buttons:
        reporter.skipped("BUTTONS", "not initialized")
        return
    seen = set()
    print("[PROMPT] Press keys: {}".format(",".join(names)))
    start = ticks_ms()
    while ticks_diff(ticks_ms(), start) < timeout_ms and len(seen) < len(names):
        for name, event in runtime.buttons.poll(ticks_ms()):
            print("[BUTTON][{}][{}]".format(name, event))
            if event == "short" and name in names:
                seen.add(name)
        sleep_ms(20)
    missing = [name for name in names if name not in seen]
    if missing:
        reporter.failed("BUTTONS", "missing=" + ",".join(missing))
    else:
        reporter.passed("BUTTONS", "all short events detected")


def main():
    runtime = CompetitionRuntime(config).init_all()
    reporter = runtime.reporter
    reporter.passed("BOOT", "judge started")

    module_result = check_modules(config.REQUIRED_FROZEN_MODULES)
    missing = [name for name, ok in module_result.items() if ok is not True]
    if missing:
        reporter.failed("FIRMWARE_MODULES", "missing=" + ",".join(missing))
    else:
        reporter.passed("FIRMWARE_MODULES", "all required modules import")

    if runtime.display:
        reporter.passed("LCD", "initialized")
        reporter.passed("SPI_LCD", "SPI{} baud={}".format(config.SPI_ID, config.SPI_BAUDRATE))
    elif config.FEATURES.get("lcd"):
        reporter.failed("LCD", runtime.errors.get("lcd", "init failed"))
    else:
        reporter.skipped("LCD", "disabled")

    if runtime.leds and runtime.leds.names():
        runtime.leds.cycle(200)
        reporter.passed("LEDS", ",".join(runtime.leds.names()))
    elif config.FEATURES.get("leds"):
        reporter.failed("LEDS", runtime.errors.get("leds", "no leds"))
    else:
        reporter.skipped("LEDS", "disabled")

    wait_for_buttons(reporter, runtime, ("user", "up", "down", "left", "right", "center"))

    snap = runtime.snapshot()
    sensor_errors = snap.get("errors", {}).get("sensors", {})
    if "light" in snap.get("sensors", {}):
        light = snap["sensors"]["light"]
        reporter.passed("ADC_LIGHT", "raw={} voltage={:.2f}".format(light["raw_u16"], light["voltage"]))
    elif config.FEATURES.get("adc"):
        reporter.failed("ADC_LIGHT", sensor_errors.get("light", "missing"))
    else:
        reporter.skipped("ADC_LIGHT", "disabled")

    if "i2c" in snap.get("sensors", {}):
        addrs = snap["sensors"]["i2c"].get("addresses", [])
        ok = 0x38 in addrs and (0x18 in addrs or 0x19 in addrs)
        record_bool(reporter, "I2C_SCAN", ok, ",".join([hex(x) for x in addrs]))
    elif config.FEATURES.get("i2c"):
        reporter.failed("I2C_SCAN", sensor_errors.get("i2c", "missing"))
    else:
        reporter.skipped("I2C_SCAN", "disabled")

    for name, test_name in (("climate", "AHT20"), ("motion", "LIS2DH12")):
        if name in snap.get("sensors", {}):
            reporter.passed(test_name, snap["sensors"][name])
        elif config.FEATURES.get("i2c"):
            reporter.failed(test_name, sensor_errors.get(name, "missing"))
        else:
            reporter.skipped(test_name, "i2c disabled")

    if config.GPIO_LOOP_OUT_PIN and config.GPIO_LOOP_IN_PIN:
        try:
            ok, detail = GpioLoopback(config.GPIO_LOOP_OUT_PIN, config.GPIO_LOOP_IN_PIN).run()
            record_bool(reporter, "GPIO_LOOPBACK", ok, detail)
        except Exception as exc:
            reporter.failed("GPIO_LOOPBACK", exc)
    else:
        reporter.skipped("GPIO_LOOPBACK", "set GPIO_LOOP_OUT_PIN/GPIO_LOOP_IN_PIN")

    if config.FEATURES.get("timer"):
        ok, detail = TimerProbe().run()
        record_bool(reporter, "TIMER", ok, detail)
    else:
        reporter.skipped("TIMER", "disabled")

    if not config.FEATURES.get("pwm"):
        reporter.skipped("PWM", "disabled")
    elif config.PWM_OUTPUT_PIN and config.PWM_MEASURE_PIN:
        pwm = None
        meter = None
        try:
            pwm = PwmOutput(
                config.PWM_OUTPUT_PIN, 1000, 50,
                timer_id=config.PWM_TIMER_ID,
                timer_channel=config.PWM_TIMER_CHANNEL,
            )
            mode = pwm.start()
            meter = PulseMeter(config.PWM_MEASURE_PIN)
            ok, detail = meter.sample(500)
            detail = "mode={} {}".format(mode, detail)
            record_bool(reporter, "PWM", ok, detail)
        except Exception as exc:
            reporter.failed("PWM", exc)
        finally:
            if meter:
                meter.close()
            if pwm:
                pwm.stop()
    else:
        reporter.skipped("PWM", "set PWM_OUTPUT_PIN and PWM_MEASURE_PIN")

    if config.FEATURES.get("spi_loopback"):
        try:
            ok, detail = SpiLoopback(config.SPI_ID, config.SPI_LOOPBACK_BAUDRATE).run()
            record_bool(reporter, "SPI_LOOPBACK", ok, detail)
        except Exception as exc:
            reporter.failed("SPI_LOOPBACK", exc)
    else:
        reporter.skipped("SPI_LOOPBACK", "disabled; wire MOSI to MISO first")

    if config.BUZZER_PIN:
        try:
            mode = Buzzer(config.BUZZER_PIN, config.BUZZER_ACTIVE).beep(500)
            reporter.passed("BUZZER", mode)
        except Exception as exc:
            reporter.failed("BUZZER", exc)
    else:
        reporter.skipped("BUZZER", "set BUZZER_PIN according to official sample")

    if config.FEATURES.get("uart"):
        try:
            ok, detail = UartPort(config.UART_ID, config.UART_BAUDRATE, config.UART_TIMEOUT_MS).loopback()
            record_bool(reporter, "UART_TTL", ok, detail)
        except Exception as exc:
            reporter.failed("UART_TTL", exc)
    else:
        reporter.skipped("UART_TTL", "disabled")

    if config.FEATURES.get("rs232") and config.RS232_TRANSCEIVER_CONFIRMED:
        try:
            ok, detail = UartPort(config.UART_ID, config.UART_BAUDRATE, config.UART_TIMEOUT_MS).loopback(b"QUECTEL-RS232")
            record_bool(reporter, "RS232", ok, detail)
        except Exception as exc:
            reporter.failed("RS232", exc)
    else:
        reporter.skipped("RS232", "disabled or RS232_TRANSCEIVER_CONFIRMED=False")

    if config.FEATURES.get("rs485") and config.RS485_DIRECTION_PIN:
        try:
            ok, detail = Rs485Port(
                config.UART_ID,
                config.UART_BAUDRATE,
                config.UART_TIMEOUT_MS,
                config.RS485_DIRECTION_PIN,
            ).loopback()
            record_bool(reporter, "RS485", ok, detail)
        except Exception as exc:
            reporter.failed("RS485", exc)
    else:
        reporter.skipped("RS485", "set RS485_DIRECTION_PIN")

    if config.FEATURES.get("storage"):
        try:
            ok, detail = StorageProbe(config.STORAGE_TEST_DIR).run()
            record_bool(reporter, "STORAGE", ok, detail)
        except Exception as exc:
            reporter.failed("STORAGE", exc)
    else:
        reporter.skipped("STORAGE", "disabled")

    if config.FEATURES.get("audio"):
        try:
            ok, detail = AudioProbe(config.AUDIO_RECORD_FILE).record_and_play(1500)
            record_bool(reporter, "AUDIO_RECORD_PLAY", ok, detail)
            ok, detail = AudioProbe(config.AUDIO_RECORD_FILE).tts("移远比赛测试")
            record_bool(reporter, "AUDIO_TTS", ok, detail)
        except Exception as exc:
            reporter.failed("AUDIO_TTS", exc)
    else:
        reporter.skipped("AUDIO", "disabled")

    reporter.summary()


if __name__ == "__main__":
    main()
