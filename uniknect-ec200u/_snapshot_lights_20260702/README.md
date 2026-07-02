# UniKnect 项目快照 — 2026-07-02（灯控修改后）

设备端 + 服务端 当前代码 + 文档（含**蓝牙 API 文档 `docs/BLE_API.md`**）。

## 目录
| 子目录 | 内容 |
|---|---|
| `device-code/` | F413 设备端 MicroPython（8 个文件，板上即此版）|
| `server/` | 服务端（线上基准 `uniknect_upload`）|
| `docs/` | **`BLE_API.md`（蓝牙接口）** + `HTTP_API.md`/`API.md`（HTTP 只读 API）+ 各报告/引脚/归档 |

## 本快照相对上一份（_snapshot_full_20260702）的新增 —— 灯控修改
1. **`head` 位 → 真头灯 PF6**：BLE 写 `210,head,left,right,211` 的 `head` 位现在经 `head_light.set_enabled()` 控制 PF6 头灯亮/灭（不再驱动 G7 废脚）。
2. **头灯光感调光**：`head_light.set_ambient(ldr)` 已实现——按光敏 GL5528 缩放头灯亮度（暗→亮、亮→暗）。阈值 `LDR_DARK/LDR_BRIGHT/LDR_INVERT/AMBIENT_MIN_SCALE` 在 `head_light.py` 顶部，**需上板按实测极性/范围调**。
3. **左灯 = 转向灯**：`ws2812_light.FLOW_ENABLED=False` → 左条(G8)不再跑黄色流光，改为按 BLE `left` 位闪烁，和右条(PF3)对称。
4. **蓝牙代码未动**（`helmet_ble.py` 不变）。

→ 现在 BLE 灯控三位**均生效**：`head`=头灯 PF6、`left`=左转向灯、`right`=右转向灯。

## 其余功能（沿用）
- 遥测 ~2Hz、GNSS 1Hz、IMU 4Hz、AT 冷却 50ms、方式B。
- 本地碰撞检测(三轴)、碰撞短信、心率连续采样(50Hz/250ms)。
- 服务端心率展示规则(≥70/保持/断线清零)、公共 API `/api/v1`、高德地图+GCJ02。

## 关键约束
- `G9/PG9/G14/PG14` = EC200U USART6(AT)，永不可作 GPIO。
- 光感阈值默认假设"LDR 越大=越亮"，**上板务必验证极性**（遮光/照光看遥测 ldr 值），必要时 `LDR_INVERT=True`。

## 部署
- 设备：`deploy_f413.py` 推到 F413 `/flash`（本轮灯控改了 `main.py`/`head_light.py`/`ws2812_light.py`）。
- 服务器：`114.66.31.212:/root/uniknect_upload/`，systemd `uniknect-upload.service`。
