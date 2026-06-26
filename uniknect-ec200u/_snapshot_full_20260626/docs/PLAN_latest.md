# 计划：服务器对外开放只读 API（第三方设备读取 EC200U 上传的信息）

## Context（为什么做）

需求：让**其他设备**通过服务器读取 EC200U（头盔）上传的信息。

现状（已核查 `uniknect_upload/upload_server.py`）：数据其实**已经在内部端点暴露**——
- `GET /data/latest` → `_latest_sensor`（ax/ay/az、lat/lon、alt、spd、hdop、sats、fix、utc、temp、humi、heart_bpm、a_ms2、ts）
- `GET /gps/history` → 轨迹点（带降采样）
- `GET /recordings` + `/recordings/<file>` → 录音列表/下载
- `GET /`、`/alert/status`、`/call/status`、`/device/ack` → 各种状态

但这些是给自家网页用的：**无版本化、无 CORS、无在线状态、字段零散、未文档化**，不适合第三方当稳定接口。

目标：在不破坏现有端点的前提下，**新增一套版本化、自描述、CORS 友好的只读公共 API** 给第三方设备。

已确认决策：
1. **完全开放**（无鉴权）——但鉴权点留单一入口便于以后加。
2. **先单设备**（上行帧无 device_id，API 返回"当前设备"最新数据）。
3. 暴露 **4 类数据**：最新传感器快照、GPS 历史轨迹、设备在线/状态、录音文件列表。
4. **只读**（仅 GET，不开放任何控制）。

唯一改动文件：`uniknect_upload/upload_server.py`（纯新增）。编辑在 `D:\code\quactel\UniKnect\new firmware` 内；它是线上基准 `uniknect_upload`，部署即 scp 回服务器同目录 + 重启 `uniknect-upload.service`。

---

## API 设计（**单端点** `GET /api/v1`，按查询参数 `type` 返回不同数据；只读，开放，JSON，CORS:*）

唯一数据端点：**`GET /api/v1?type=<kind>`**（同时接受 `OPTIONS` 预检）。在一个路由函数里按 `type` 分派：

| `type` 取值 | 返回 | 复用 |
|---|---|---|
| 缺省/空 | 自描述索引：name/version/device/auth + 可用 `type` 列表 + 示例 | — |
| `telemetry` | 最新快照(结构化)：`online`,`ts`,`age_sec`,`location{lat,lon,alt,speed_kmh,hdop,satellites,fix,utc}`,`motion{ax,ay,az,g}`,`environment{temp_c,humidity}`,`health{heart_bpm}`,`light{ldr}` | `_latest_sensor` |
| `gps`（可带 `&limit=N`） | `{total,count,points:[{lat,lon,alt,spd,ts}]}`（沿用 ≤500 降采样） | `_gps_history` + 现 `/gps/history` 逻辑 |
| `status` | `{online,last_seen_sec,listeners,telemetry_ts,alert{enabled,triggered,last_g,reason},call{active,status},sms{status},gps_points,recordings}` | `_alert_cfg/_alert_state`,`_call_state`,`_sms_state`,`_listener_count` |
| `recordings`（可带 `&limit=N`） | `{count,files:[{name,size,mtime,url}]}`，`url` 指向现有 `/recordings/<name>` | `_list_recordings()` |
| 非法值 | `400` + 可用 `type` 列表 | — |

> 设计成单端点 + `type` 选择子；公共参数 `limit` 供 `gps`/`recordings` 用。
> 录音文件**本体下载**（二进制 wav）不走 JSON 单端点，继续用现有 `GET /recordings/<filename>`；`type=recordings` 的 `url` 字段即指向它。

