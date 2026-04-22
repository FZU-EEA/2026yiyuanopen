# Video Stream Integration Context (for AI agents)

> Copy-paste this whole file into another AI chat. It has everything needed to integrate
> the MaixCam Pro live video stream into any other project with zero additional lookup.

---

## Stream identity

- **Source**: Sipeed MaixCam Pro (SG2002, RISC-V) publishing over WiFi 6
- **Media server**: [`mediamtx` v1.9.3](https://github.com/bluenviron/mediamtx) on `121.205.88.239` (Ubuntu 22.04 x86_64)
- **Stream path**: `live/maixcam`
- **Availability**: 24/7 while MaixCam app is running; no authentication (public)

## Endpoints (pick based on your constraints)

| Protocol | URL | Latency | Notes |
|---|---|---|---|
| **WebRTC** | `http://121.205.88.239:8889/live/maixcam` | **<1 s** | Browser-native, pure JS, no plugins. Chromium/Firefox/Safari. UDP (ICE). |
| **RTSP (TCP)** | `rtsp://121.205.88.239:8554/live/maixcam` | ~0.3 s | Standard for server-side consumers (OpenCV, GStreamer, ffmpeg). |
| **RTSP (UDP)** | same URL, negotiated | ~0.2 s | Slightly lower latency, packet loss possible. |
| **HLS** | `http://121.205.88.239:8888/live/maixcam/index.m3u8` | 2–4 s | Works everywhere (iOS Safari, Android, `<video>`). |
| **RTMP** | `rtmp://121.205.88.239:1935/live/maixcam` | ~1 s | OBS, Nginx-RTMP, legacy flash-style. |
| **SRT** | `srt://121.205.88.239:8890?streamid=read:live/maixcam` | ~0.5 s | Error-recovery over bad networks. |

`mediamtx` will auto-transcode across protocols where needed (source is H.264, no re-encoding happens).

## Stream format (fixed, no variants)

```
codec       : H.264 (AVC)
profile     : Main
level       : 4.0
pix_fmt     : yuv420p (planar YUV, 8-bit, 4:2:0 chroma subsampling)
resolution  : 1920 x 1080
framerate   : 30 fps (container-declared 30000/1001, real ~27–30 fps)
bitrate     : ~8 Mbps (CBR target, real 7.5–8.5 Mbps)
keyframe    : every ~60 frames (2 s, configurable on device)
audio       : NONE — video track only
orientation : landscape, sensor-natural (may be mirrored; verify on first frame)
```

**Implication**: you NEVER need to handle audio. You can assume 1080p30 YUV420P H.264 Main@L4.0 indefinitely. No adaptive bitrate, no resolution ladders.

## Recommended consumer by use case

| If you need… | Use | Why |
|---|---|---|
| Browser viewer, low latency | **WebRTC** | Zero-install, <1s. Just embed `<iframe>` or use WHEP. |
| Server-side ML / CV / recording | **RTSP TCP** | Battle-tested in OpenCV, GStreamer, ffmpeg. TCP avoids packet loss. |
| Mobile app / `<video>` tag | **HLS** | Universal. iOS Safari native, Android via hls.js. |
| Cloud ingest / live-streaming service | **RTMP** | Most ingest endpoints accept RTMP push; `mediamtx` can republish it. |
| High-loss links (4G, satellite) | **SRT** | Built-in ARQ / FEC. |

---

## Ready-to-run snippets

### Python + OpenCV (object detection, pose, whatever)

```python
import cv2
cap = cv2.VideoCapture(
    "rtsp://121.205.88.239:8554/live/maixcam",
    cv2.CAP_FFMPEG,
)
# force TCP (avoids packet loss when going over Internet)
cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000)
import os; os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

while True:
    ok, frame = cap.read()          # BGR, 1920x1080
    if not ok:
        break
    # ... your inference / processing here ...
    cv2.imshow("maixcam", frame)
    if cv2.waitKey(1) == 27:
        break
cap.release()
```

### Python + PyAV (lower-level, avoids OpenCV FFmpeg build)

```python
import av
container = av.open("rtsp://121.205.88.239:8554/live/maixcam",
                    options={"rtsp_transport": "tcp", "stimeout": "5000000"})
stream = container.streams.video[0]
for frame in container.decode(stream):
    img = frame.to_ndarray(format="bgr24")   # 1920x1080x3 uint8
    # ... do stuff ...
```

### FFmpeg CLI (record / transcode / forward)

```bash
# record 60 seconds to MP4
ffmpeg -rtsp_transport tcp -i rtsp://121.205.88.239:8554/live/maixcam \
  -t 60 -c copy out.mp4

# re-encode to 720p H.265 for archival
ffmpeg -rtsp_transport tcp -i rtsp://121.205.88.239:8554/live/maixcam \
  -vf scale=1280:720 -c:v libx265 -crf 28 -preset fast archive.mp4

# pipe raw frames to stdout for processing (yuv420p, 1920x1080)
ffmpeg -rtsp_transport tcp -i rtsp://121.205.88.239:8554/live/maixcam \
  -f rawvideo -pix_fmt yuv420p -
```

### GStreamer (Linux / NVIDIA Jetson / embedded)

```bash
# display
gst-launch-1.0 rtspsrc location=rtsp://121.205.88.239:8554/live/maixcam \
  protocols=tcp latency=100 ! rtph264depay ! h264parse ! avdec_h264 ! \
  videoconvert ! autovideosink

# hardware decode on Jetson
gst-launch-1.0 rtspsrc location=rtsp://121.205.88.239:8554/live/maixcam \
  protocols=tcp ! rtph264depay ! h264parse ! nvv4l2decoder ! \
  nvvidconv ! nveglglessink
```

### Node.js (WebRTC → server consumer, requires `wrtc`)

```javascript
const wrtc = require('@roamhq/wrtc');
// mediamtx exposes WHEP at /live/maixcam/whep
const pc = new wrtc.RTCPeerConnection();
pc.addTransceiver('video', { direction: 'recvonly' });
const offer = await pc.createOffer();
await pc.setLocalDescription(offer);
const answer = await fetch('http://121.205.88.239:8889/live/maixcam/whep', {
  method: 'POST', headers: { 'Content-Type': 'application/sdp' },
  body: offer.sdp,
}).then(r => r.text());
await pc.setRemoteDescription({ type: 'answer', sdp: answer });
pc.ontrack = e => { /* e.streams[0] is a MediaStream */ };
```

### Browser `<video>` via HLS (hls.js)

```html
<video id="v" controls autoplay muted></video>
<script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
<script>
const hls = new Hls({ lowLatencyMode: true, liveSyncDurationCount: 1 });
hls.loadSource('http://121.205.88.239:8888/live/maixcam/index.m3u8');
hls.attachMedia(document.getElementById('v'));
</script>
```

### Browser WebRTC (simplest, native `<iframe>`)

```html
<iframe src="http://121.205.88.239:8889/live/maixcam"
        width="960" height="540" allow="autoplay"></iframe>
```

### Go (pion/webrtc, for custom servers)

```go
import "github.com/pion/webrtc/v4"
// WHEP: POST SDP offer → http://121.205.88.239:8889/live/maixcam/whep
// mediamtx returns SDP answer in body. Implementation is ~40 lines; see
// pion/example-webrtc-applications/tree/master/whip-whep
```

### OBS Studio (virtual scene source)

1. Add Source → **Media Source**
2. URL: `rtsp://121.205.88.239:8554/live/maixcam`
3. Network Buffering: 1000 ms (or lower)
4. Uncheck "Local File"

### Home Assistant / go2rtc

```yaml
# configuration.yaml
camera:
  - platform: generic
    name: MaixCam
    stream_source: rtsp://121.205.88.239:8554/live/maixcam
    still_image_url: >
      http://121.205.88.239:8888/live/maixcam/index.m3u8
```

---

## Constraints & failure modes the consumer must handle

1. **No audio track**. Don't `-map 0:a` or expect audio frames — you'll get EOF.
2. **Publisher may drop**. If MaixCam WiFi hiccups, mediamtx returns 404 on playback until publisher reconnects (auto-retries with exponential backoff on the source side). Your consumer should reconnect with backoff.
3. **HLS needs 2–4 playlist refreshes before first frame**. Budget ~3 s on cold start.
4. **WebRTC UDP port 8189**. If viewer's firewall blocks UDP, WebRTC fails; fall back to HLS.
5. **Clock is not wall-clock accurate**. Timestamps are relative. Don't use for forensic timing; add your own receive timestamp.
6. **Real fps ≈ 27–30, not exactly 30**. SG2002's VPU sometimes drops frames under memory pressure. If you need deterministic timing, re-time on the consumer with `ffmpeg -vsync cfr -r 30`.
7. **No hardware keyframe on demand**. Only I-frames every ~2 s. If you connect mid-GOP, expect up to 2 s of no video.
8. **Single publisher, multiple viewers**. mediamtx fans out; don't worry about "only one RTMP consumer at a time."
9. **Public stream, no auth**. If you add to a UI, consider whether you want to expose the URL.

## Re-publishing / transcoding on the fly

`mediamtx` can push its own stream out to a downstream RTMP endpoint. If you want to chain into YouTube / Twitch / a ML pipeline:

```yaml
# /etc/mediamtx.yml on 121.205.88.239
paths:
  live/maixcam:
    source: publisher
    runOnReady: >
      ffmpeg -i rtsp://localhost:8554/live/maixcam
      -c:v copy -f flv rtmp://a.rtmp.youtube.com/live2/YOUR_KEY
```

Save and restart mediamtx (`systemctl restart mediamtx`). The MaixCam source stays 8 Mbps while YouTube gets an exact copy.

## Test one-liner (smoke test from any machine with ffmpeg)

```bash
ffprobe -v error -rtsp_transport tcp -show_streams \
  -select_streams v:0 rtsp://121.205.88.239:8554/live/maixcam \
  | grep -E 'codec_name|width|height|r_frame_rate'
```

Expected output:
```
codec_name=h264
width=1920
height=1080
r_frame_rate=30000/1001
```

If that prints, the stream is up. If it hangs or says `404 Not Found`, the MaixCam publisher is disconnected — kick it via SSH (`ssh root@192.168.6.196 'python /maixapp/apps/rtmp_live/main.py &'`) or tap the app icon on the device.

---

## TL;DR for the AI you're pasting this to

> There is a public 1080p30 H.264 RTSP stream at `rtsp://121.205.88.239:8554/live/maixcam`
> (and WebRTC/HLS/RTMP equivalents). Video-only, no audio. Consume it with standard
> tooling — `cv2.VideoCapture`, `av.open`, `ffmpeg -i`, `<video>` + hls.js, or mediamtx
> `runOnReady`. No authentication. Reconnect with backoff on failure.
