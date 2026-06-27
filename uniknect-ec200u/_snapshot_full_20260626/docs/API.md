# UniKnect 头盔 公共只读 API (v1)

第三方设备通过服务器读取 EC200U 头盔上传的信息。

- **基址**：`https://<host>:5000`（自签名证书，curl 用 `-k`；服务仅监听 HTTPS，纯 HTTP 不可用）
- **单端点**：`GET /api/v1`，用查询参数 `type` 选数据
- **只读**、**完全开放（无鉴权）**、**单设备**（返回最近上报的那台）
- **CORS**：`Access-Control-Allow-Origin: *`（浏览器/App 可直接跨域调）
- 响应均为 JSON

## 用法

| 请求 | 说明 |
|---|---|
| `GET /api/v1` | 索引：可用 `type` 列表 + 示例 |
| `GET /api/v1?type=telemetry` | 最新传感器快照 |
| `GET /api/v1?type=gps&limit=100` | GPS 历史轨迹（`limit` 可选，最多降采样到 500 点）|
| `GET /api/v1?type=status` | 设备在线 + 告警/通话/短信状态 |
| `GET /api/v1?type=recordings&limit=50` | 录音文件列表（含下载 url）|
| `GET /api/v1?type=<非法>` | `400` + `valid_types` |

> 录音 wav 本体下载：用列表里返回的 `url`（即 `GET /recordings/<name>`，二进制）。

## 响应示例

### `type=telemetry`
```json
{
  "online": true,
  "ts": 1750000000.0,
  "age_sec": 1.1,
  "location": {"lat":24.56,"lon":118.58,"alt":12.0,"speed_kmh":0.0,"hdop":1.2,"satellites":12,"fix":"3D","utc":"071530"},
  "motion": {"ax":0.1,"ay":-0.0,"az":9.8,"g":9.81},
  "environment": {"temp_c":24.9,"humidity":55.6},
  "health": {"heart_bpm":78},
  "light": {"ldr":2300}
}
```
- `online`：最近 15s 内有上报/连接则为 true；`age_sec` = 距最近一帧的秒数。
- `motion.g` = 合加速度 √(ax²+ay²+az²)。
- 未定位时 `location` 的字段可能为 `null`。

### `type=gps`
```json
{"total": 1200, "count": 100, "points": [{"lat":24.56,"lon":118.58,"alt":12,"spd":0,"ts":1750000000.0}, ...]}
```

### `type=status`
```json
{
  "online": true, "last_seen_sec": 1.1, "listeners": 1, "telemetry_ts": 1750000000.0,
  "alert": {"enabled": true, "triggered": false, "last_g": 3.2, "reason": "disabled"},
  "call": {"active": false, "status": "idle"},
  "sms": {"status": "idle"},
  "gps_points": 1200, "recordings": 7
}
```

### `type=recordings`
```json
{"count": 7, "files": [{"name":"rec_00.wav","size":12345,"mtime":1750000000.0,"url":"/recordings/rec_00.wav"}, ...]}
```

## curl 速测
```bash
curl -k "https://<host>:5000/api/v1"
curl -k "https://<host>:5000/api/v1?type=telemetry"
curl -k "https://<host>:5000/api/v1?type=gps&limit=100"
curl -k "https://<host>:5000/api/v1?type=status"
curl -k "https://<host>:5000/api/v1?type=recordings"
```

## 备注
- 当前**无鉴权**，公网任何人可读。若要加密钥：服务器 `upload_server.py` 的 `_api_guard()` 单点加 `X-API-Key`/`?key=` 校验即可。
- **单设备**：将来多头盔需上行帧加 `device_id`，再扩展为 `?device_id=` 或升 `/api/v2`。
- **HTTPS**：自签名证书与私钥位于服务器 `uniknect_upload/certs/`（`upload_server.crt` + `upload_server.key`）；缺任一文件时 `start_upload_server_prod.sh` 会回退到纯 HTTP。证书为 IP 自签，浏览器/客户端需忽略证书校验或导入信任。
