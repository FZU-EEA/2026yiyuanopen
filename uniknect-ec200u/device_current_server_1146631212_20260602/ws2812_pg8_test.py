# -*- coding: UTF-8 -*-
# WS2812B test for UniKnect STM32F413ZH.
# Data line: PG8. UniKnect MicroPython usually names this pin "G8"; "PG8" is
# tried as a fallback.
#
# Wiring:
#   PG8/G8  -> WS2812B DIN
#   GND     -> WS2812B GND
#   5V      -> WS2812B 5V
#
# WS2812B needs 800 kHz precise timing. Plain pin.value(1) cannot light it.
# This script uses neopixel first, then machine.bitstream if available.

import time
import machine
from machine import Pin


DATA_PIN_NAMES = ("G8", "PG8")
LED_COUNT = 8
BRIGHTNESS = 24  # 0..255. Keep low for first test to limit current.

# machine.bitstream timing tuple in ns: T0H, T0L, T1H, T1L.
# WS2812B typical values: 0 bit = 400ns high / 850ns low,
# 1 bit = 800ns high / 450ns low.
WS2812B_TIMING_NS = (400, 850, 800, 450)


def log(*args):
    print("[WS2812B-PG8]", " ".join([str(arg) for arg in args]))


def make_pin():
    last_error = None
    for name in DATA_PIN_NAMES:
        try:
            pin = Pin(name, Pin.OUT, Pin.PULL_NONE, value=0)
            log("using pin", name)
            return pin
        except Exception as exc:
            last_error = exc
            log("pin init failed", name, exc)
    raise RuntimeError("cannot init PG8/G8: {}".format(last_error))


def dim(value):
    return (value * BRIGHTNESS) // 255


def dim_rgb(rgb):
    red, green, blue = rgb
    return (dim(red), dim(green), dim(blue))


def to_grb_bytes(colors):
    data = bytearray()
    for red, green, blue in colors:
        red, green, blue = dim_rgb((red, green, blue))
        data.append(green)
        data.append(red)
        data.append(blue)
    return data


def make_neopixel_writer(pin):
    try:
        import neopixel
    except Exception as exc:
        log("neopixel unavailable:", exc)
        return None

    try:
        strip = neopixel.NeoPixel(pin, LED_COUNT)
    except Exception as exc:
        log("neopixel init failed:", exc)
        return None

    def write(colors):
        for index in range(LED_COUNT):
            strip[index] = dim_rgb(colors[index])
        strip.write()

    log("driver=neopixel")
    return write


def make_bitstream_writer(pin):
    if not hasattr(machine, "bitstream"):
        log("machine.bitstream unavailable")
        return None

    def write(colors):
        machine.bitstream(pin, 0, WS2812B_TIMING_NS, to_grb_bytes(colors))

    try:
        write([(0, 0, 0)] * LED_COUNT)
    except Exception as exc:
        log("machine.bitstream init/test failed:", exc)
        return None

    log("driver=machine.bitstream")
    return write


def make_writer(pin):
    writer = make_neopixel_writer(pin)
    if writer:
        return writer

    writer = make_bitstream_writer(pin)
    if writer:
        return writer

    raise RuntimeError(
        "No WS2812B driver available. This firmware needs neopixel or machine.bitstream."
    )


def fill(color):
    return [color] * LED_COUNT


def one_led(index, color):
    frame = [(0, 0, 0)] * LED_COUNT
    if 0 <= index < LED_COUNT:
        frame[index] = color
    return frame


def run():
    pin = make_pin()
    write = make_writer(pin)

    off = fill((0, 0, 0))
    write(off)
    time.sleep_ms(500)

    log("start count={} brightness={}".format(LED_COUNT, BRIGHTNESS))

    while True:
        for name, color in (
            ("red", (255, 0, 0)),
            ("green", (0, 255, 0)),
            ("blue", (0, 0, 255)),
            ("white", (255, 255, 255)),
        ):
            log("fill", name)
            write(fill(color))
            time.sleep_ms(700)

        log("chase")
        for index in range(LED_COUNT):
            write(one_led(index, (255, 0, 0)))
            time.sleep_ms(120)

        write(off)
        time.sleep_ms(500)


run()
