# UniKnect 项目快照 — 2026-07-01

设备端 + 服务端 当前代码与文档的统一备份（`main.py` 为干净版，`HEART_DEBUG=False`）。

## 目录
| 子目录 | 内容 |
|---|---|
| `device-code/` | F413 设备端 MicroPython（8 个文件，板上即此版） |
| `server/` | 服务端（线上基准 `uniknect_upload`）：`upload_server.py`、入口、启动脚本、`templates/map.html`、证书、依赖清单、`API.md` |
| `docs/` | 报告/引脚/归档 + `API.md` + 最新规划 `PLAN_latest.md` |

## 此快照功能状态（相对最初下载版）
- **右转向灯条 = PF3**（A3/CN9）已启用。
- **碰撞短信**：服务端可编辑号码/内容；短信纯文本（无 GPS，避免超长）。
- **碰撞检测下沉到设备本地**（三轴）：`CRASH_WATCH_ENABLED=True`，软采 250ms；配置存 `/flash/crash_cfg.json`，网页「保存到设备」经 `CFG:CRASH` 下发；服务端已关闭自身碰撞检测。
- **心率 MAX30102 连续采样（方案②，本轮新增/已验证出数）**：
  - `sample_average=2` → 有效 **50Hz**；
  - 心率 FIFO 改由 `_wait_with_crash_watch` **每 250ms 连续抽取**、连续喂 `check_for_beat`（旧的每 2s 突发读取喂不出连续脉搏波，BPM 恒 0）；
  - `clear_fifo` + 连续空读自恢复兜底；心率单次 I2C 错 `recover=False` 不重建总线。
- **公共只读 API**：单端点 `GET /api/v1?type=telemetry|gps|status|recordings`，开放/单设备/CORS:*，实际 **HTTP :5000**（见 `server/API.md`）。

## 关键约束（务必牢记）
- `G9/PG9/G14/PG14` = EC200U USART6(AT)，**永不可作 GPIO**。
- 设备端**避免紧凑高频循环**：`_wait_with_crash_watch` 的 **250ms 步进同时驱动碰撞 + 心率**，改它会同时影响 AT 时序、碰撞灵敏度、心率检测三者。50ms/20Hz 紧凑轮询会饿死 AT → 全超时。
- 心率必须**连续抽取**（≈50Hz、250ms 抽一次）才能测出 BPM。

## 部署位置
- 设备：`deploy_f413.py` 推到 F413 `/flash`。
- 服务器：`114.66.31.212`，目录 `/root/uniknect_upload/`，systemd 服务 `uniknect-upload.service`。

## 增量备份(每轮改动前)
`_backup_20260625_sms_pf3/`、`_backup_20260626_local_crash/`、`_backup_20260626_public_api/`、`_backup_20260701_heart_fifo/`、`_backup_20260701_heart_continuous/`
