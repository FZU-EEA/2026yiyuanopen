# -*- coding: utf-8 -*-
"""Visual glove calibration server (browser UI + serial backend).

Backend (this file, Python stdlib + pyserial):
  * opens the glove REPL port (right=COM60, left=COM89), injects the fast
    sensor stream payload once if the port is silent, parses frames in a
    background thread, keeps a rolling buffer.
  * serves a single-page UI and a few JSON endpoints.

Frontend (embedded HTML/JS): live 5-channel bars + IMU, guided calibration
(baseline / per-finger / fist / level / save) with auto channel->finger mapping.

Run:
    python glove_calib_server.py --port COM60 --hand R
    # then open http://localhost:8770  in Chrome/Edge

Output: esp_gloves/calib_<hand>.json  (open[5], fist[5], imu_level[3],
finger_map, finger_pressed) — compatible with the ar-glove Calib shape.
"""
import argparse
import json
import os
import threading
import time
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import serial

HERE = os.path.dirname(os.path.abspath(__file__))
PAYLOAD = os.path.join(HERE, "bletest", "stream_sensors_repl.py")
FINGERS = ["thumb", "index", "middle", "ring", "pinky"]
FINGER_CN = {"thumb": "拇指", "index": "食指", "middle": "中指",
             "ring": "无名指", "pinky": "小指"}


