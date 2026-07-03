# -*- coding: UTF-8 -*-
# A7Z 头灯 on PF6 (LED 接 PF6 与 GND 之间, 高电平=亮). 头灯硬件靠 PWM 占空比调光.
#
# 方案 = 波浪流光(快升慢落), 走 PF6 = TIM10_CH1 的*硬件* PWM:
#   - 载波由 pyb.Timer(10) 硬件生成(全程不进 Python)-> 真·零频闪, 所有亮度都不抖.
#     (头灯本在 PC12, 但 PC12 无 TIMx_CHy 接不了硬件 PWM, 软件 PWM 低亮必闪; 故移到 PF6.)
#   - 亮度包络由一个*轻量*线程每 ENV_UPDATE_MS(~20ms=50Hz)更新一次占空比寄存器,
#     只写寄存器 + sleep_ms 让出 CPU(不忙等), 慢落顺滑无台阶.
#   因为载波是硬件, 低亮区也干净, 所以 MIN_DUTY 可设 0 一路淡到全灭也不闪.
#   若硬件 PWM 初始化失败, 自动回落到 PF6 软件 PWM 线程(会有软件 PWM 固有的轻微闪).
#
# 暂不用光敏: set_ambient() 保留为空操作(main 仍会调它), 上电即常驻流光, 与 BLE/网络无关.
#
# 调参: RISE_MS/FALL_MS 波形; MIN_DUTY/MAX_DUTY 波谷/波峰亮度; PWM_FREQ 载波频率.

import time
from machine import Pin

try:
    import micropython
    micropython.alloc_emergency_exception_buf(100)
except Exception:
    pass

HEAD_PIN_NAME = "F6"          # PF6 = TIM10_CH1 (CN11 pin9)
HEAD_TIMER_ID = 10
HEAD_TIMER_CH = 1
PWM_FREQ = 1000              # 硬件 PWM 载波频率(Hz)
ENV_UPDATE_MS = 20           # 包络更新周期(ms): 20=50Hz, 慢落顺滑
PWM_THREAD_STACK = 4096
FORBIDDEN_PIN_NAMES = ("G9", "PG9", "G14", "PG14")   # EC200U USART6, 永不输出

MIN_DUTY = 0                 # 波谷亮度 %(硬件 PWM 下可放心置 0 全灭)
MAX_DUTY = 100               # 波峰亮度 %
RISE_MS = 300                # 波浪: 快升(亮度 谷->峰)  [仅 BREATHING_ENABLED=True 时用]
FALL_MS = 2000               # 波浪: 慢落(亮度 峰->谷)  [仅 BREATHING_ENABLED=True 时用]
BREATHING_ENABLED = False    # False=点亮后恒定亮度(由 LDR 决定, 平滑跟随); True=呼吸波形
SMOOTH_ALPHA = 0.05          # 亮度平滑系数(每 20ms 一步): 越小越平滑/越慢. 0.05≈~0.4s 跟到位

# --- 光感调光(LDR -> 头灯亮度缩放) ---
# 极性: 光敏值越大 = 环境越暗 -> 头灯越亮(自动大灯).
#   LDR <= LDR_ON(2500)     : 环境够亮, 头灯熄灭(scale=0)
#   LDR_ON < LDR < LDR_FULL : 线性从 0 升到 1
#   LDR >= LDR_FULL(3300)   : 环境够暗, 头灯最亮(scale=1)
AMBIENT_ENABLED = True
LDR_ON = 2500                # 光敏值(越暗越大) >= 此值开始点亮头灯
LDR_FULL = 3300              # >= 此值头灯最亮(满占空比)

_tim = None
_ch = None
_hw = False                  # True=硬件 PWM 生效
_pin = None                  # 软件回落用 GPIO
_ready = False
_enabled = True
_running = False
_cur_duty = 0.0
_bright_scale = 1.0          # 光感亮度缩放 0..1, 由 set_ambient 更新, 在 PWM 输出处相乘


def _log(*args):
    print("[HEAD]", *args)


def _wave_duty(env_ms):
    # 波浪: 0..RISE_MS 内 0->峰 快升; 其后 FALL_MS 内 峰->谷 慢落.
    period = RISE_MS + FALL_MS
    if period <= 0:
        return float(MAX_DUTY)
    t = env_ms % period
    if t < RISE_MS:
        frac = t / RISE_MS if RISE_MS > 0 else 1.0
    else:
        frac = 1.0 - (t - RISE_MS) / FALL_MS if FALL_MS > 0 else 0.0
    if frac < 0.0:
        frac = 0.0
    elif frac > 1.0:
        frac = 1.0
    return MIN_DUTY + frac * (MAX_DUTY - MIN_DUTY)


def _set_pw(duty):
    if _ch is not None:
        try:
            _ch.pulse_width_percent(duty)
        except Exception:
            try:
                _ch.pulse_width_percent(int(duty))
            except Exception:
                pass


def _env_loop():
    # 硬件 PWM: 仅按真实时间推进包络, 每 ~20ms 写一次占空比寄存器. sleep_ms 让出 CPU.
    global _cur_duty
    last = time.ticks_ms()
    env = 0
    period = RISE_MS + FALL_MS
    while _running:
        try:
            now = time.ticks_ms()
            dt = time.ticks_diff(now, last)
            last = now
            if dt < 0:
                dt = 0
            elif dt > 200:
                dt = 200
            if period > 0:
                env = (env + dt) % period
            if BREATHING_ENABLED:
                duty = (_wave_duty(env) * _bright_scale) if _enabled else 0.0
            elif _enabled:
                # 恒定亮度: 目标 = 满占空比×光感, 用 EMA 平滑跟随, 避免 LDR 抖动/开关跳变.
                duty = _cur_duty + (MAX_DUTY * _bright_scale - _cur_duty) * SMOOTH_ALPHA
            else:
                duty = 0.0
            _cur_duty = duty
            _set_pw(duty)
            time.sleep_ms(ENV_UPDATE_MS)
        except Exception:
            time.sleep_ms(ENV_UPDATE_MS)
    _set_pw(0)


