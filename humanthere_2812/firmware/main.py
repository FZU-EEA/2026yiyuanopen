# 主程序:WiFi → MQTT → 主循环。
# 注意:无 if __name__ 守卫(DSLamp 教训:带守卫开机会跳过 main)。
import time
import config as cfg
import netprov              # BLE 一键配网 + 自动连 114 云端(与雷达桥/台灯同一套)
from mqtt_source import MqttSource
from tracker import Tracker
from renderer import Renderer
from led_out import LedOut


def connect_wifi():
    # 一键配网:首次开机没配过 WiFi → 开 BLE 等 App 配网(App 里选 WiFi、填密码);
    # 配过 → 自动连(凭据存 flash netcfg.json)。broker/凭据由 netprov 内置(114 云端中继)。
    ok = netprov.ensure_wifi(name=cfg.MQTT_CLIENT_ID)
    print("wifi:", ok)
    return ok


def run():
    led = LedOut(cfg)
    tracker = Tracker(cfg)
    renderer = Renderer(cfg)
    led.fill((0, 0, 0))

    connect_wifi()
    src = MqttSource(cfg)
    try:
        src.connect()
        print("mqtt connected:", cfg.MQTT_TOPIC)
    except Exception as e:
        print("mqtt connect fail:", e)   # 断网也继续跑(渲无人渐隐),不卡死

    frame_ms = 1000 // cfg.FPS
    last_status = time.ticks_ms()
    while True:
        t0 = time.ticks_ms()
        try:
            src.poll()
        except Exception as e:
            print("poll err:", e)
        raw = src.current()
        if raw is not None:
            # 正常收到过有效帧(可能是"有人"也可能是"确实没人")→ 照常渲染
            tracks = tracker.update(raw, t0)
            fb = renderer.render(tracks)
            led.show(fb)
            n_tracks = len(tracks)
        else:
            # 断线/太久没收到任何消息 → 冻结:不喂tracker、不重新渲染、不重写LED,
            # 画面维持断线前最后一帧,直到重新收到数据(而不是当"没人"淡出黑掉)
            n_tracks = len(tracker.tracks)
        if time.ticks_diff(t0, last_status) > 1000:   # 临时诊断:每秒打一次状态
            last_status = t0
            raw_desc = str(len(raw)) if raw is not None else "STALE(冻结画面)"
            print("rx=%d raw=%s tracks=%d" % (src.rx_count, raw_desc, n_tracks))
        dt = time.ticks_diff(time.ticks_ms(), t0)
        if dt < frame_ms:
            time.sleep_ms(frame_ms - dt)


run()
