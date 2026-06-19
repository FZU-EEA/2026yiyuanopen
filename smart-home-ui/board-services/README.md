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
lidar-bev-server.py    → /opt/lidar-stream/lidar-bev-server.py
lidar-bev.service      → /etc/systemd/system/lidar-bev.service
```

Then `systemctl daemon-reload && systemctl enable --now cam-mjpeg.service perf-governor.service lidar-bev.service`.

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

## `lidar-bev-server.py` — VLP-16 LiDAR → top-down BEV MJPEG server

Decodes the Velodyne VLP-16's broadcast UDP packets and renders a
top-down bird's-eye-view (BEV) point cloud, streamed as MJPEG so the
Slint UI's 雷达 tab can display it the same way it displays the camera
(`camera::run_mjpeg_lidar` → `http://127.0.0.1:8091/stream`).

- Listens for 1206-byte VLP-16 packets on UDP `6699` (network broadcast),
  decodes the 12 blocks × 2 firings × 16 channels with numpy.
- Renders 720×720 BEV: height-coloured points (jet LUT), range rings,
  red sensor marker. JPEG via PIL.
- `GET /stream` / `/snapshot` / `/health` — same shape as `cam-mjpeg`.

**Interactive pan/zoom.** The UI sends tiny ASCII datagrams to UDP
`6690` (`p <fx> <fy>` pan, `z <factor>` zoom, `r` reset); the server
re-projects the cloud per request, so zoom adds real detail rather
than upscaling the raster. (`GET /ctl?...` is kept only for curl
testing.) Control is UDP, **not** HTTP, on purpose: a fast drag fires
~30 msgs/sec and per-request HTTP threads starve the render loop under
Python's GIL.

Design notes (all learned the hard way):

- **One worker thread, not producer+renderer.** Under the GIL a busy
  UDP-decode thread (~750 pkt/s) starves a separate render thread. A
  single thread drains both sockets via `select`, batch-decodes, and
  renders at `LIDAR_FPS` when there's something new.
- **Batch decode.** Per-packet numpy decode (750×/s) burned a whole
  core on dispatch overhead; decoding ~25 packets at once cut it ~8×.
- **Parametric range rings.** Drawing rings via `np.hypot` over every
  pixel cost ~50 ms/frame and recomputed on every pan frame (the rings
  move with the view) — the real FPS killer. Sampling points around
  each circle is O(circumference).

Result: ~10 fps idle (the sensor's 10 Hz rotation — no new data to
draw faster), 30 fps while panning/zooming.

Tunables via systemd `Environment=`:

```
LIDAR_PORT=8091     # MJPEG HTTP port
LIDAR_UDP=6699      # VLP-16 data port (broadcast)
LIDAR_CTL=6690      # UDP control port (pan/zoom/reset)
LIDAR_RANGE=25      # default half-extent in metres
LIDAR_FPS=30        # render cap during interaction
```

## `lidar-bev.service`

Starts `lidar-bev-server.py` on boot, restarts on failure, logs via
journald. Hard-coded path to `/opt/lidar-stream/lidar-bev-server.py`.
