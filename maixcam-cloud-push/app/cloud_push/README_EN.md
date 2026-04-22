# Cloud Push

1080p30 H.264 RTMP push app for MaixCam Pro. The target server is pinned in `config.json`.

## Change target

Edit `config.json`:

```json
{
  "host": "121.205.88.239",
  "port": 1935,
  "app": "live",
  "stream": "maixcam",
  "width": 1920,
  "height": 1080,
  "fps": 30,
  "bitrate": 8000000
}
```

## Playback (default config)

- RTMP: `rtmp://121.205.88.239:1935/live/maixcam`
- RTSP: `rtsp://121.205.88.239:8554/live/maixcam`
- HLS:  `http://121.205.88.239:8888/live/maixcam`
- WebRTC: `http://121.205.88.239:8889/live/maixcam`

## Usage

- Tap anywhere on screen to exit
- RTMP drops trigger exponential-backoff reconnect (1→2→4→8→16 s)
