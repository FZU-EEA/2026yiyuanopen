#!/usr/bin/env python3
"""门口人脸门禁: 拉流 -> RetinaFace 检测 -> ArcFace 识别家人 -> 绊线判进/出 -> 联动后端在场状态。
用法:
  python3 face_door_monitor.py enroll <dad|mom|kid|gran> [次数]   # 现场采集某家人模板
  python3 face_door_monitor.py list                               # 看已录入的人
  python3 face_door_monitor.py run                                # 跑监控(默认)
环境变量: DOOR_HOST(默认161) DET_FPS(默认3) LINE_X(绊线x比例0~1,默认0.5)
          DIR_ENTER(L2R=左到右算进门,默认L2R) SIM_THR(识别阈值,默认0.42)
"""
import sys, os, io, time, json, threading, subprocess, signal, urllib.request
import numpy as np
sys.path.insert(0, "/opt/npu-test")
from PIL import Image, ImageDraw
from rknnlite.api import RKNNLite
import face_lib as F

NPU = "/opt/npu-test"
TEMPL = f"{NPU}/face_templates.npz"
NAMES = {"dad": "爸爸", "mom": "妈妈", "kid": "小明", "gran": "奶奶"}
W, H = 640, 480
DOOR_HOST = os.environ.get("DOOR_HOST", "192.168.3.161")
DET_FPS = float(os.environ.get("DET_FPS", "3"))
SIM_THR = float(os.environ.get("SIM_THR", "0.42"))
LINE_X = float(os.environ.get("LINE_X", "0.5"))
DIR_ENTER = os.environ.get("DIR_ENTER", "L2R")
BACKEND = "http://127.0.0.1:8765"

# ---- 模型 ----
def load_models():
    rd = RKNNLite(); assert rd.load_rknn(f"{NPU}/retinaface_rk3568.rknn") == 0 and rd.init_runtime() == 0, "retina load fail"
    ra = RKNNLite(); assert ra.load_rknn(f"{NPU}/arcface_rk3568.rknn") == 0 and ra.init_runtime() == 0, "arc load fail"
    return rd, ra

# ---- 模板存取 ----
def load_templates():
    if not os.path.exists(TEMPL):
        return {}
    d = np.load(TEMPL)
    return {k: d[k] for k in d.files}

def save_templates(t):
    np.savez(TEMPL, **t)

def match(emb, templates):
    best_id, best_s = None, -1.0
    for fid, arr in templates.items():
        s = float(np.max(arr @ emb))          # 余弦(都已归一化)
        if s > best_s:
            best_s, best_id = s, fid
    return (best_id, best_s) if best_s >= SIM_THR else (None, best_s)

# ---- 拉流(shell 管道, 自动重连; 与 dual 同款) ----
def start_reader(host, latest, lk, stop):
    cmd = (f"python3 {NPU}/rtsp_client.py {host} 2>/dev/null | "
           f"gst-launch-1.0 -q fdsrc fd=0 ! h264parse ! avdec_h264 ! videoconvert ! "
           f"videoscale ! video/x-raw,format=RGB,width={W},height={H} ! fdsink fd=1")
    fb = W*H*3
    def kill(p):
        try: os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except Exception: pass
    def run():
        p = [None]; buf = bytearray(fb); mv = memoryview(buf)
        while not stop[0]:
            if p[0] is None or p[0].poll() is not None:
                if p[0]: kill(p[0])
                time.sleep(3)
                p[0] = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True)
            got = 0; ok = True
            while got < fb:
                try: n = p[0].stdout.readinto(mv[got:])
                except Exception: ok = False; break
                if not n: ok = False; break
                got += n
            if not ok:
                kill(p[0]); p[0] = None; continue
            with lk: latest[0] = np.frombuffer(bytes(buf), np.uint8).reshape(H, W, 3)
    threading.Thread(target=run, daemon=True).start()

# ================= 录入 =================
def do_enroll(fid, n=8):
    assert fid in NAMES, f"未知家人 {fid}, 选 {list(NAMES)}"
    rd, ra = load_models()
    latest = [None]; lk = threading.Lock(); stop = [False]
    start_reader(DOOR_HOST, latest, lk, stop)
    print(f"[录入] {NAMES[fid]} —— 请正对摄像头, 采集 {n} 张...", flush=True)
    embs = []; t0 = time.time()
    while len(embs) < n and time.time()-t0 < 60:
        with lk: fr = None if latest[0] is None else latest[0].copy()
        if fr is None: time.sleep(0.1); continue
        faces = F.detect_faces(rd, fr, 0.6)
        if not faces:
            time.sleep(0.2); continue
        f = max(faces, key=lambda d: (d[2]-d[0])*(d[3]-d[1]))   # 取最大的脸
        emb = F.embed(ra, F.align_face(fr, f[5:15]))
        embs.append(emb)
        print(f"  采到 {len(embs)}/{n} (脸宽 {int(f[2]-f[0])}px, score {f[4]:.2f})", flush=True)
        time.sleep(0.5)
    stop[0] = True
    if not embs:
        print("没采到脸, 失败"); return
    t = load_templates()
    arr = np.array(embs, dtype=np.float32)
    t[fid] = np.vstack([t[fid], arr]) if fid in t else arr
    save_templates(t)
    print(f"[完成] {NAMES[fid]} 现有模板 {t[fid].shape[0]} 条", flush=True)

