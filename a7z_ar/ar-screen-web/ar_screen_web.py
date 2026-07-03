#!/usr/bin/env python3
"""A7Z 屏幕实时网页镜像 — WiFi 局域网内浏览器打开 http://<板子IP>:8080 即可
看到眼镜/HUD 屏幕的实时内容。

实现:后台线程用 scrot 周期抓取 X 根窗口(~3fps, JPEG 落 /dev/shm 不磨闪存),
HTTP 侧 stdlib 起 ThreadingHTTPServer:
  /          全屏 HTML(内嵌 MJPEG <img>)
  /stream    multipart/x-mixed-replace MJPEG 流(多客户端共享同一抓帧线程)
  /shot.jpg  最新单帧(curl 验证/低带宽轮询用)
无第三方依赖;抓屏失败(X 未起等)时流保持打开,恢复后自动续帧。
"""
import http.server
import os
import subprocess
import threading
import time

PORT = 8080
FPS = 3.0
QUALITY = "70"
TMP = "/dev/shm/ar-screen.jpg"
ENV = dict(os.environ, DISPLAY=":0", XAUTHORITY="/var/run/lightdm/root/:0")

_latest = b""
_cond = threading.Condition()


def capture_loop():
    global _latest
    while True:
        t0 = time.time()
        try:
            subprocess.run(
                ["scrot", "-o", "-q", QUALITY, TMP],
                env=ENV, timeout=5,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with open(TMP, "rb") as f:
                buf = f.read()
            if buf:
                with _cond:
                    _latest = buf
                    _cond.notify_all()
        except Exception:
            pass  # X down / scrot missing — keep trying, clients just stall
        time.sleep(max(0.0, 1.0 / FPS - (time.time() - t0)))


PAGE = """<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A7Z 屏幕镜像</title>
<style>
  html, body { margin: 0; height: 100%; background: #000; }
  img { width: 100%; height: 100%; object-fit: contain; display: block; }
</style>
</head>
<body>
<img src="/stream" alt="A7Z live screen"
     onerror="setTimeout(() => { this.src = '/stream?' + Date.now(); }, 1000)">
</body>
</html>
""".encode()

BOUNDARY = b"arscreenframe"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif path == "/shot.jpg":
            with _cond:
                frame = _latest
            if not frame:
                self.send_error(503, "no frame yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(frame)
        elif path == "/stream":
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "multipart/x-mixed-replace; boundary=" + BOUNDARY.decode(),
            )
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    with _cond:
                        _cond.wait(timeout=5)
                        frame = _latest
                    if not frame:
                        continue
                    self.wfile.write(b"--" + BOUNDARY + b"\r\n")
                    self.wfile.write(b"Content-Type: image/jpeg\r\n")
                    self.wfile.write(
                        f"Content-Length: {len(frame)}\r\n\r\n".encode()
                    )
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # viewer closed the tab
        else:
            self.send_error(404)

    def log_message(self, *_):
        pass  # journald 不需要每帧一行访问日志


def main():
    threading.Thread(target=capture_loop, daemon=True).start()
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"ar-screen-web: serving on :{PORT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
