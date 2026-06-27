#!/usr/bin/env python3
"""识别 + MJPEG 输出: 在帧上画检测框 -> JPEG -> 8090/stream 供 Slint UI 显示。
UI 的 CAM_URL=http://127.0.0.1:8090/stream, 现有摄像头窗口直接读取, 无需改 UI。
坐标: YOLO 在 letterbox 640x640 上检测, 原图 640x480 居中(y 偏移 80), 画框时 y-80。
"""
import subprocess, threading, time, sys, os, io
import http.server, socketserver
import numpy as np
sys.path.insert(0, "/opt/npu-test")
from yolov8_npu import letterbox, CLASSES, IMG_SIZE
from yolov8_fast import post_process_fast as post_process
from rknnlite.api import RKNNLite
from PIL import Image, ImageDraw

W, H = 640, 480
N = int(sys.argv[1]) if len(sys.argv) > 1 else 100000
TARGET_FPS = float(os.environ.get("DET_FPS", "3"))
interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0
Y_OFF = (IMG_SIZE[1] - H) // 2          # letterbox 顶部偏移 = 80

# --- MJPEG HTTP 服务 (8090/stream) ---
latest_jpeg = [None]; jlk = threading.Lock()
class H_(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if not self.path.startswith("/stream"):
            self.send_response(200); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            while True:
                with jlk: j = latest_jpeg[0]
                if j:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n"
                                     b"Content-Length: " + str(len(j)).encode() + b"\r\n\r\n")
                    self.wfile.write(j); self.wfile.write(b"\r\n")
                time.sleep(0.08)
        except (BrokenPipeError, ConnectionResetError):
            pass
class Srv(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
threading.Thread(target=lambda: Srv(("0.0.0.0", 8090), H_).serve_forever(), daemon=True).start()
print("MJPEG 服务已起 :8090/stream", flush=True)

# --- NPU + 解码管线 ---
rknn = RKNNLite()
assert rknn.load_rknn("/opt/npu-test/yolov8s_rk3568.rknn") == 0 and rknn.init_runtime() == 0
print("NPU ready", flush=True)
# shell 管道: rtsp_client 拉H264 | gst 解码出RGB (这种接线实测稳, Python stdin=stdout 会丢帧)
import signal
PIPE_CMD = ("python3 /opt/npu-test/rtsp_client.py 2>/dev/null | "
    "gst-launch-1.0 -q fdsrc fd=0 ! h264parse ! avdec_h264 ! videoconvert ! "
    f"videoscale ! video/x-raw,format=RGB,width={W},height={H} ! fdsink fd=1")
fb = W*H*3; stop = False
latest = [None]; lk = threading.Lock()
gst = [None]
def spawn_pipe():
    return subprocess.Popen(PIPE_CMD, shell=True, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True)
def kill_pipe(p):
    if p is None: return
    try: os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except Exception: pass
def reader():                          # 自动重连: 管道死了就杀旧组+等会话释放+重启
    buf = bytearray(fb); mv = memoryview(buf)
    while not stop:
        if gst[0] is None or gst[0].poll() is not None:
            kill_pipe(gst[0]); time.sleep(3); gst[0] = spawn_pipe()
        rd = gst[0].stdout; got = 0; ok = True
        while got < fb:
            try: n = rd.readinto(mv[got:])
            except Exception: ok = False; break
            if not n: ok = False; break
            got += n
        if not ok:
            kill_pipe(gst[0]); gst[0] = None; continue
        with lk: latest[0] = np.frombuffer(bytes(buf), np.uint8).reshape(H, W, 3)
threading.Thread(target=reader, daemon=True).start()

done = 0; last = time.time()
COLORS = [(0,230,0),(0,180,255),(255,140,0),(255,60,160),(180,80,255)]
while done < N:
    if interval:
        dt = last + interval - time.time()
        if dt > 0: time.sleep(dt)
    with lk: fr = latest[0]; latest[0] = None
    if fr is None: time.sleep(0.003); continue
    last = time.time()
    inp = np.expand_dims(letterbox(fr, (IMG_SIZE[0], IMG_SIZE[1])), 0)
    boxes, classes, scores = post_process(rknn.inference(inputs=[inp]))
    img = Image.fromarray(fr); dr = ImageDraw.Draw(img)
    if classes is not None:
        for box, c, s in zip(boxes, classes, scores):
            x1, y1, x2, y2 = box
            y1 -= Y_OFF; y2 -= Y_OFF       # letterbox -> 原图坐标
            col = COLORS[int(c) % len(COLORS)]
            dr.rectangle([x1, y1, x2, y2], outline=col, width=3)
            dr.text((x1+2, max(0, y1-11)), f"{CLASSES[int(c)]} {s:.2f}", fill=col)
    b = io.BytesIO(); img.save(b, "JPEG", quality=70)
    with jlk: latest_jpeg[0] = b.getvalue()
    done += 1
    if done % 30 == 0: print(f"已推送 {done} 帧", flush=True)
stop = True; kill_pipe(gst[0]); rknn.release()