def do_list():
    t = load_templates()
    if not t: print("还没录入任何人"); return
    for fid, arr in t.items():
        print(f"  {NAMES.get(fid, fid)} ({fid}): {arr.shape[0]} 条模板")

# ================= 联动后端 =================
_last_evt = {}
def set_presence(fid, present):
    now = time.time()
    if now - _last_evt.get((fid, present), 0) < 25:   # 同一人同方向 25s 冷却
        return
    _last_evt[(fid, present)] = now
    try:
        req = urllib.request.Request(f"{BACKEND}/api/family/{fid}/presence",
            data=json.dumps({"present": present}).encode(),
            headers={"Content-Type": "application/json"}, method="PUT")
        urllib.request.urlopen(req, timeout=3).read()
        print(f"[联动] {NAMES.get(fid,fid)} -> {'到家' if present else '离开'}", flush=True)
    except Exception as e:
        print(f"[联动失败] {e}", flush=True)

# ================= 跟踪 + 绊线 =================
class Track:
    __slots__ = ("box", "cx_hist", "votes", "miss", "fired")
    def __init__(self, box, cx):
        self.box = box; self.cx_hist = [cx]; self.votes = {}; self.miss = 0; self.fired = False

def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1]); x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0, x2-x1), max(0, y2-y1); inter = iw*ih
    ua = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter
    return inter/ua if ua > 0 else 0

# ================= 运行 =================
def do_run():
    rd, ra = load_models()
    templates = load_templates()
    print(f"[启动] 门口={DOOR_HOST} 已录入={list(templates)} 绊线x={LINE_X} 进门方向={DIR_ENTER}", flush=True)
    latest = [None]; lk = threading.Lock(); stop = [False]
    start_reader(DOOR_HOST, latest, lk, stop)

    # 调试 MJPEG :8093
    jpg = [None]; jlk = threading.Lock()
    import http.server, socketserver
    class Hd(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame"); self.end_headers()
            try:
                while True:
                    with jlk: j = jpg[0]
                    if j: self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "+str(len(j)).encode()+b"\r\n\r\n"+j+b"\r\n")
                    time.sleep(0.08)
            except Exception: pass
    class Srv(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
    threading.Thread(target=lambda: Srv(("0.0.0.0", 8093), Hd).serve_forever(), daemon=True).start()
    print("调试流 :8093/stream", flush=True)

    tracks = []
    lx = int(LINE_X*W)
    interval = 1.0/DET_FPS if DET_FPS > 0 else 0
    last = time.time()
    while True:
        if interval:
            dt = last+interval-time.time()
            if dt > 0: time.sleep(dt)
        with lk: fr = None if latest[0] is None else latest[0].copy()
        if fr is None: time.sleep(0.02); continue
        last = time.time()
        faces = F.detect_faces(rd, fr, 0.5)

        dets = []
        for f in faces:
            box = tuple(map(int, f[:4])); cx = (box[0]+box[2])//2
            fid, sim = None, 0.0
            if templates and (f[2]-f[0]) > 40:           # 太小的脸不认
                emb = F.embed(ra, F.align_face(fr, f[5:15]))
                fid, sim = match(emb, templates)
            dets.append((box, cx, fid, sim))

        # 关联到已有轨迹(IoU 最大)
        used = set()
        for box, cx, fid, sim in dets:
            best, bi = 0.3, -1
            for i, tr in enumerate(tracks):
                if i in used: continue
                v = iou(box, tr.box)
                if v > best: best, bi = v, i
            if bi >= 0:
                tr = tracks[bi]; used.add(bi)
                prev_cx = tr.cx_hist[-1]; tr.box = box; tr.cx_hist.append(cx); tr.miss = 0
                if fid: tr.votes[fid] = tr.votes.get(fid, 0)+1
                # 绊线判向
                if not tr.fired and ((prev_cx < lx <= cx) or (prev_cx >= lx > cx)):
                    who = max(tr.votes, key=tr.votes.get) if tr.votes else None
                    if who:
                        l2r = cx > prev_cx
                        enter = (l2r == (DIR_ENTER == "L2R"))
                        set_presence(who, enter); tr.fired = True
            else:
                t = Track(box, cx)
                if fid: t.votes[fid] = 1
                tracks.append(t)
        for i, tr in enumerate(tracks):
            if i not in used: tr.miss += 1
        tracks = [t for t in tracks if t.miss < 15]

        # 画面(调试流)
        img = Image.fromarray(fr); dr = ImageDraw.Draw(img)
        dr.line([(lx, 0), (lx, H)], fill=(255, 80, 80), width=2)
        for box, cx, fid, sim in dets:
            col = (0, 230, 0) if fid else (255, 180, 0)
            dr.rectangle(box, outline=col, width=2)
            label = f"{NAMES.get(fid, '?')} {sim:.2f}" if fid else f"陌生 {sim:.2f}"
            dr.text((box[0]+2, max(0, box[1]-11)), label, fill=col)
        b = io.BytesIO(); img.save(b, "JPEG", quality=72)
        with jlk: jpg[0] = b.getvalue()

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "enroll":
        do_enroll(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 8)
    elif cmd == "list":
        do_list()
    else:
        do_run()