class Reader:
    """Background serial reader: injects stream if needed, parses frames."""

    def __init__(self, port, baud):
        self.port = port
        self.baud = baud
        self.ser = None
        self.latest = None            # (bend[5], accel|None, gyro|None)
        self.buf = deque(maxlen=4000)  # (t, bend[5], accel|None)
        self.fmt = "?"
        self.err = None
        self.lock = threading.Lock()
        self.running = True

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _open_and_prime(self):
        self.ser = serial.Serial(self.port, self.baud, timeout=0.05)
        # detect existing stream
        t0 = time.time()
        b = b""
        while time.time() - t0 < 1.2:
            b += self.ser.read(self.ser.in_waiting or 1)
            if b"D," in b:
                self.fmt = "fast"; return
            if b"b=[" in b:
                self.fmt = "fw"; return
            time.sleep(0.05)
        # silent -> inject fast stream payload into REPL
        code = open(PAYLOAD, "rb").read().replace(b"\r\n", b"\n")
        self.ser.write(b"\r\x03\x03"); time.sleep(0.4); self.ser.read(self.ser.in_waiting or 1)
        self.ser.write(b"\x05"); time.sleep(0.3); self.ser.read(self.ser.in_waiting or 1)
        for i in range(0, len(code), 128):
            self.ser.write(code[i:i + 128]); time.sleep(0.02); self.ser.read(self.ser.in_waiting or 0)
        self.ser.write(b"\x04"); time.sleep(0.5)
        self.fmt = "fast"

    def _run(self):
        try:
            self._open_and_prime()
        except Exception as e:
            self.err = "%s: %s" % (type(e).__name__, e)
            return
        line = b""
        while self.running:
            try:
                n = self.ser.in_waiting
                data = self.ser.read(n or 1)
            except Exception as e:
                self.err = "read: %s" % e
                time.sleep(0.5); continue
            if not data:
                continue
            line += data
            while b"\n" in line:
                idx = line.find(b"\n")
                one = line[:idx]; line = line[idx + 1:]
                r = self._parse(one)
                if r:
                    with self.lock:
                        self.latest = r
                        self.buf.append((time.time(), r[0], r[1]))

    @staticmethod
    def _parse(line):
        line = line.strip()
        if line.startswith(b"D,"):
            try:
                p = [int(x) for x in line[2:].split(b",")]
                return p[6:11], (p[0], p[1], p[2]), (p[3], p[4], p[5])
            except Exception:
                return None
        if b"b=[" in line and b"[glove]" in line:
            try:
                inside = line.split(b"b=[", 1)[1].split(b"]", 1)[0]
                b = [int(x) for x in inside.split()]
                if len(b) == 5:
                    return b, None, None
            except Exception:
                return None
        return None

    def snapshot(self):
        with self.lock:
            return self.latest, self.fmt, self.err, len(self.buf)

    def capture(self, secs):
        t0 = time.time()
        time.sleep(secs)
        with self.lock:
            rows = [x for x in self.buf if x[0] >= t0]
        bends = [r[1] for r in rows]
        accels = [r[2] for r in rows if r[2]]
        med = None
        if bends:
            med = [sorted(b[i] for b in bends)[len(bends) // 2] for i in range(5)]
        acc = accels[-1] if accels else None
        return med, acc, len(bends)


# ---------------- session ----------------
def session_path(hand):
    return os.path.join(HERE, "calib_session_%s.json" % hand)


def load_session(hand):
    p = session_path(hand)
    if os.path.exists(p):
        return json.load(open(p, encoding="utf-8"))
    return {"hand": hand, "open": None, "fist": None, "imu_level": None,
            "map": {}, "finger_pressed": {}}


def save_session(hand, s):
    json.dump(s, open(session_path(hand), "w", encoding="utf-8"),
              indent=2, ensure_ascii=False)


READER = None
HAND = "R"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/":
            self._send(200, HTML, "text/html"); return
        if u.path == "/data":
            latest, fmt, err, n = READER.snapshot()
            bend, acc, gyr = (latest if latest else (None, None, None))
            self._send(200, {"bend": bend, "accel": acc, "gyro": gyr,
                             "fmt": fmt, "err": err, "n": n}); return
        if u.path == "/session":
            self._send(200, load_session(HAND)); return
        if u.path == "/capture":
            step = q.get("step", [""])[0]
            secs = float(q.get("secs", ["4"])[0])
            self._send(200, self._capture(step, q.get("name", [""])[0], secs)); return
        if u.path == "/save":
            self._send(200, self._save()); return
        if u.path == "/reset":
            save_session(HAND, {"hand": HAND, "open": None, "fist": None,
                                "imu_level": None, "map": {}, "finger_pressed": {}})
            self._send(200, {"ok": True}); return
        self._send(404, {"err": "not found"})

    def _capture(self, step, name, secs):
        s = load_session(HAND)
        # left firmware debug stream is ~0.8 Hz -> need a longer window for
        # enough samples; the fast injected stream (~15 Hz) keeps the short one.
        if READER.fmt == "fw":
            secs = max(secs, 8.0)
        med, acc, n = READER.capture(secs)
        if not med:
            return {"ok": False, "msg": "无数据(端口静默?Thonny占用?)", "n": n}
        if step == "baseline":
            s["open"] = med
            if acc:
                s["imu_level"] = list(acc)
            save_session(HAND, s)
            return {"ok": True, "step": step, "open": med, "accel": acc, "n": n}
        if step == "finger":
            if name not in FINGERS:
                return {"ok": False, "msg": "bad finger"}
            base = s.get("open") or [0] * 5
            delta = [med[i] - base[i] for i in range(5)]
            ch = max(range(5), key=lambda i: abs(delta[i]))
            s.setdefault("map", {})[str(ch)] = name
            s.setdefault("finger_pressed", {})[name] = med[ch]
            save_session(HAND, s)
            return {"ok": True, "step": step, "name": name, "ch": ch,
                    "delta": delta, "pressed": med[ch], "n": n}
        if step == "fist":
            s["fist"] = med
            save_session(HAND, s)
            return {"ok": True, "step": step, "fist": med, "n": n}
        if step == "level":
            if acc:
                s["imu_level"] = list(acc)
                save_session(HAND, s)
                return {"ok": True, "step": step, "imu_level": list(acc), "n": n}
            return {"ok": False, "msg": "此流无IMU(左手固件调试流)"}
        return {"ok": False, "msg": "unknown step"}

    def _save(self):
        s = load_session(HAND)
        if not s.get("open") or not s.get("fist"):
            return {"ok": False, "msg": "需先采 静息基线 和 握拳"}
        fmap = {int(k): v for k, v in s.get("map", {}).items()}
        calib = {"hand": HAND, "open": s["open"], "fist": s["fist"],
                 "imu_level": s.get("imu_level") or [0, 0, 1000],
                 "finger_map": [fmap.get(i, "ch%d" % i) for i in range(5)],
                 "finger_pressed": s.get("finger_pressed", {})}
        out = os.path.join(HERE, "calib_%s.json" % HAND)
        json.dump(calib, open(out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        return {"ok": True, "path": out, "calib": calib}


HTML = r"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>手套校准</title><style>
*{box-sizing:border-box}body{margin:0;background:#0a0e0a;color:#7bff59;
font-family:"JetBrains Mono",Consolas,monospace}
h1{font-size:18px;letter-spacing:2px;margin:14px 18px;color:#9dff85}
.wrap{display:flex;gap:18px;padding:0 18px 24px;flex-wrap:wrap}
.card{background:#0f160f;border:1px solid #20351f;border-radius:8px;padding:16px;flex:1;min-width:340px}
.bars{display:flex;gap:14px;align-items:flex-end;height:280px;padding-top:10px}
.bar{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%}
.bfill{width:100%;background:linear-gradient(#7bff59,#2f8f1f);border-radius:4px 4px 0 0;transition:height .05s linear;min-height:2px}
.bfill.hot{background:linear-gradient(#ff6b6b,#c0392b)}
.blabel{margin-top:6px;font-size:12px;color:#6a9a5e}.bval{font-size:14px;margin-top:2px}
.bch{font-size:11px;color:#4f7a45}
.imu{font-size:13px;line-height:1.8;color:#8fd}
button{background:#16240f;color:#9dff85;border:1px solid #2f5022;border-radius:6px;
padding:9px 12px;font-family:inherit;font-size:13px;cursor:pointer;margin:4px 4px 4px 0}
button:hover{background:#1e3315}button:disabled{opacity:.4;cursor:default}
button.go{border-color:#7bff59}
.row{margin:10px 0}.step{color:#cfe;font-size:13px;margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}
td,th{border:1px solid #20351f;padding:5px 8px;text-align:center}
th{color:#9dff85}.done{color:#7bff59}.todo{color:#6a6}
#log{height:120px;overflow:auto;background:#070a07;border:1px solid #20351f;border-radius:6px;
padding:8px;font-size:12px;color:#8fb;white-space:pre-wrap}
.pill{display:inline-block;padding:2px 8px;border:1px solid #2f5022;border-radius:10px;font-size:12px}
.hot{color:#ff6b6b}
</style></head><body>
<h1>● 手套校准 GLOVE CALIBRATION <span id="hand" class="pill"></span> <span id="fmt" class="pill"></span></h1>
<div class="wrap">
  <div class="card"><div style="color:#9dff85;margin-bottom:6px">实时传感器 (按手指看哪条亮)</div>
    <div class="bars" id="bars"></div>
    <div class="imu" id="imu" style="margin-top:12px">IMU —</div>
  </div>
  <div class="card">
    <div style="color:#9dff85">校准步骤</div>
    <div class="row"><div class="step">1) 手放松/张开，采静息基线</div>
      <button onclick="cap('baseline','')" class="go">采静息基线 BASELINE</button></div>
    <div class="row"><div class="step">2) 逐指：用力按住该指→点对应按钮(采集中保持按住)</div>
      <button onclick="cap('finger','thumb')">拇指</button>
      <button onclick="cap('finger','index')">食指</button>
      <button onclick="cap('finger','middle')">中指</button>
      <button onclick="cap('finger','ring')">无名指</button>
      <button onclick="cap('finger','pinky')">小指</button></div>
    <div class="row"><div class="step">3) 五指全按(握拳)</div>
      <button onclick="cap('fist','')">采握拳 FIST</button></div>
    <div class="row"><div class="step">4) 手平放静止，采 IMU 基准</div>
      <button onclick="cap('level','')">采平放 LEVEL</button></div>
    <div class="row"><button onclick="save()" class="go">★ 保存 calib (按当前手)</button>
      <button onclick="reset()">清空重来</button></div>
    <table id="tbl"></table>
    <div id="log"></div>
  </div>
</div>
<script>
let HOT=-1, hotUntil=0, maxv=[200,200,200,200,200];
function log(m){let l=document.getElementById('log');l.textContent+=m+"\n";l.scrollTop=l.scrollHeight;}
function buildBars(){let b=document.getElementById('bars');b.innerHTML='';
 for(let i=0;i<5;i++){b.innerHTML+=`<div class="bar"><div class="bfill" id="f${i}" style="height:2px"></div>
 <div class="bval" id="v${i}">-</div><div class="bch">b${i}</div><div class="blabel" id="l${i}">ch${i}</div></div>`;}}
async function poll(){try{let r=await fetch('/data');let d=await r.json();
 document.getElementById('fmt').textContent=d.fmt+(d.err?(' ERR:'+d.err):'');
 if(d.bend){for(let i=0;i<5;i++){let v=d.bend[i];if(v>maxv[i])maxv[i]=v;
  let mx=Math.max(...maxv,200);let h=Math.max(2,Math.round(v/mx*260));
  let f=document.getElementById('f'+i);f.style.height=h+'px';
  f.className='bfill'+((Date.now()<hotUntil&&HOT==i)?' hot':'');
  document.getElementById('v'+i).textContent=v;}}
 if(d.accel){document.getElementById('imu').textContent='IMU accel(mg) '+d.accel.join(', ')+'   gyro '+(d.gyro?d.gyro.join(', '):'-');}
 else{document.getElementById('imu').textContent='IMU — (此流无IMU)';}
 }catch(e){}; setTimeout(poll,60);}
async function cap(step,name){log('采集 '+step+(name?(' '+name):'')+' ... 保持姿势 4s');
 let u='/capture?step='+step+'&secs=4'+(name?('&name='+name):'');
 let r=await fetch(u);let d=await r.json();
 if(!d.ok){log('  ✗ '+(d.msg||'失败'));return;}
 if(step=='finger'){HOT=d.ch;hotUntil=Date.now()+1500;
   log('  ✓ '+name+' = 通道 b'+d.ch+'  按下值'+d.pressed+'  Δ['+d.delta.join(',')+']');
   document.getElementById('l'+d.ch).textContent=name;}
 else if(step=='baseline'){log('  ✓ 静息 ['+d.open.join(',')+']  accel '+(d.accel?d.accel.join(','):'-'));}
 else if(step=='fist'){log('  ✓ 握拳 ['+d.fist.join(',')+']');}
 else if(step=='level'){log('  ✓ IMU基准 ['+d.imu_level.join(',')+']');}
 refresh();}
async function save(){let r=await fetch('/save');let d=await r.json();
 if(d.ok){log('★ 已保存 '+d.path);}else{log('✗ '+d.msg);}refresh();}
async function reset(){await fetch('/reset');maxv=[200,200,200,200,200];log('已清空session');refresh();}
async function refresh(){let r=await fetch('/session');let s=await r.json();
 document.getElementById('hand').textContent='手='+s.hand;
 let m=s.map||{};let fp=s.finger_pressed||{};
 let rows='<tr><th>通道</th><th>静息</th><th>手指</th><th>按下</th></tr>';
 for(let i=0;i<5;i++){let fn=m[i]||'-';
  rows+=`<tr><td>b${i}</td><td>${s.open?s.open[i]:'-'}</td>
  <td class="${m[i]?'done':'todo'}">${fn}</td><td>${s.fist?s.fist[i]:'-'}</td></tr>`;}
 rows+=`<tr><td>握拳</td><td colspan=3>${s.fist?('['+s.fist.join(',')+']'):'未采'}</td></tr>`;
 rows+=`<tr><td>IMU</td><td colspan=3>${s.imu_level?('['+s.imu_level.join(',')+']'):'未采'}</td></tr>`;
 document.getElementById('tbl').innerHTML=rows;}
buildBars();poll();refresh();
</script></body></html>"""


def main():
    global READER, HAND
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM60")
    ap.add_argument("--hand", default="R", choices=["L", "R"])
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--http", type=int, default=8770)
    a = ap.parse_args()
    HAND = a.hand
    READER = Reader(a.port, a.baud)
    READER.start()
    print("serial: %s @ %d  hand=%s" % (a.port, a.baud, a.hand))
    print("open  http://localhost:%d  in Chrome/Edge" % a.http)
    srv = ThreadingHTTPServer(("127.0.0.1", a.http), H)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
