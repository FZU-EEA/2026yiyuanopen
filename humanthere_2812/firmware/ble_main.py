# 独立蓝牙触屏模式 —— 完全不碰 WiFi/MQTT,只用手机/电脑触屏网页模拟人的位置看灯效果。
# 部署:bash tools/deploy_ble_mode.sh (把这个文件拷成设备上的 :main.py)
# 用法:打开 tools/touch_control.html,连接蓝牙 "humanthere2812",触摸/拖动矩形区域。
# 注意:无 if __name__ 守卫(DSLamp 教训:带守卫开机会跳过 main)。
import time
import config as cfg
from ble_source import BleSource
from tracker import Tracker
from renderer import Renderer
from led_out import LedOut


def run():
    led = LedOut(cfg)
    tracker = Tracker(cfg)
    renderer = Renderer(cfg)
    led.fill((0, 0, 0))

    src = BleSource(cfg)
    print("BLE 广播中,设备名:", cfg.BLE_NAME)

    frame_ms = 1000 // cfg.FPS
    last_status = time.ticks_ms()
    while True:
        t0 = time.ticks_ms()
        raw = src.current()
        tracks = tracker.update(raw, t0)
        fb = renderer.render(tracks)
        led.show(fb)
        if time.ticks_diff(t0, last_status) > 1000:
            last_status = t0
            print("connected=%s raw=%d tracks=%d" % (src._connected, len(raw), len(tracks)))
        dt = time.ticks_diff(time.ticks_ms(), t0)
        if dt < frame_ms:
            time.sleep_ms(frame_ms - dt)


run()
