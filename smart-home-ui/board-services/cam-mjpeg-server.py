#!/usr/bin/env python3
"""MJPEG-over-HTTP server for RK3568 CSI camera — HARDWARE DEBAYER path.

GStreamer pipeline:
  v4l2src /dev/video0   (RKCIF with hardware debayer, outputs NV12 directly)
  -> capsfilter NV12 WxH
  -> videorate (throttle)
  -> jpegenc   (software JPEG)
  -> multipartmux
  -> fdsink fd=1

Key improvement vs the old pipeline: there's no `bayer2rgb`,
`videoconvert` or `videoscale` in the chain. The RKCIF driver
exposes the Rockchip CIF hardware's built-in Bayer-to-YUV path as
a regular V4L2 format (NV12/NV16/YUYV/etc), so we ask it for NV12
at our target resolution and receive pre-debayered frames straight
from DMA. bayer2rgb on 3264x2448 used to burn ~100% of a CPU core;
this path uses <15%.

Serves:
  GET /stream    -> multipart/x-mixed-replace, frames forever
  GET /snapshot  -> single image/jpeg, latest frame
  GET /health    -> plain text 'ok' or '503 no frame'
"""
import http.server
import os
import socketserver
import subprocess
import sys
import threading
import time

WIDTH  = int(os.environ.get('CAM_WIDTH',  '640'))
HEIGHT = int(os.environ.get('CAM_HEIGHT', '480'))
FPS    = int(os.environ.get('CAM_FPS',    '15'))
PORT   = int(os.environ.get('CAM_PORT',   '8090'))
DEVICE = os.environ.get('CAM_DEVICE', '/dev/video0')
FORMAT = os.environ.get('CAM_FORMAT', 'NV12')
JPEG_Q = int(os.environ.get('CAM_JPEG_Q', '70'))


class FrameBuffer:
    def __init__(self):
        self._cond = threading.Condition()
        self.frame = b''
        self.seq = 0

    def publish(self, jpg: bytes) -> None:
        with self._cond:
            self.frame = jpg
            self.seq += 1
            self._cond.notify_all()

    def wait_next(self, last_seq: int, timeout: float = 5.0):
        with self._cond:
            self._cond.wait_for(lambda: self.seq != last_seq, timeout=timeout)
            return self.frame, self.seq

buf = FrameBuffer()


def gstreamer_producer():
    """Spawn GStreamer on the RKCIF hardware debayer path.

    NV12 is requested at {WIDTH}x{HEIGHT}. No bayer2rgb, no
    videoconvert, no videoscale — the CIF driver handles all
    format/size conversion in hardware.
    """
    pipeline = [
        'gst-launch-1.0', '-q',
        'v4l2src', f'device={DEVICE}', 'io-mode=4', '!',
        f'video/x-raw,format={FORMAT},width={WIDTH},height={HEIGHT}', '!',
        'videorate', 'drop-only=true', '!',
        f'video/x-raw,format={FORMAT},framerate={FPS}/1', '!',
        'jpegenc', f'quality={JPEG_Q}', '!',
        'multipartmux', 'boundary=spionkop', '!',
        'fdsink', 'fd=1',
    ]
    while True:
        print(f'[cam] launching: {" ".join(pipeline)}', file=sys.stderr, flush=True)
        proc = subprocess.Popen(pipeline, stdout=subprocess.PIPE, stderr=sys.stderr)
        raw = b''
        try:
            while True:
                chunk = proc.stdout.read(8192)
                if not chunk:
                    break
                raw += chunk
                while True:
                    soi = raw.find(b'\xff\xd8')
                    if soi < 0:
                        raw = raw[-2:]
                        break
                    eoi = raw.find(b'\xff\xd9', soi + 2)
                    if eoi < 0:
                        raw = raw[soi:]
                        break
                    jpg = raw[soi:eoi + 2]
                    raw = raw[eoi + 2:]
                    buf.publish(jpg)
        except Exception as e:
            print(f'[cam] producer error: {e}', file=sys.stderr, flush=True)
        finally:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
        print('[cam] pipeline exited, restarting in 3s', file=sys.stderr, flush=True)
        time.sleep(3)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == '/health':
            if buf.frame:
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(b'ok')
            else:
                self.send_error(503, 'no frame yet')
            return
        if self.path == '/snapshot':
            if not buf.frame:
                self.send_error(503, 'no frame yet')
                return
            frame = buf.frame
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(frame)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(frame)
            return
        if self.path == '/stream':
            boundary = 'frame'
            self.send_response(200)
            self.send_header('Age', '0')
            self.send_header('Cache-Control', 'no-cache, private')
            self.send_header('Pragma', 'no-cache')
            self.send_header(
                'Content-Type',
                f'multipart/x-mixed-replace; boundary={boundary}',
            )
            self.end_headers()
            last_seq = -1
            try:
                while True:
                    frame, last_seq = buf.wait_next(last_seq, timeout=5.0)
                    if not frame:
                        continue
                    self.wfile.write(
                        f'--{boundary}\r\n'
                        f'Content-Type: image/jpeg\r\n'
                        f'Content-Length: {len(frame)}\r\n\r\n'
                        .encode('ascii')
                    )
                    self.wfile.write(frame)
                    self.wfile.write(b'\r\n')
            except (BrokenPipeError, ConnectionResetError):
                return
            return
        self.send_error(404)


class ThreadedServer(
    socketserver.ThreadingMixIn, http.server.HTTPServer,
):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == '__main__':
    t = threading.Thread(target=gstreamer_producer, daemon=True)
    t.start()
    srv = ThreadedServer(('0.0.0.0', PORT), Handler)
    print(
        f'[cam] listening http://0.0.0.0:{PORT}/stream | /snapshot | /health',
        file=sys.stderr,
        flush=True,
    )
    srv.serve_forever()
