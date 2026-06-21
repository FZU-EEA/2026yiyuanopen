# smart-home-backend — QSM368ZP 网关后端

跑在 QSM368ZP-WF 网关板（192.168.3.199）上的 FastAPI 后端，绑定 `0.0.0.0:8765`。
Phase 8 起为前后端分离架构的唯一数据持有方：**独占** mosquitto、NetworkManager、
BlueZ、小米 MIoT 桥、EC200U 传感器轮询——UI 客户端只跟本服务的 HTTP/WS 说话。

## 客户端

| 客户端 | 链路 |
|--------|------|
| `smart-home-slint/`（网关本机 UI） | `http://127.0.0.1:8765` |
| `a7z_ar/smart_home_slint_a7z/`（A7Z 家居 UI） | `http://192.168.3.199:8765` + Bearer token |
| `a7z_ar/ar-hud-slint/`（A7Z 骑行 HUD，Phase 9 网关联动） | `/api/ar/snapshot` · `/api/ar/ws` · `/api/ar/control` |

AR 通道协议见 `a7z_ar/ar-network-spec/30-wifi-gateway-api.md`，
Phase 10 动态设备帧见 `a7z_ar/docs/dynamic-device-protocol.md`。

## 布局

```
smart_home_backend/        FastAPI 应用
  main.py                  路由 + WS 推送
  models.py                状态/设备 schema
  state.py / seed.py       状态机 + 初始数据
  config.py                环境配置
  drivers/                 mosquitto / MIoT / EC200U 等驱动
smart-home-backend.service systemd 单元（部署到 /etc/systemd/system/）
ar-provision.service       A7Z BLE 配网服务单元
tools/ar-provision-bringup.sh
requirements.txt
```

## 部署

部署在网关 `/opt/smart-home-backend/`，由
`a7z_ar/AR_linux_a7z/tools/deploy_backend_phase9.py` 推送（自动备份到
`.bak-phase9/`、生成 `AR_TOKEN` 写入 `/etc/smart-home-backend.env`、重启服务）。
回拉用 `pull_backend.py`。

```bash
journalctl -u smart-home-backend -f      # 或
tail -f /var/log/smart-home-backend.log
```

> Bearer token 的正本在网关 `/etc/smart-home-backend.env`（chmod 600）；
> 本地缓存 `**/.ar_token` 已被 .gitignore 排除，不得入库。
