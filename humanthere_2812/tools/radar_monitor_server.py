#!/usr/bin/env python3
# 雷达实时监看网页 —— 复用固件同一套 tracker/renderer,浏览器里看到的
# 和板子上应该渲染的效果完全一致(同一份逻辑,不是另画一遍)。
#
# 用法: python tools/radar_monitor_server.py
# 打开: http://127.0.0.1:8899/
import sys
import os
import json
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "firmware"))
import config as cfg
from mqtt_source import parse_frame
from tracker import Tracker
from renderer import Renderer
from led_out import _c255, apply_floor  # 复用真实设备端 gamma+保底逻辑,预览才跟物理灯条一致

import paho.mqtt.client as mqtt

PORT = 8899
_lock = threading.Lock()
_state = {"raw": [], "raw_t": 0.0, "targets": [], "leds": []}

tracker = Tracker(cfg)
renderer = Renderer(cfg)
_gamma_lut = [int((i / 255.0) ** cfg.GAMMA * 255.0 + 0.5) for i in range(256)]
_floor = int(cfg.MIN_BRIGHTNESS * 255)


def _to_device_rgb(raw_px):
    """跟 led_out.LedOut.show() 完全一样的一套:MASTER→gamma→保底亮度。
    这样浏览器预览才是物理灯条实际会显示的颜色,不是渲染器的线性原始值。"""
    R = _gamma_lut[_c255(raw_px[0] * cfg.MASTER)]
    G = _gamma_lut[_c255(raw_px[1] * cfg.MASTER)]
    B = _gamma_lut[_c255(raw_px[2] * cfg.MASTER)]
    return list(apply_floor(R, G, B, _floor))


def _on_connect(c, u, f, rc, *a):
    print("mqtt connect rc=%s" % rc)
    c.subscribe(cfg.MQTT_TOPIC, qos=0)


def _on_message(c, u, msg):
    s = msg.payload.decode("utf-8", "ignore").strip()
    dets = parse_frame(s)
    if dets is None:
        return
    with _lock:
        _state["raw"] = dets
        _state["raw_t"] = time.time()


def _mqtt_thread():
    cli = mqtt.Client(client_id="radar-monitor-web")
    if cfg.MQTT_USER:
        cli.username_pw_set(cfg.MQTT_USER, cfg.MQTT_PASS)
    cli.on_connect = _on_connect
    cli.on_message = _on_message
    cli.connect(cfg.MQTT_HOST, cfg.MQTT_PORT, keepalive=20)
    cli.loop_forever()


def _render_thread():
    """按固件同样的节奏跑 tracker.update -> renderer.render,结果存下来给网页轮询。
    跟 firmware/main.py 保持一致的"断线冻结"语义:太久没收到任何消息(含"没人"的
    有效帧)→ 冻结,不喂 tracker、不重渲染,画面维持断线前最后一帧;真收到过
    有效帧(哪怕内容是"没人")→ 照常渲染,该淡出淡出。"""
    while True:
        now = time.time() * 1000.0
        with _lock:
            stale = (time.time() - _state["raw_t"]) * 1000 > cfg.FEED_STALE
            raw = None if stale else _state["raw"]
        if raw is not None:
            tracks = tracker.update(raw, now)
            fb = renderer.render(tracks)
            leds = [_to_device_rgb(px) for px in fb]   # 立即转换消费,不跨帧持有 fb 引用(复用缓冲区陷阱)
            with _lock:
                _state["targets"] = [dict(t) for t in tracks]
                _state["leds"] = leds
        # else: 断线冻结,不动 _state["leds"]/["targets"],保持上次画面
        time.sleep(1.0 / cfg.FPS)


HTML_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>humanthere_2812 radar monitor</title>
<style>
body{background:#111;color:#ddd;font-family:monospace;padding:16px}
#strip{display:flex;height:40px;border:1px solid #444;margin:12px 0;overflow:hidden}
#strip div{flex:1}
#raw,#targets{white-space:pre;font-size:13px;line-height:1.5}
h3{margin:8px 0 4px}
</style></head>
<body>
<h2>humanthere_2812 &mdash; 实时雷达/灯条监看</h2>
<h3>灯条预览(__LED_COUNT__ 颗,与固件 renderer 同一套逻辑)</h3>
<div id="strip"></div>
<h3>原始雷达帧</h3>
<div id="raw">等待数据...</div>
<h3>渲染目标(px/py/alpha)</h3>
<div id="targets"></div>
<script>
const N = __LED_COUNT__;
const strip = document.getElementById('strip');
for (let i=0;i<N;i++){ const d=document.createElement('div'); strip.appendChild(d); }
async function tick(){
  try{
    const r = await fetch('/frame'); const j = await r.json();
    const cells = strip.children;
    for (let i=0;i<N;i++){
      const [rr,gg,bb] = j.leds[i] || [0,0,0];
      cells[i].style.background = `rgb(${rr},${gg},${bb})`;
    }
    document.getElementById('raw').textContent =
      j.raw.length ? j.raw.map(d=>`x=${d.x.toFixed(2)}  y=${d.y.toFixed(2)}  v=${d.v.toFixed(2)}`).join('\\n')
                   : '(无原始检测 / 数据过期)';
    document.getElementById('targets').textContent =
      j.targets.length ? j.targets.map(t=>`px=${t.px.toFixed(2)}m  py=${t.py.toFixed(2)}m  alpha=${t.alpha.toFixed(2)}`).join('\\n')
                        : '(无活跃目标)';
  } catch(e){ document.getElementById('raw').textContent = 'fetch 失败: '+e; }
  setTimeout(tick, 100);
}
tick();
</script>
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默,别刷屏

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            body = HTML_PAGE.replace("__LED_COUNT__", str(cfg.LED_COUNT)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/frame":
            with _lock:
                payload = json.dumps({
                    "raw": _state["raw"],
                    "targets": _state["targets"],
                    "leds": _state["leds"],
                }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    threading.Thread(target=_mqtt_thread, daemon=True).start()
    threading.Thread(target=_render_thread, daemon=True).start()
    print("监看页面: http://127.0.0.1:%d/  (Ctrl-C 停)" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
