#!/usr/bin/env python3
# 实时打印真实雷达位置 —— 标定用。站到已知点上,记下打印出的 (x,y)。
# 用法: python tools/live_position_monitor.py [秒数,默认30]
import sys
import time
import paho.mqtt.client as mqtt

HOST, USER, PASS = "114.66.31.212", "dslamp", "Relay-DsLamp-2026"
SECS = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0


def on_connect(c, u, f, rc, *a):
    print("connected rc=%s, 订阅 radar/+/frame ..." % rc)
    c.subscribe("radar/+/frame", qos=0)


def on_message(c, u, msg):
    s = msg.payload.decode("utf-8", "ignore").strip()
    if not s.startswith("$M,"):
        return
    parts = [p for p in s[3:].split(",") if p != ""]
    try:
        v = [float(x) for x in parts]
    except ValueError:
        return
    if len(v) < 9:
        return
    now = time.strftime("%H:%M:%S")
    shown = False
    for k in range(3):
        x, y, sp = v[k * 3], v[k * 3 + 1], v[k * 3 + 2]
        if x == 0 and y == 0:
            continue
        print("\r[%s] x=%+6.2f  y=%5.2f  v=%+5.2f          " % (now, x, y, sp), end="", flush=True)
        shown = True
    if not shown:
        print("\r[%s] (无目标)                              " % now, end="", flush=True)


cli = mqtt.Client(client_id="live-monitor-%d" % int(time.time() * 1000 % 100000))
cli.username_pw_set(USER, PASS)
cli.on_connect = on_connect
cli.on_message = on_message
cli.connect(HOST, 1883, keepalive=20)
cli.loop_start()
print("实时监控 %.0f 秒(Ctrl-C 提前停)... 站到目标点上看数值" % SECS)
try:
    time.sleep(SECS)
except KeyboardInterrupt:
    pass
cli.loop_stop()
print("\nstop")