### 关键新增件
- **单路由 `/api/v1`**：读 `request.args.get("type")` 分派；缺省回索引、非法回 400。
- **`_device_online()` / 在线判定**：`online = (now - last_seen) < ONLINE_TIMEOUT_SEC`（默认 15s）；`last_seen = max(_latest_sensor["ts"], 最近 listener 活跃时间)`。`age_sec/last_seen_sec` 一并给出。
- **`_telemetry_view()`**：把扁平 `_latest_sensor` 映射成结构化快照（含 `motion.g = _latest_sensor.get("a_ms2")`）。
- **CORS**：`@app.after_request`，当 `request.path.startswith("/api/")` 时加 `Access-Control-Allow-Origin: *`、`Allow-Methods: GET, OPTIONS`、`Allow-Headers: *`；对 `/api/` 的 `OPTIONS` 预检直接返回 204。
- **鉴权单点（占位）**：`/api/v1` 函数开头一个 `_api_guard()`，当前直接放行（开放）；以后要加 key 只改这一处（检查 `X-API-Key`/`?key=`）。代码注释标明。

### 不动的部分
- 现有所有端点（`/data/latest`、`/gps/history`、`/recordings`、网页 `/map`、控制类 POST 等）保持原样，向后兼容。
- 不加 device_id、不加控制类 API。

---

## 协议示例
```
GET /api/v1?type=telemetry
{ "online": true, "ts": 1750000000.0, "age_sec": 1.1,
  "location": {"lat":24.56,"lon":118.58,"alt":12.0,"speed_kmh":0.0,"hdop":1.2,"satellites":12,"fix":"3D","utc":"071530"},
  "motion": {"ax":0.1,"ay":-0.0,"az":9.8,"g":9.81},
  "environment": {"temp_c":24.9,"humidity":55.6},
  "health": {"heart_bpm":78}, "light": {"ldr":2300} }

GET /api/v1                 → 索引(可用 type 列表 + 示例)
GET /api/v1?type=gps&limit=100
GET /api/v1?type=status
GET /api/v1?type=recordings
```

## 文件影响
- 改：`uniknect_upload/upload_server.py`（新增 `/api/v1*` 路由 + `after_request` CORS + `before_request` 放行占位 + `_device_online`/`_telemetry_view` 两个 helper）
- 可选：新增 `uniknect_upload/API.md`（给第三方的端点文档，附 curl 示例）
- 不改：`map.html`、设备端代码

## 注意
- **完全开放**：公网上任何人都能读到该头盔的 GPS/传感器数据——这是按你的选择。以后加鉴权只需在 `_api_guard()` 单点加 key 校验。
- **单设备**：`/api/v1/telemetry` 始终返回"最近上报的那台"。将来要多设备得在上行帧加 device_id + 服务器按 ID 分存（届时升 `/api/v2` 或加 `?device_id=`）。
- 在线判定依赖 `_latest_sensor["ts"]`/listener 活跃时间；设备断网超过 `ONLINE_TIMEOUT_SEC` 即 `online=false`。

## 验证（端到端）
1. 本地起服务后 `curl`（同一端点、不同 `type`）：
   - `curl -k https://<host>:5000/api/v1` → 索引(可用 type 列表)
   - `curl -k "https://<host>:5000/api/v1?type=telemetry"` → 结构化快照，含 `online/age_sec`
   - `curl -k "https://<host>:5000/api/v1?type=gps&limit=100"` → 轨迹点
   - `curl -k "https://<host>:5000/api/v1?type=status"` → 在线+告警/通话/短信状态
   - `curl -k "https://<host>:5000/api/v1?type=recordings"` → 录音列表(带 url)
   - `curl -k "https://<host>:5000/api/v1?type=foo"` → 400 + 可用 type 列表
2. **CORS**：`curl -k -i ".../api/v1?type=telemetry"` 响应头含 `Access-Control-Allow-Origin: *`；`curl -X OPTIONS .../api/v1` 返回 204。
3. **在线翻转**：设备在线时 `online=true`；停止上报 >15s 后再请求 `online=false`、`age_sec` 增大。
4. **不破坏现网**：`/data/latest`、`/map`、控制类端点照常工作。
