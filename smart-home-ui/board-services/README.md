# Board-side services (qsm368 / RK3568)

This directory version-controls the runtime services that live on the
display board itself (NOT on the Pi 5 backend). They're responsible
for exposing the board's on-chip hardware to the Flutter UI and for
locking the hardware into a sustained high-performance state.

Files here are meant to be copied to the board's filesystem:

```
cam-mjpeg-server.py    → /opt/cam-stream/cam-mjpeg-server.py
cam-mjpeg.service      → /etc/systemd/system/cam-mjpeg.service
perf-governor.service  → /etc/systemd/system/perf-governor.service
```

Then `systemctl daemon-reload && systemctl enable --now cam-mjpeg.service perf-governor.service`.

## `cam-mjpeg-server.py` — RK3568 CSI camera → MJPEG HTTP server

Thin Python HTTP wrapper around a GStreamer pipeline that reads the
on-board CSI camera and streams MJPEG to anyone who opens
`http://board:8090/stream`.

Key design choice: the pipeline asks the **RKCIF** V4L2 driver for
`video/x-raw,format=NV12` directly, which makes the **Rockchip CIF
hardware** do the Bayer→YUV conversion in-chip. Earlier versions
of the script used `bayer2rgb` (software debayer) and cost ~100 %
of a CPU core on 3264×2448 GRBG raw; the hardware path costs ~5 %.

Pipeline:

```
v4l2src /dev/video0 io-mode=4        # multiplanar CIF
  ! video/x-raw,format=NV12,WxH      # hw debayer + scale
  ! videorate drop-only=true
  ! framerate=N/1
  ! jpegenc quality=65                # SW jpegenc (small res)
  ! multipartmux boundary=spionkop
  ! fdsink fd=1
```

The Python layer reads the stdout pipe, scans for JPEG SOI/EOI
markers (`0xFFD8 .. 0xFFD9`), shares each frame via a
`FrameBuffer` cond-var, and fans out to HTTP clients:

- `GET /stream`    — `multipart/x-mixed-replace; boundary=frame`
- `GET /snapshot`  — single `image/jpeg` of the latest frame
- `GET /health`    — `ok` / 503

Tunables via systemd `Environment=`:

```
CAM_DEVICE=/dev/video0
CAM_WIDTH=320          # render target width
CAM_HEIGHT=240
CAM_FPS=5              # throttled via videorate
CAM_JPEG_Q=65
CAM_FORMAT=NV12        # RKCIF hw output
CAM_PORT=8090
```

Default 320×240 @ 5 fps keeps total CPU for the whole capture+encode
path under 10 % on the RK3568.

## `cam-mjpeg.service`

Starts `cam-mjpeg-server.py` on boot, restarts on failure, logs via
journald. Has hard-coded paths to `/opt/cam-stream/cam-mjpeg-server.py`.

## `perf-governor.service`

One-shot unit that pins CPU + GPU frequency governors to
`performance` on boot:

- Every `/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor` → `performance`
- `/sys/class/devfreq/fde60000.gpu/governor` → `performance`
- `/sys/class/devfreq/fde40000.npu/governor` → `performance`

Why: Rockchip's default `simple_ondemand` devfreq governor is too
slow to ramp the GPU up under bursty UI workloads. With it, the
Mali G52 stays at 200 MHz when the Flutter raster thread needs
800 MHz, causing frame drops. Pinning `performance` fixes it at
the cost of some idle power. The board is mains-powered, so this
is fine.
