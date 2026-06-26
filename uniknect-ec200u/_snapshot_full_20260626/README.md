# UniKnect 项目快照 — 2026-06-26

设备端 + 服务端 当前代码与文档的统一备份。

## 目录
| 子目录 | 内容 |
|---|---|
| `device-code/` | F413 设备端 MicroPython（8 个文件，板上即此版） |
| `server/` | 服务端（线上基准 `uniknect_upload`）：`upload_server.py`、入口、启动脚本、`templates/map.html`、证书、依赖清单、`API.md` |
| `docs/` | 报告/引脚/归档说明 + `API.md` + 最新规划 `PLAN_latest.md` |

## 此快照包含的功能状态（相对最初下载版）
- **右转向灯条 = PF3**（A3/CN9）已启用（`ws2812_light.py`）。
- **碰撞短信**：服务端可编辑号码/内容；短信纯文本（不含 GPS，避免超长）。
- **碰撞检测下沉到设备本地**（三轴加速度计）：
  - 软件快采 **4Hz / `CRASH_SAMPLE_MS=250`**（`CRASH_WATCH_ENABLED=True`）；
  - 注意：50ms/20Hz 紧凑轮询会饿死 EC200U USART6 → AT 全超时，故用 4Hz 温和速率；
  - 配置存设备 `/flash/crash_cfg.json`，网页点「保存到设备」经 `CFG:CRASH` 下发，断网也能本地拨号/发短信。
- **服务端关闭了自身碰撞检测**（设备唯一判定）；网页配置仅在点「保存」时下发。
- **公共只读 API**：单端点 `GET /api/v1?type=telemetry|gps|status|recordings`，开放/单设备/CORS:\*（详见 `server/API.md`）。实际服务跑的是 **HTTP :5000**。

## 部署位置参考
- 设备：`deploy_f413.py` 推到 F413 `/flash`。
- 服务器：`114.66.31.212`，目录 `/root/uniknect_upload/`，systemd 服务 `uniknect-upload.service`。

## 关键硬约束
- `G9/PG9/G14/PG14` = EC200U USART6(AT)，**永不可作 GPIO**。
- 设备端避免紧凑高频循环（≥250ms），否则饿死 AT。
