# Cloud Push

MaixCam Pro 上的 1080p30 H.264 RTMP 推流应用，目标服务器在 `config.json` 中固定。

## 修改目标地址

编辑 `config.json`：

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

## 观看地址（默认配置）

- RTMP: `rtmp://121.205.88.239:1935/live/maixcam`
- RTSP: `rtsp://121.205.88.239:8554/live/maixcam`
- HLS:  `http://121.205.88.239:8888/live/maixcam`
- WebRTC: `http://121.205.88.239:8889/live/maixcam`

## 操作

- 点屏幕任意位置退出
- RTMP 断线会指数退避自动重连（1→2→4→8→16 秒）
