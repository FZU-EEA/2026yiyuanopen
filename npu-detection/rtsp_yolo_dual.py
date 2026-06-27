#!/usr/bin/env python3
"""双路识别 + 双窗口: 两路 RTSP -> 各自 YOLOv8n 检测画框 -> 各自独立 MJPEG。
CAM1(161)->:8090/stream, CAM2(194)->:8092/stream。UI 安防页两个独立卡片分别拉流。
每路独立读线程 + 自动重连。(8091 被 BLE bridge 占用, CAM2 用 8092)"""
import subprocess, threading, time, sys, os, io, signal
import http.server, socketserver
import numpy as np
sys.path.insert(0, "/opt/npu-test")
from yolov8_npu import letterbox, CLASSES, IMG_SIZE
from yolov8_fast import post_process_fast as post_process
from rknnlite.api import RKNNLite
from PIL import Image, ImageDraw

CAMS = ["192.168.3.161", "192.168.3.194"]   # 两路摄像头
LABELS = ["CAM1 (161)", "CAM2 (194)"]
PORTS = [8090, 8092]                          # 各路独立 MJPEG 端口
W, H = 640, 480
TARGET_FPS = float(os.environ.get("DET_FPS", "2"))
interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0
Y_OFF = (IMG_SIZE[1] - H) // 2
fb = W * H * 3

# --- 每路一个独立 MJPEG 服务 ---
jpegs = [[None], [None]]; jlks = [threading.Lock(), threading.Lock()]
def make_handler(jbuf, jlk):
    class H_(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if not self.path.startswith("/stream"):
                self.send_response(200); self.end_headers(); return
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache"); self.end_headers()
            try:
                while True:
                    with jlk: j = jbuf[0]
                    if j:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(j)).encode() + b"\r\n\r\n" + j + b"\r\n")
                    time.sleep(0.08)
            except (BrokenPipeError, ConnectionResetError): pass
    return H_
class Srv(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
for i, port in enumerate(PORTS):
    hcls = make_handler(jpegs[i], jlks[i])
    threading.Thread(target=lambda p=port, hh=hcls: Srv(("0.0.0.0", p), hh).serve_forever(), daemon=True).start()
    print(f"MJPEG {LABELS[i]} :{port}/stream", flush=True)

rknn = RKNNLite()
assert rknn.load_rknn("/opt/npu-test/yolov8n_rk3568.rknn") == 0 and rknn.init_runtime() == 0
print("NPU ready", flush=True)

stop = False
latest = [None, None]; locks = [threading.Lock(), threading.Lock()]
def reader(idx, host):
    cmd = (f"python3 /opt/npu-test/rtsp_client.py {host} 2>/dev/null | "
        f"gst-launch-1.0 -q fdsrc fd=0 ! h264parse ! avdec_h264 ! videoconvert ! "
        f"videoscale ! video/x-raw,format=RGB,width={W},height={H} ! fdsink fd=1")
    p = [None]; buf = bytearray(fb); mv = memoryview(buf)
    def kill():
        if p[0] is None: return
        try: os.killpg(os.getpgid(p[0].pid), signal.SIGKILL)
        except Exception: pass
    while not stop:
        if p[0] is None or p[0].poll() is not None:
            kill(); time.sleep(3)
            p[0] = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True)
        rd = p[0].stdout; got = 0; ok = True
        while got < fb:
            try: n = rd.readinto(mv[got:])
            except Exception: ok = False; break
            if not n: ok = False; break
            got += n
        if not ok: kill(); p[0] = None; continue
        with locks[idx]: latest[idx] = np.frombuffer(bytes(buf), np.uint8).reshape(H, W, 3)
for i, host in enumerate(CAMS):
    threading.Thread(target=reader, args=(i, host), daemon=True).start()

COLORS = [(0,230,0),(0,180,255),(255,140,0),(255,60,160),(180,80,255)]
def detect_draw(fr, label):
    img = Image.fromarray(fr); dr = ImageDraw.Draw(img)
    inp = np.expand_dims(letterbox(fr, (IMG_SIZE[0], IMG_SIZE[1])), 0)
    boxes, classes, scores = post_process(rknn.inference(inputs=[inp]))
    if classes is not None:
        for box, c, s in zip(boxes, classes, scores):
            x1,y1,x2,y2 = box; y1-=Y_OFF; y2-=Y_OFF
            col = COLORS[int(c)%len(COLORS)]
            dr.rectangle([x1,y1,x2,y2], outline=col, width=3)
            dr.text((x1+2, max(0,y1-11)), f"{CLASSES[int(c)]} {s:.2f}", fill=col)
    dr.rectangle([0,0,150,16], fill=(0,0,0)); dr.text((3,3), label, fill=(255,255,255))
    return img

done = 0; last = time.time()
while True:
    if interval:
        dt = last + interval - time.time()
        if dt > 0: time.sleep(dt)
    last = time.time()
    for i in range(2):                              # 两路顺序各跑一次 NPU, 各推自己端口
        with locks[i]: fr = None if latest[i] is None else latest[i].copy()
        if fr is None: continue
        img = detect_draw(fr, LABELS[i])
        b = io.BytesIO(); img.save(b, "JPEG", quality=72)
        with jlks[i]: jpegs[i][0] = b.getvalue()
    done += 1
    if done % 20 == 0: print(f"已推送 {done} 轮(两路)", flush=True)
