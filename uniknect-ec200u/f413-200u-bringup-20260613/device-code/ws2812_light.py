# -*- coding: UTF-8 -*-
# A7Z light output controller.
# HEAD is a GPIO high/low output. LEFT/RIGHT are independent 18-LED WS2812 strips.

import time
import machine
from machine import Pin


HEAD_PIN_NAMES = ("G7", "PG7")
LEFT_DATA_PIN_NAMES = ("G8", "PG8")
# PG9 is USART6_RX -- the EC200U AT-link RX pin on NUCLEO-F413ZH (ZIO D0).
# Driving it as GPIO output severs every AT response: TCP/GNSS/BLE commands
# all time out forever (this was the "BLE breaks AT" mystery).
# The right strip's real data GPIO was never confirmed (ws2812_yellow.py.bak
# left it empty on purpose); measure the wiring, then fill it in here.
RIGHT_DATA_PIN_NAMES = ()
# EC200U AT UART pins: never allow light output on these.
FORBIDDEN_PIN_NAMES = ("G9", "PG9", "G14", "PG14")

STRIP_LED_COUNT = 18
YELLOW_RGB = (255, 160, 0)
OFF_RGB = (0, 0, 0)
BRIGHTNESS = 48
BLINK_MS = 500
WS2812B_TIMING_NS = (400, 850, 800, 450)

_head_pin = None
_left_strip = None
_right_strip = None
_ready = False
_last_left_on = None
_last_right_on = None
_last_head_on = None
_state = {
    "head": 0,
    "left": 0,
    "right": 0,
    "seq": -1,
}


def _log(*args):
    print("[LIGHT]", *args)


def _ticks_ms():
    return time.ticks_ms()


def _make_pin(names, label):
    last_error = None
    for name in names:
        if name in FORBIDDEN_PIN_NAMES:
            _log(label, "pin", name, "REFUSED: EC200U USART6 pin")
            last_error = "forbidden:{}".format(name)
            continue
        try:
            pin = Pin(name, Pin.OUT, Pin.PULL_NONE, value=0)
            _log(label, "pin", name)
            return pin
        except Exception as exc:
            last_error = exc
    raise RuntimeError("{} pin init failed: {}".format(label, last_error))


def _dim(value):
    return (value * BRIGHTNESS) // 255


def _color(on):
    if not on:
        return OFF_RGB
    red, green, blue = YELLOW_RGB
    return (_dim(red), _dim(green), _dim(blue))


def _to_grb_bytes(on):
    red, green, blue = _color(on)
    data = bytearray()
    for _ in range(STRIP_LED_COUNT):
        data.append(green)
        data.append(red)
        data.append(blue)
    return data


def _make_strip(pin, label):
    try:
        import neopixel
        strip = neopixel.NeoPixel(pin, STRIP_LED_COUNT)

        def write(on):
            color = _color(on)
            for index in range(STRIP_LED_COUNT):
                strip[index] = color
            strip.write()

        _log(label, "driver=neopixel")
        return write
    except Exception:
        pass

    if not hasattr(machine, "bitstream"):
        raise RuntimeError("{} no neopixel or machine.bitstream".format(label))

    def write(on):
        machine.bitstream(pin, 0, WS2812B_TIMING_NS, _to_grb_bytes(on))

    _log(label, "driver=machine.bitstream")
    return write


def init():
    global _head_pin, _left_strip, _right_strip, _ready
    global _last_left_on, _last_right_on, _last_head_on

    if _ready:
        return True
    try:
        _head_pin = _make_pin(HEAD_PIN_NAMES, "head")
        left_pin = _make_pin(LEFT_DATA_PIN_NAMES, "left")
        _left_strip = _make_strip(left_pin, "left")
        # Right strip is optional until its real data GPIO is confirmed;
        # head + left must keep working without it.
        try:
            right_pin = _make_pin(RIGHT_DATA_PIN_NAMES, "right")
            _right_strip = _make_strip(right_pin, "right")
        except Exception as exc:
            _right_strip = None
            _log("right strip disabled:", exc)
        _ready = True
        _last_left_on = None
        _last_right_on = None
        _last_head_on = None
        off()
        _log("ready left_count={} right_count={}".format(STRIP_LED_COUNT, STRIP_LED_COUNT))
        return True
    except Exception as exc:
        _ready = False
        _log("init failed:", exc)
        return False


def _write_head(on):
    global _last_head_on
    if _head_pin is None:
        return
    on = 1 if on else 0
    if _last_head_on == on:
        return
    _head_pin.value(on)
    _last_head_on = on


def _write_left(on):
    global _last_left_on
    if _left_strip is None:
        return
    on = 1 if on else 0
    if _last_left_on == on:
        return
    _left_strip(on)
    _last_left_on = on


def _write_right(on):
    global _last_right_on
    if _right_strip is None:
        return
    on = 1 if on else 0
    if _last_right_on == on:
        return
    _right_strip(on)
    _last_right_on = on


def apply(cmd):
    if cmd is None:
        return False
    seq = int(cmd.get("seq", 0))
    if seq == _state.get("seq", -1):
        return True
    _state["seq"] = seq
    _state["head"] = 1 if int(cmd.get("head", 0)) else 0
    _state["left"] = 1 if int(cmd.get("left", 0)) else 0
    _state["right"] = 1 if int(cmd.get("right", 0)) else 0
    _log("apply seq={} head={} left={} right={}".format(
        _state["seq"],
        _state["head"],
        _state["left"],
        _state["right"],
    ))
    tick()
    return True


def _blink_on(now):
    return (now // BLINK_MS) % 2 == 0


def tick():
    if not _ready:
        return False

    now = _ticks_ms()
    blink = _blink_on(now)
    _write_head(_state["head"])
    _write_left(_state["left"] and blink)
    _write_right(_state["right"] and blink)
    return True


def off():
    _state["head"] = 0
    _state["left"] = 0
    _state["right"] = 0
    _write_head(0)
    _write_left(0)
    _write_right(0)


def status():
    return {
        "ready": _ready,
        "state": dict(_state),
    }
