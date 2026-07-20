#!/usr/bin/env python3
# 假 $M 雷达帧发布器 —— 没有真雷达时联调 S3 用。
# 模拟一个人在走廊里来回走(x 扫)且忽远忽近(y 摆),按上游格式发到 broker。
# 帧格式与 stongry/2026yiyuan radar_mmwave 对齐: "$M,x1,y1,v1,x2,y2,v2,x3,y3,v3"
# 坐标: x=沿走廊(±m) y=离右墙(>0m) v=速度(靠近为负)
#
# 用法: python tools/fake_radar_pub.py [host] [topic] [hz]
#   host  默认 192.168.3.199
#   topic 默认 radar/sim/frame  (S3 订 radar/+/frame 能收到)
import sys
import time
import math

import paho.mqtt.client as mqtt

HOST = sys.argv[1] if len(sys.argv) > 1 else "192.168.3.199"
TOPIC = sys.argv[2] if len(sys.argv) > 2 else "radar/sim/frame"
HZ = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0

cli = mqtt.Client(client_id="fake-radar-pub")
cli.connect(HOST, 1883, keepalive=20)
cli.loop_start()
print("publishing '$M' frames -> %s @ %s  (%.0f Hz, Ctrl-C 停)" % (TOPIC, HOST, HZ))

t0 = time.time()
try:
    while True:
        t = time.time() - t0
        x = 1.5 * math.sin(t * 0.5)          # 沿走廊 -1.5..1.5 来回
        y = 1.1 + 0.8 * math.sin(t * 0.23)   # 离右墙 0.3..1.9 忽远忽近
        v = -0.8 * math.cos(t * 0.23)        # 靠近为负
        frame = "$M,%.2f,%.2f,%.2f,0,0,0,0,0,0" % (x, y, v)
        cli.publish(TOPIC, frame, qos=0)
        print("\r" + frame + "        ", end="", flush=True)
        time.sleep(1.0 / HZ)
except KeyboardInterrupt:
    print("\nstop")
finally:
    cli.loop_stop()
    cli.disconnect()
