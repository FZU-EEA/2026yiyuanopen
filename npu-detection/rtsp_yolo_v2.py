#!/usr/bin/env python3
"""板子端识别管线 (优化版 final):
[进程]rtsp_client解包 ->[进程]gst软解 ->[读线程]readinto排空只留最新帧
->[主]精确sleep限速, 抓最新帧跑 YOLOv8n NPU。
优化: 后处理45->2ms / 拉流独立进程免GIL / readinto读取 / 丢帧取最新降延迟 / nice不抢UI
"""
import subprocess, threading, time, sys, os
import numpy as np
sys.path.insert(0, "/opt/npu-test")
from yolov8_npu import letterbox, CLASSES, IMG_SIZE
from yolov8_fast import post_process_fast as post_process
from rknnlite.api import RKNNLite

W, H = 640, 480
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
TARGET_FPS = float(os.environ.get("DET_FPS", "3"))
interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0

rknn = RKNNLite()
assert rknn.load_rknn("/opt/npu-test/yolov8s_rk3568.rknn") == 0 and rknn.init_runtime() == 0
print("NPU ready", flush=True)

rtsp = subprocess.Popen(["python3", "/opt/npu-test/rtsp_client.py"],
    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
gst = subprocess.Popen(
    ["gst-launch-1.0", "-q", "fdsrc", "fd=0", "!", "h264parse", "!",
     "avdec_h264", "!", "videoconvert", "!", "videoscale", "!",
     f"video/x-raw,format=RGB,width={W},height={H}", "!", "fdsink", "fd=1"],
    stdin=rtsp.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)

fb = W * H * 3
rd = gst.stdout
stop = False
latest = [None]; lk = threading.Lock()
def reader():                         # readinto 排空管道, 只留最新帧
    buf = bytearray(fb); mv = memoryview(buf)
    while not stop:
        got = 0
        while got < fb:
            n = rd.readinto(mv[got:])
            if not n: return
            got += n
        arr = np.frombuffer(bytes(buf), np.uint8).reshape(H, W, 3)
        with lk: latest[0] = arr
threading.Thread(target=reader, daemon=True).start()

done = 0; t0 = time.time(); last = time.time()
while done < N:
    if interval:
        dt = last + interval - time.time()
        if dt > 0: time.sleep(dt)
    with lk:
        fr = latest[0]; latest[0] = None
    if fr is None:
        time.sleep(0.003); continue
    last = time.time()
    inp = np.expand_dims(letterbox(fr, (IMG_SIZE[0], IMG_SIZE[1])), 0)
    boxes, classes, scores = post_process(rknn.inference(inputs=[inp]))
    done += 1
    if done <= 3 or done % 5 == 0:
        if classes is None:
            print(f"[帧{done}] 无目标", flush=True)
        else:
            tags = ", ".join(f"{CLASSES[int(c)]}:{s:.2f}" for c, s in zip(classes, scores))
            print(f"[帧{done}] {len(classes)}个: {tags}", flush=True)
fps = done / (time.time() - t0) if done else 0
print(f"=== {done}帧, {fps:.1f} FPS (限速{TARGET_FPS:.0f}fps) ===", flush=True)
stop = True
gst.terminate(); rtsp.terminate(); rknn.release()
