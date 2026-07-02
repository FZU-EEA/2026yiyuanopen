# UniKnect 项目快照 — 2026-07-02

设备端 + 服务端 当前代码与文档的统一备份（全部为最新工作版）。

## 目录
| 子目录 | 内容 |
|---|---|
| `device-code/` | F413 设备端 MicroPython（8 个文件，板上即此版） |
| `server/` | 服务端（线上基准 `uniknect_upload`）：`upload_server.py`、入口、启动脚本、`templates/map.html`、证书、依赖清单、`API.md` |
| `docs/` | 报告/引脚/归档 + `API.md` + 最新规划 `PLAN_latest.md` |

## 本快照功能状态（相对最初下载版）

### 设备端
- **右转向灯条 = PF3**（A3/CN9）。
- **本地碰撞检测**（三轴，`CRASH_WATCH_ENABLED=True`）：配置存 `/flash/crash_cfg.json`，网页「保存到设备」经 `CFG:CRASH` 下发；服务端已关自身碰撞检测。
- **心率 MAX30102 连续采样**：`sample_average=2`→50Hz；由 `_wait_with_crash_watch` 连续抽取喂 `check_for_beat`；FIFO 溢出自恢复。
- **采样/上行速率（本轮调优）**：
  - 遥测上行 **~2Hz**（`REPORT_HZ=2` + 自适应等待 + 方式B：GNSS 轮也发遥测）；
  - **GNSS 1Hz**（`GPS_QUERY_INTERVAL_MS=1000`）；
  - **IMU 加速度 4Hz**（`_crash_check_once` 每 250ms 读并写 `sensor_data`，复用碰撞读值）；
  - AT 冷却激进：`AT_COOLDOWN_MS=50`、`AT_GNSS_COOLDOWN_MS=0`（弱信号下需盯 AT 是否超时）。

### 服务端
- **心率展示规则 `_heart_display`**（仅网页/API 暴露处）：<70 取个位+70、收 0 保持上次、EC200U 断线清零；设备上报原始值不变。
- **公共只读 API**：单端点 `GET /api/v1?type=telemetry|gps|status|recordings`，开放/单设备/CORS:*，HTTP :5000（见 `server/API.md`）。
- **地图国内化**：`map.html` 瓦片换**高德**（OpenStreetMap 被墙）+ 前端 **WGS84→GCJ02** 转换，实时点/历史轨迹已对齐。

## 关键约束（务必牢记）
- `G9/PG9/G14/PG14` = EC200U USART6(AT)，**永不可作 GPIO**。
- **避免紧凑高频循环**：`_wait_with_crash_watch` 的 250ms 步进同时驱动碰撞 + 心率；改它同时影响 AT 时序、碰撞、心率三者。
- 提速受**弱信号(-112dBm) + 单条 AT 通道**限制；当前 `AT_COOLDOWN_MS=50` 已很激进，若 AT 超时优先回调冷却（50→120）。

## 部署位置
- 设备：`deploy_f413.py` 推到 F413 `/flash`。
- 服务器：`114.66.31.212`，目录 `/root/uniknect_upload/`，systemd 服务 `uniknect-upload.service`。

## 增量备份（每轮改动前）
sms_pf3 / local_crash / public_api / heart_fifo / heart_display / heart_continuous / map_amap / rate_A / rate2hz / preB（见 `_backup_*` 目录）。