def _sw_loop():
    # 软件回落: PF6 当 GPIO, sleep_us 忙等载波 + 内联推进包络(会有软件 PWM 固有轻微闪).
    global _cur_duty
    pv = _pin.value
    su = time.sleep_us
    carrier = 1000000 // PWM_FREQ
    last = time.ticks_ms()
    env = 0
    period = RISE_MS + FALL_MS
    while _running:
        try:
            now = time.ticks_ms()
            dt = time.ticks_diff(now, last)
            last = now
            if dt < 0:
                dt = 0
            elif dt > 50:
                dt = 50
            if period > 0:
                env = (env + dt) % period
            if BREATHING_ENABLED:
                duty = (_wave_duty(env) * _bright_scale) if _enabled else 0.0
            elif _enabled:
                # 恒定亮度: 目标 = 满占空比×光感, 用 EMA 平滑跟随, 避免 LDR 抖动/开关跳变.
                duty = _cur_duty + (MAX_DUTY * _bright_scale - _cur_duty) * SMOOTH_ALPHA
            else:
                duty = 0.0
            _cur_duty = duty
            on = int(carrier * duty * 0.01)
            if on <= 0:
                pv(0)
                su(carrier)
            elif on >= carrier:
                pv(1)
                su(carrier)
            else:
                pv(1)
                su(on)
                pv(0)
                su(carrier - on)
        except Exception:
            try:
                _pin.value(0)
            except Exception:
                pass
            time.sleep_ms(2)
    try:
        _pin.value(0)
    except Exception:
        pass


def _init_hw_pwm():
    global _tim, _ch, _hw
    import pyb
    _tim = pyb.Timer(HEAD_TIMER_ID, freq=PWM_FREQ)
    try:
        p = pyb.Pin(HEAD_PIN_NAME)
    except Exception:
        p = Pin(HEAD_PIN_NAME)
    _ch = _tim.channel(HEAD_TIMER_CH, pyb.Timer.PWM, pin=p)
    _ch.pulse_width_percent(0)
    _hw = True


def init():
    global _ready, _enabled, _hw, _running, _pin
    if _ready:
        return True
    if HEAD_PIN_NAME in FORBIDDEN_PIN_NAMES:
        _log("pin", HEAD_PIN_NAME, "REFUSED: EC200U USART6 pin")
        return False

    _enabled = True
    _hw = False
    _running = True

    try:
        _init_hw_pwm()
        _log("hardware PWM on", HEAD_PIN_NAME,
             "TIM{}_CH{}".format(HEAD_TIMER_ID, HEAD_TIMER_CH), "freq", PWM_FREQ)
        loop = _env_loop
    except Exception as e:
        _hw = False
        _log("hardware PWM init failed -> software fallback:", e)
        try:
            _pin = Pin(HEAD_PIN_NAME, Pin.OUT, Pin.PULL_NONE, value=0)
        except Exception as e2:
            _log("pin init failed:", e2)
            _running = False
            return False
        loop = _sw_loop

    try:
        import _thread
        try:
            _thread.stack_size(PWM_THREAD_STACK)
        except Exception:
            pass
        _thread.start_new_thread(loop, ())
    except Exception as e:
        _running = False
        _log("PWM thread start failed:", e)
        return False

    _ready = True
    _log("ready pin={} hw={} wave rise={} fall={} duty={}..{}%".format(
        HEAD_PIN_NAME, _hw, RISE_MS, FALL_MS, MIN_DUTY, MAX_DUTY))
    return True


def tick():
    # 流光由线程自驱, 这里空操作.
    return _ready


def set_ambient(ldr):
    # 光感调光: 光敏值越大=环境越暗 -> 头灯越亮.
    #   <=LDR_ON 熄灭(0); LDR_ON~LDR_FULL 线性升; >=LDR_FULL 最亮(1).
    # 缩放在 _env_loop/_sw_loop 的 PWM 输出处乘上, 呼吸波形不变、只改整体亮度上限.
    global _bright_scale
    if not AMBIENT_ENABLED:
        _bright_scale = 1.0
        return
    try:
        v = float(ldr)
    except Exception:
        return
    if v <= LDR_ON:
        s = 0.0
    elif v >= LDR_FULL:
        s = 1.0
    else:
        s = (v - LDR_ON) / (LDR_FULL - LDR_ON)
    _bright_scale = s


def set_enabled(on):
    global _enabled
    _enabled = bool(on)
    if not _enabled:
        _set_pw(0)
        if _pin is not None:
            try:
                _pin.value(0)
            except Exception:
                pass


def off():
    set_enabled(False)


def stop():
    global _running, _enabled
    _enabled = False
    _running = False
    _set_pw(0)


def status():
    return {
        "ready": _ready,
        "enabled": _enabled,
        "hw_pwm": _hw,
        "pin": HEAD_PIN_NAME,
        "duty_pct": int(_cur_duty),
        "freq": PWM_FREQ,
        "rise_ms": RISE_MS,
        "fall_ms": FALL_MS,
    }
