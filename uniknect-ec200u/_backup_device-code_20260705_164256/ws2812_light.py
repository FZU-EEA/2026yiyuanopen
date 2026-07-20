# -*- coding: UTF-8 -*-
# A7Z light output controller.
# LEFT = 一条 18 灯 WS2812 (G8): 黄色彗星「流光向外循环」(亮头+渐暗拖尾, 0->17 扫, 循环).
# HEAD(G7) 现为没接线的废脚(真头灯已移到 PF6, 见 head_light.py); RIGHT 未接.

import time
import machine
from machine import Pin


HEAD_PIN_NAMES = ("G7", "PG7")
LEFT_DATA_PIN_NAMES = ("G8", "PG8")
# PG9 是 USART6_RX(EC200U AT)。当 GPIO 输出会切断 AT 回复 -> 永久禁用。
# 右灯条 DIN = PF3 (=Arduino A3 = CN9). 空闲 GPIO, 不在黑名单, 可作 WS2812 数据脚.
RIGHT_DATA_PIN_NAMES = ("F3", "PF3")
FORBIDDEN_PIN_NAMES = ("G9", "PG9", "G14", "PG14")

STRIP_LED_COUNT = 18
YELLOW_RGB = (255, 160, 0)
OFF_RGB = (0, 0, 0)
BRIGHTNESS = 48
BLINK_MS = 500
WS2812B_TIMING_NS = (400, 850, 800, 450)
RED_RGB = (255, 0, 0)        # 碰撞报警红闪颜色
ALARM_BLINK_MS = 500         # 报警红闪: 500ms亮 / 500ms灭 = 1s 一闪

# --- 流光参数(可调) ---
FLOW_ENABLED = False       # False=左条与右条一样, 按 BLE left 位闪烁(转向灯); True=黄色彗星流光
FLOW_TAIL_LEN = 6          # 拖尾像素数(越大尾巴越长越柔)
FLOW_SWEEP_MS = 1500       # 一个彗星从内扫到外(含拖尾退出)一轮的时间(ms)
FLOW_REVERSE = False       # 物理装反了就改 True(改成 17->0 方向)

_head_pin = None
_left_strip = None         # write_frame(colors): 逐像素 (r,g,b) 列表
_right_strip = None
_ready = False
_alarm_active = False        # 碰撞红灯报警进行中(左右灯条闪红, 优先于普通转向灯)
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


def _color_on():
    r, g, b = YELLOW_RGB
    return (_dim(r), _dim(g), _dim(b))


def _red_on():
    r, g, b = RED_RGB
    return (_dim(r), _dim(g), _dim(b))


def set_alarm(on):
    # 碰撞红灯报警开关: on 时 tick() 让左右灯条整条按 1s 闪红.
    global _alarm_active, _last_right_on, _last_head_on
    on = bool(on)
    if _alarm_active == on:
        return
    _alarm_active = on
    _log("alarm", "ON" if on else "OFF")
    if not on:
        # 退出报警: 复位缓存并清屏, 让普通转向灯状态能重新刷新
        _last_right_on = None
        _last_head_on = None
        off()


def _make_strip(pin, label):
    # 返回 write_frame(colors): colors 是长度 STRIP_LED_COUNT 的 (r,g,b) 列表.
    try:
        import neopixel
        strip = neopixel.NeoPixel(pin, STRIP_LED_COUNT)

        def write_frame(colors):
            for i in range(STRIP_LED_COUNT):
                strip[i] = colors[i]
            strip.write()

        _log(label, "driver=neopixel")
        return write_frame
    except Exception:
        pass

    if not hasattr(machine, "bitstream"):
        raise RuntimeError("{} no neopixel or machine.bitstream".format(label))

    def write_frame(colors):
        data = bytearray()
        for c in colors:
            data.append(c[1])  # G
            data.append(c[0])  # R
            data.append(c[2])  # B
        machine.bitstream(pin, 0, WS2812B_TIMING_NS, data)

    _log(label, "driver=machine.bitstream")
    return write_frame


def _fill(on):
    return [_color_on() if on else OFF_RGB] * STRIP_LED_COUNT


def _flow_colors(now):
    # 黄色彗星: 亮头在 head 位置, 其后 FLOW_TAIL_LEN 个像素渐暗成拖尾, 向外(0->17)扫, 循环.
    r, g, b = YELLOW_RGB
    cyc = STRIP_LED_COUNT + FLOW_TAIL_LEN
    head = (now % FLOW_SWEEP_MS) * cyc / FLOW_SWEEP_MS    # 0..cyc 浮点
    colors = []
    for i in range(STRIP_LED_COUNT):
        idx = (STRIP_LED_COUNT - 1 - i) if FLOW_REVERSE else i
        d = head - idx
        if 0.0 <= d < FLOW_TAIL_LEN:
            f = 1.0 - d / FLOW_TAIL_LEN                   # 头最亮, 尾渐暗
            colors.append((int(r * BRIGHTNESS * f / 255),
                           int(g * BRIGHTNESS * f / 255),
                           int(b * BRIGHTNESS * f / 255)))
        else:
            colors.append(OFF_RGB)
    return colors


def init():
    global _head_pin, _left_strip, _right_strip, _ready
    global _last_right_on, _last_head_on

    if _ready:
        return True
    try:
        _head_pin = _make_pin(HEAD_PIN_NAMES, "head")
        left_pin = _make_pin(LEFT_DATA_PIN_NAMES, "left")
        _left_strip = _make_strip(left_pin, "left")
        try:
            right_pin = _make_pin(RIGHT_DATA_PIN_NAMES, "right")
            _right_strip = _make_strip(right_pin, "right")
        except Exception as exc:
            _right_strip = None
            _log("right strip disabled:", exc)
        _ready = True
        _last_right_on = None
        _last_head_on = None
        off()
        _log("ready left=18 flow={} sweep_ms={} tail={}".format(
            FLOW_ENABLED, FLOW_SWEEP_MS, FLOW_TAIL_LEN))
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


def _write_right(on):
    global _last_right_on
    if _right_strip is None:
        return
    on = 1 if on else 0
    if _last_right_on == on:
        return
    _right_strip(_fill(on))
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
        _state["seq"], _state["head"], _state["left"], _state["right"]))
    tick()
    return True


def _blink_on(now):
    return (now // BLINK_MS) % 2 == 0


def tick():
    if not _ready:
        return False
    now = _ticks_ms()
    if _alarm_active:
        # 碰撞报警: 左右灯条整条按 1s 闪红(忽略普通转向灯/流光).
        on = (now // ALARM_BLINK_MS) % 2 == 0
        frame = [_red_on() if on else OFF_RGB] * STRIP_LED_COUNT
        if _left_strip is not None:
            _left_strip(frame)
        if _right_strip is not None:
            _right_strip(frame)
        return True
    _write_head(_state["head"])
    if FLOW_ENABLED:
        if _left_strip is not None:
            _left_strip(_flow_colors(now))             # 左条: 黄色流光, 持续
    else:
        # 回退: 老转向灯亮灭
        blink = _blink_on(now)
        if _left_strip is not None:
            _left_strip(_fill(_state["left"] and blink))
    blink = _blink_on(now)
    _write_right(_state["right"] and blink)
    return True


def off():
    global _last_right_on
    _state["head"] = 0
    _state["left"] = 0
    _state["right"] = 0
    _write_head(0)
    if _left_strip is not None:
        _left_strip(_fill(0))
    if _right_strip is not None:
        _right_strip(_fill(0))
    _last_right_on = 0


def status():
    return {
        "ready": _ready,
        "flow": FLOW_ENABLED,
        "state": dict(_state),
    }
