# -*- coding: UTF-8 -*-
import utime
import audio
from machine import ExtInt, Pin

TEXT = "关注塔菲谢谢喵"

# 复用仓库现有按键定义：GPIO27, 上拉, 双沿中断
_gpio27 = Pin(Pin.GPIO27, Pin.OUT, Pin.PULL_DISABLE, 1)

tts = audio.TTS(0)           # EC800M优先用听筒通道
tts.setVolume(7)            # TTS最大音量 0~9
try:
    aud = audio.Audio(0)
    aud.setVolume(11)       # Audio最大音量 0~11
except Exception as e:
    print("AUD_VOL_SET_FAIL", e)

_state = {"last_ms": 0}


def _play_once():
    ret = tts.play(4, 1, 2, TEXT)
    print("TTS_PLAY_RET", ret)


def _on_key(args):
    # 与仓库一致：按下时 read()==0
    now = utime.ticks_ms()
    if utime.ticks_diff(now, _state["last_ms"]) < 250:
        return
    _state["last_ms"] = now
    level = _gpio27.read()
    # 仅按下触发一次
    if level == 0:
        print("BTN1_DOWN")
        _play_once()


key1 = ExtInt(ExtInt.GPIO27, ExtInt.IRQ_RISING_FALLING, ExtInt.PULL_PU, _on_key, 50)
key1.enable()
print("BTN1_TTS_READY")

while True:
    utime.sleep_ms(200)
