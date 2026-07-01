# RK3568 智能家居中控 · 当前 (backend + slint + new)

> 本章覆盖 `smart-home-backend/`（FastAPI Python 后端）、`smart-home-slint/`（Rust + Slint 网关本机 UI，正式代码）与 `new/`（集成冲刺期的 scratch 副本，已冻结）三个目录，构成 QSM368ZP-WF 网关板上「前后端分离」的智能家居中控子系统。

---

## 1. 概述

### 1.1 定位与角色

本子系统是整套融合系统中的 **智能家居平面**，物理载体为 **QSM368ZP-WF 网关板**（SoC 为 RK3568，GPU 为 Mali G52），板上跑一块 **64 Hz LVDS 触摸屏**，实测平均 **62.97 fps**。它在整个「智能骑行头盔 + AR 眼镜 + 手套 + 智能家居 + 4G 语音」系统中承担：

- **家庭设备中控**：客厅/卧室/厨房/书房四个房间的灯、空调、电视、窗帘、扫地机、加湿器、门锁等虚拟/真实设备的统一状态与控制中枢。
- **数据唯一持有方（Single Source of Truth）**：Phase 8 起后端独占 mosquitto（MQTT）、NetworkManager（WiFi）、BlueZ（蓝牙）、小米 MIoT 桥、EC200U 云端传感器轮询；所有 UI 客户端只跟本机后端的 HTTP/WebSocket 对话，不再各自直连硬件。
- **AR 眼镜远程终端网关（Phase 9/10）**：向 A7Z AR 眼镜/HUD 暴露投影后的瘦身 `/api/ar/*` 接口，让眼镜作为可穿戴遥控面板联动家居。

### 1.2 架构演进阶段（贯穿全章的术语）

代码注释以「Phase」标记演进：

| 阶段 | 内容 |
|------|------|
| Phase 0–7 | Flutter → Slint 移植（见 `MIGRATION_PLAN.md`），Slint UI 上板跑到 ~62 fps |
| Phase 8 | **前后端彻底解耦**：把 MQTT/MIoT/nmcli/bluetoothctl/EC200U 五套业务逻辑从 Rust UI 二进制搬回 Python 后端，UI 只剩一个 HTTP+WS 客户端 |
| Phase 9 | AR 眼镜远程终端：投影瘦身快照 `/api/ar/snapshot`、过滤 WS `/api/ar/ws`、统一控制 `/api/ar/control` + Bearer Token 鉴权 + BLE 配网旁路 |
| Phase 10 | 动态设备协议：`inventory / device_added / device_removed / device_changed` 四种新 WS 帧，供 A7Z「Steam Big-Picture」瓦片网格渲染 |

### 1.3 三个目录的关系

- `smart-home-slint/`：**网关本机 UI 的正式代码**（Rust + Slint）。
- `smart-home-backend/`：**FastAPI 后端正式代码**（Python），前后端分离后的数据唯一持有方。
- `new/`：2026-05-28 前后从 `smart-home-slint/` 派生的 **scratch 副本，已冻结**，用于 AR HMD ↔ 网关集成冲刺的 phase 0/A/B/C 实验；其 `DEFAULT_BACKEND` 已切到 `127.0.0.1:8765`，src 中无 AR 专属代码，本质仍是网关 UI，故未并入 `a7z_ar/`，README 注明「确认无须回溯后可整目录删除」。`new/tools/` 里保存着几份正式目录没有的运维件（`smart-home.service`、`mali-perf.conf`、`build-remote.sh`、`mqtt-test-page/`）。

---

## 2. 硬件与平台

### 2.1 SoC / 板卡 / 显示

| 项 | 值 | 来源 |
|----|----|------|
| 网关板 | QSM368ZP-WF | README |
| SoC | Rockchip RK3568（4×Cortex-A55） | README / mali-perf.conf |
| GPU | Mali G52（暴露 OpenGL ES 3.2） | README / Cargo.toml 注释 |
| 显示 | 64 Hz LVDS 触摸面板，实测均值 62.97 fps | README |
| 触摸 | GT911（`gt911-touch.service`，与 Slint 直接读输入互斥） | smart-home.service |
| 操作系统 | Ubuntu 22.04（arm64，glibc 2.35，默认 root 账户） | service 文件 / .cargo/config.toml |
| 蓝牙栈 | BlueZ 5.64（板上实测） | drivers/bluetooth.py |
| 显示旋转 | `SLINT_KMS_ROTATION=90` | smart-home.service |

### 2.2 GPU/CPU 调频引脚（性能锁频关键）

`new/tools/mali-perf.conf`（部署到 `/etc/tmpfiles.d/`）通过 sysfs 写入锁频：

- **GPU 调速器**：`/sys/devices/platform/fde60000.gpu/devfreq/fde60000.gpu/governor` ← `performance`
  - Mali G52 频率档位：`200/300/400/600/700/800 MHz`
  - 默认 `simple_ondemand` 会把 GPU 钉在最低 200 MHz → 主线程 CPU 补偿式软件曲面细分
- **CPU 调速器**：`/sys/devices/system/cpu/cpu{0,1,2,3}/cpufreq/scaling_governor` ← `performance`
  - `performance` 把 4×A55 全核拉到 **1.992 GHz**（默认 interactive 只到 1.416 GHz）

### 2.3 关联外设 / 网络端口一览

| 外设/服务 | 地址/端口 | 说明 |
|-----------|-----------|------|
| 网关后端 FastAPI | `0.0.0.0:8765` | 唯一后端 |
| 网关生产 IP | `192.168.3.199` | README |
| 老开发期后端（Pi5） | `192.168.6.187:8765` | `DEFAULT_BACKEND` 常量遗留 |
| MQTT broker（本机 mosquitto） | `127.0.0.1:1883` | Phase 8 移到板上 |
| 老 MQTT broker | `192.168.3.193:1883` | Phase 8 前 DSLamp 独立机 |
| MJPEG 摄像头流 | `127.0.0.1:8090/stream`（`cam-mjpeg.service`） | camera.rs |
| BLE 桥 | `http://<host>:8091` | api.rs（`BLE_URL` 覆盖） |
| 老小米桥（已废弃） | `127.0.0.1:8088` | 被 drivers/xiaomi.py 吸收 |
| EC200U 云传感器 | `http://106.126.2.127:5000` | `/data/latest` + `/latest` |
| 构建服务器 | `10.24.79.1:2424`（40 核，user/pass=eea/eea） | build-remote.sh |
| MQTT 测试页 | `http://localhost:8099`，MQTT-over-WS `ws://localhost:9001` | mqtt-test-page/serve.sh |
| AR BLE 配网 GAP 名 | `qsm368_home`，UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` | ar-provision-bringup.sh |

---

## 3. 软件架构与关键模块

### 3.1 后端 `smart_home_backend/`（Python / FastAPI）

数据流全部经 `StateStore` 单一真源；REST 触发变更，`StateStore` 路由到设备 Driver 后广播给所有 WS 订阅者。

- **`main.py`（1048 行）**：FastAPI 入口与全部路由。
  - `lifespan`：启动遥测模拟器 + 五个 Phase 8 Driver（dslamp/xiaomi/wifi/bluetooth/ec200u），把 `store._broadcast` 作为广播回调交给各 Driver。
  - `ar_token_gate` HTTP 中间件：非环回来源必须带 `Authorization: Bearer <AR_TOKEN>`，环回（127.0.0.1/::1/localhost）豁免；`AR_TOKEN=""` 时整体关闭。
  - REST 端点：设备 toggle/value、场景 activate、自动化 enabled、活动日志、音乐、安防模式、定时器、待办、家人在场；Phase 8 的 `/api/lamps`、`/api/xiaomi`、`/api/wifi`、`/api/bluetooth`、`/api/sensor/ec200u`。
  - WebSocket：`/api/ws`（全量帧）与 `/api/ar/ws`（投影瘦身帧 + Phase 10 inventory）。
  - Phase 9/10 投影函数：`_project_snapshot`（全量 Snapshot → ~2 KB 的 `ArSnapshot`）、`_project_inventory`、`_classify_alert_severity`、`_device_capabilities`（按设备 type 推能力 token）。
  - Phase 10 `_demo/*` 端点：仅开发用，合成 device_added/removed/changed 帧。
- **`models.py`（740 行）**：Pydantic 模型 + 全部 WS 帧 schema。核心 `DeviceState / Room / Scene / RoomTelemetry / Weather / Telemetry / Automation / ActivityEvent / Snapshot`；WS 帧 `WsHello / WsDeviceUpdate / WsTelemetryUpdate / ...`；Phase 9/10 的 `ArDevice / ArSnapshot / ArDeviceMeta / ArInventory / ArWs*`；统一控制体 `ArControlRequest`。别名统一走驼峰（`valueLabel/roomId/powerW/dailyKwh` 等）以对齐前端。
- **`state.py`（1629 行）**：`StateStore` 中枢。
  - 设备/场景/自动化索引、Driver 路由表、订阅者集合、异步锁。
  - `_TimeSeriesBuffer`：**144 槽 × 600 s = 24 h**、10 分钟分辨率的墙钟环形缓冲，`append` 按 `int(t/600)%144` 覆盖槽位，天然滚动无需压缩。
  - 遥测模拟器 `_simulator_loop`：5 s 一 tick（房间传感器），天气每 30 s，用量每 30 s，成本每 60 s，午夜翻转检测；`~8%` 概率合成移动/门铃事件。
  - 每指标模拟：温/湿/功率/日 kWh/PM2.5/CO₂/VOC/噪声/照度/舒适度，均带高斯漂移 + 目标回归；`_real_metrics` 命中的指标交给 MQTT 实测覆盖、跳过模拟。
  - 成本：`rate = 0.56 ¥/kWh`，碳因子 `0.5366 kg CO₂/kWh`（2022 中国电网）。
  - 设备在时累计 `_account_on_time_transition`、定时器 `_timer_loop`（每秒轮询触发）、音乐 `_music_loop`（每秒推进）、Phase B MQTT 入站回调。
  - `_persist`：原子写（临时文件 + `os.replace`）到 `SMART_HOME_STATE`（`/var/lib/smart-home-backend/state.json`）；遥测不持久化。
- **`seed.py`（309 行）**：默认四房间设备、遥测种子、天气预报、收藏、音乐目录、家人、待办、四场景（回家/离家/睡眠/影院）及各场景的设备动作映射 `scene_actions()`。
- **`config.py`（308 行）**：可选 `devices.yaml` 真机绑定（`memory/mqtt/hass` 三种 Driver；`SensorBinding` 可只替换单个遥测字段并保留其余模拟；`extra_rooms/extra_devices`）；缺文件/缺 pyyaml 都优雅回落到纯模拟，永不因配置拒绝启动。搜索序 `$SMART_HOME_CONFIG → ./devices.yaml → /etc/smart-home-backend/devices.yaml`。
- **`drivers/`**：见 §3.2。

### 3.2 后端硬件 Driver（`drivers/`）

统一生命周期：`drv.start(broadcast) → 端点调用 drv.foo() → drv.stop()`。各 Driver 自己序列化 WS 帧并经 `broadcast` 推到 `/api/ws`。

| 模块 | 目标 | 关键点 |
|------|------|--------|
| `mqtt_dslamp.py` | mosquitto `127.0.0.1:1883` | 订 `lamp/+/state`、发 `lamp/{SUFFIX}/cmd`；断线指数退避（0.5→10 s）；WS 帧 `type=lamps_update` |
| `xiaomi.py` | 内嵌 MIoT mock（吸收老 8088 桥） | 4 台 mock 设备；`REMOTE_KEYS` 白名单遥控键；WS 帧 `type=xiaomi_update` |
| `wifi.py` | `nmcli`（`wlan0`） | terse `-t` 输出解析；scan/status/connect/disconnect/radio；WS 帧 `type=wifi_status_update` |
| `bluetooth.py` | `bluetoothctl`（BlueZ 5.64） | scan/paired/status/power/pair/connect/disconnect；`--timeout` 定时扫描；WS 帧 `type=bluetooth_status_update` |
| `ec200u_sensor.py` | 云 `106.126.2.127:5000` | 2 s 轮询 `/data/latest`+`/latest`（ASR）；WS 帧 `ec_metrics_update`/`asr_update` |
| `_legacy.py` | Phase A 参考实现 | `Driver/InMemoryDriver/MqttDriver/HassDriver`，`__init__.py` 再导出 |

### 3.3 前端 `smart-home-slint/src/`（Rust + Slint）

- **`main.rs`（2996 行）**：tokio ↔ Slint 桥；WS 监听后端推送、REST POST 驱动状态变更；设备/房间/场景/活动/天气图标映射、相对时间中文化、场景色板等；启动读 `BACKEND_URL / SENSOR_URL / IDLE_SECS / CAM_URL` 环境变量。**顶部 `#![allow(dead_code)]`** 规避 rustc 1.95.0 在 `check_mod_deathness` 的 ICE（切片越界 panic）。
- **`api.rs`（557 行）**：单一 HTTP + WebSocket 客户端。`WsEvent` 分类（`Generic` 触发全量 `/api/state` 重拉；`TelemetryOnly` 跳过昂贵重拉；Phase 8 的 Lamps/Xiaomi/Wifi/Bluetooth/EcMetrics/Asr 各自切片刷新）；`ws_loop` 指数退避重连（500 ms→10 s）；`classify_ws_text` 按 `type`（Phase 8 驱动帧）或 `kind`（老状态帧）分类。
- **`camera.rs`（241 行）**：MJPEG over HTTP 解码。按 JPEG SOI(`FF D8`)/EOI(`FF D9`) 自定界，忽略 multipart boundary；**限速 ~15 fps**（`MIN_FRAME_GAP=66 ms`）；解码为 RGBA8 经 `invoke_from_event_loop` 回主线程；支持 Camera / Doorbell 两个渲染目标。
- **`models.rs`（424 行）**：纯 serde DTO，镜像 `/api/state` 与 Phase 8 各 envelope；`#[serde(default)]` + 别名兼容驼峰/蛇形，无协议逻辑。
- **`icons.rs`（276 行）**：Material Icons 字形名 → 字符映射。
- **`ui/`**：`main.slint`（1483 行）+ `theme.slint`（79 行）+ `new/ui/components/*.slint`（约 45 个组件：设备卡/瓦片、场景瓦片、房间栏、能耗页、安防页、门铃浮层、MQTT 页、米家页、WiFi/蓝牙/TV 遥控/空调对话框、锁屏、软键盘 OSK 等）。

---

## 4. 关键文件清单

| 路径 | 作用 |
|------|------|
| `smart-home-backend/README.md` | 后端定位、客户端链路、部署路径说明 |
| `smart-home-backend/smart-home-backend.service` | systemd 单元（root、`0.0.0.0:8765`、Phase 8/9 环境变量） |
| `smart-home-backend/ar-provision.service` | A7Z BLE 配网/心跳旁路 systemd 单元 |
| `smart-home-backend/requirements.txt` | fastapi/uvicorn/pydantic/websockets/aiomqtt/httpx/PyYAML |
| `smart-home-backend/tools/ar-provision-bringup.sh` | BLE 广播 bringup（hciconfig + bluetoothctl，GAP 名 qsm368_home） |
| `smart_home_backend/main.py` | FastAPI 路由 + WS 推送 + AR 投影/鉴权 |
| `smart_home_backend/state.py` | StateStore 单一真源 + 模拟器 + 时序缓冲 + Driver 路由 |
| `smart_home_backend/models.py` | Pydantic schema + 全部 WS 帧 + AR 投影模型 |
| `smart_home_backend/config.py` | `devices.yaml` 真机绑定加载（可选，优雅回落） |
| `smart_home_backend/seed.py` | 默认房间/设备/场景/遥测/家人/音乐种子 |
| `smart_home_backend/drivers/mqtt_dslamp.py` | DSLamp MQTT 驱动（lamp/+/state, lamp/{SUFFIX}/cmd） |
| `smart_home_backend/drivers/xiaomi.py` | 米家/MIoT 内嵌 mock 桥 |
| `smart_home_backend/drivers/wifi.py` | nmcli 异步封装 |
| `smart_home_backend/drivers/bluetooth.py` | bluetoothctl 异步封装（BlueZ 5.64 兼容） |
| `smart_home_backend/drivers/ec200u_sensor.py` | EC200U 云传感器 2 s 轮询 |
| `smart-home-slint/src/main.rs` | Slint UI 入口、事件循环、状态桥 |
| `smart-home-slint/src/api.rs` | HTTP + WS 客户端（Phase 8 全端点代理） |
| `smart-home-slint/src/camera.rs` | MJPEG 解码（15 fps 限速） |
| `smart-home-slint/src/models.rs` | serde DTO |
| `smart-home-slint/Cargo.toml` | linuxkms + skia（板）/ winit + software（Win）双目标 |
| `smart-home-slint/.cargo/config.toml` | aarch64 交叉编译（Jammy arm64 sysroot + mold） |
| `new/tools/smart-home.service` | UI systemd 单元（KMS_ROTATION=90，Conflicts=gt911） |
| `new/tools/mali-perf.conf` | Mali G52 + A55 governor 锁频（→ /etc/tmpfiles.d/） |
| `new/tools/build-remote.sh` | 40 核构建服务器远程编译脚本 |
| `new/tools/mqtt-test-page/index.html` | DSLamp 虚拟台灯 MQTT-over-WS 测试页 |
| `smart-home-slint/MIGRATION_PLAN-v2.md` | Phase 8 前后端解耦迁移计划（14 步提交计划） |

---

## 5. 协议与数据格式

### 5.1 DSLamp MQTT 协议（`Death Stranding Table Lamp/PROTOCOL.md` §4/§5）

- **订阅**：`lamp/+/state` — 设备发布的 **retained JSON**。
- **发布**：`lamp/{SUFFIX}/cmd` — fire-and-forget JSON 命令，QoS 0。
- **`{SUFFIX}`**：灯 MAC 的**末 6 位十六进制**，例 `FFFE14`。
- **状态 JSON**：`{online, name, power, color:[r,g,b], brightness, effect, wifi, mqtt, strips:[...]}`；每灯 **5 条灯带**（`strip` 索引 0..=4，0=最左）。
- **命令 JSON**：整灯 `{"power":bool}` / `{"brightness":0.0..1.0}` / `{"color":[r,g,b],"effect":"static"}` / `{"effect":"static|rainbow_cycle|rainbow_chase|breath|off"}`；单带追加 `{"strip":int, ...}`。
- retained 清空（空 payload）→ 从发现表删除该灯。

### 5.2 后端 REST（节选）

```
GET  /api/state            全量 Snapshot
GET  /api/telemetry        仅实时传感读数
POST /api/devices/{id}/toggle
PUT  /api/devices/{id}/value        {value, turn_on_if_needed}
POST /api/scenes/{id}/activate
PUT  /api/automations/{id}/enabled  {enabled}
POST /api/music/command             {command: play|pause|toggle|next|prev}
PUT  /api/security/mode             {mode: disarm|home|away|sleep}
POST /api/timers                    {device_id, action, seconds_from_now, label}
GET  /api/lamps ; POST /api/lamps/{suffix}/{power|brightness|color|effect|strip}
GET  /api/xiaomi/devices ; POST /api/xiaomi/{did}/{prop|action}
GET/POST /api/wifi/{status|scan|connect|disconnect|radio}
GET/POST /api/bluetooth/{status|scan|paired|power} ; POST /api/bluetooth/{mac}/{pair|connect|disconnect}
GET  /api/sensor/ec200u             {has_data, latest, asr}
GET  /api/health                    {status, revision}
```

### 5.3 WebSocket 帧

- **`/api/ws`**：连上先发 `hello`（全量 Snapshot），随后 `device_update / scene_activated / telemetry_update / automation_update / activity_append / music_update / cost_update / device_usage_update / security_mode_changed / timer_update / motion_event / todo_update / family_update`。Phase 8 驱动帧用 `type` 字段（`lamps_update/xiaomi_update/wifi_status_update/bluetooth_status_update/ec_metrics_update/asr_update`），老状态帧用 `kind` 字段。
- **`/api/ar/ws`**（Phase 9/10，`?token=<AR_TOKEN>` 鉴权）：先发 Phase 10 `inventory` 帧（含能力/范围/单位的完整设备元数据），再发 `hello`（`ArSnapshot`）；此后把全量帧投影为 `device_update/device_changed/telemetry_brief/alert/asr/security_mode/scene_activated/device_added/device_removed`，其余帧（timer/cost/todo/family/music/time_series/...）直接丢弃。

### 5.4 AR 统一控制 `POST /api/ar/control`

```json
{"op": "scene|device_toggle|device_value|security_mode|alert_ack",
 "id": "<scene_id|device_id|alert_id>",
 "value": <float?>, "mode": "<disarm|home|away|sleep>?"}
```
落回同一 `StateStore` 方法，所有既有 WS 广播照常触发，本机 Slint UI 保持同步。

### 5.5 EC200U 云端点

- `GET /data/latest` → 传感指标，`ts>0` 判定有数据。
- `GET /latest` → ASR 转写文本 `{text}`。

---

## 6. 数据流与工作流程

### 6.1 典型控制链（本机 UI 点灯）

1. 用户在 Slint UI 触摸设备卡 → `api.rs` `POST /api/devices/{id}/toggle`。
2. 后端 `StateStore.toggle_device`：取锁 → 经该设备 Driver `apply_on` → 累计在时 → `revision++` → 原子持久化。
3. `_broadcast_device` 推 `device_update` 帧给所有 WS 订阅者；`_append_activity` + `_broadcast_activity` 追加活动日志。
4. `api.rs` `ws_loop` 收到 `device_update`（`kind`）→ `WsEvent::Generic` → 重拉 `/api/state` → 刷新 Slint 模型。
5. 若设备绑定了真机（MQTT），Driver `apply_on` 会发 `lamp/{SUFFIX}/cmd`，真机回 `lamp/{SUFFIX}/state` → `_ingest_state` → `lamps_update` 帧 → UI 切片刷新。

### 6.2 组件数据流图

```mermaid
flowchart LR
  subgraph board["QSM368ZP-WF 网关板 (RK3568)"]
    UI["smart-home-slint UI\n(Slint + tokio)"]
    BE["smart-home-backend\n(FastAPI StateStore)"]
    MOSQ["mosquitto\n127.0.0.1:1883"]
    NM["NetworkManager\nnmcli wlan0"]
    BZ["BlueZ hci0\nbluetoothctl"]
    CAM["cam-mjpeg\n:8090/stream"]
  end
  CLOUD["EC200U 云\n106.126.2.127:5000"]
  LAMP["DSLamp 台灯\nlamp/+/state"]
  AR["A7Z AR 眼镜/HUD"]

  UI -->|"REST /api/*"| BE
  BE -->|"WS /api/ws 推送"| UI
  UI -->|"MJPEG 15fps"| CAM
  BE -->|"lamp/{SUFFIX}/cmd"| MOSQ
  MOSQ -->|"lamp/+/state"| BE
  MOSQ <-->|"MQTT"| LAMP
  BE -->|"nmcli"| NM
  BE -->|"bluetoothctl"| BZ
  BE -->|"2s 轮询"| CLOUD
  AR -->|"Bearer /api/ar/control"| BE
  BE -->|"/api/ar/ws 投影帧"| AR
```

### 6.3 遥测模拟器时序

`_simulator_loop` 每 5 s：午夜翻转检测 → `_tick_rooms`（十指标漂移）→ `_tick_time_series`（追加 144 槽缓冲）→ 每 6 tick(30s) 天气/用量，每 12 tick(60s) 成本，`~8%` 概率合成移动/门铃 → 广播 `telemetry_update`。命中 `_real_metrics` 的指标由 MQTT 实测覆盖，跳过漂移。

---

## 7. 关键技术与攻坚

1. **前后端业务逻辑倒灌 UI（Phase 8 核心攻坚）**
   - 问题：Phase 8 前，Slint UI 二进制里塞了 MQTT DSLamp 解析、MIoT did/prop/action 客户端、nmcli 解析、bluetoothctl 命令集、EC200U 云轮询五套业务逻辑；改任何一个协议字段都要交叉编译 ~25 MB 二进制、~3 分钟构建再重刷。
   - 根因：UI 直连七个端点，四个是「业务逻辑」而非「渲染」。
   - 解决：`MIGRATION_PLAN-v2.md` 的 14 步可独立回滚提交计划，把四套逻辑搬回 Python 后端 `drivers/`，UI 收敛为**唯一端点** `127.0.0.1:8765/api/*` + `/api/ws`；UI 从此可数周冻结，后端独立演进；删 `mqtt/xiaomi/wifi/bluetooth.rs` + 丢 rumqttc，二进制瘦 ~2 MB。

2. **Mali G52 GPU 调速器欠估 femtovg 负载导致掉帧**
   - 问题：`simple_ondemand` 只统计大命令提交、不计 60 fps UI 的「短而密」小批量，GPU 钉在最低 200 MHz，主线程 CPU 补偿式曲面细分；实测 `simple_ondemand@200MHz` 均 55 fps、抖动 42–64。
   - 解决：`mali-perf.conf`（`/etc/tmpfiles.d/`，boot 时早于 UI 服务）把 GPU governor 写 `performance`（→800 MHz）、CPU 四核写 `performance`（→1.992 GHz）；结果稳定 64 fps 锁 vsync，主线程 CPU 从 57%→39%，温度仍 ~53 ℃ 在热包线内。

3. **femtovg 渲染器 CPU 瓶颈 → 换 Skia**
   - 问题：femtovg 是 GLES-2 时代设计，所有路径曲面细分 + 文字排版走 CPU，GPU 只做最终光栅；burn-in 见主线程 39% CPU 饱和、Mali 仅 ~10% 忙、home 页爆发掉帧。
   - 根因：Mali G52 实际暴露 GLES 3.2（libmali 字串确认 `OpenGL ES 3.2`）。
   - 解决：`Cargo.toml` 改用 `renderer-skia`——GLES3 上 Skia 用 stencil-and-cover 把曲面细分搬上 GPU，CPU 只录制绘制命令；代价：二进制 +10 MB、首编更慢、多 clang/llvm/python3/ninja 依赖。运行时 `SLINT_BACKEND` 里的「femtovg」只是历史标签。

4. **WS 心跳帧引发周期性 stutter**
   - 问题：模拟器每 5 s 发 `telemetry_update`（外加 time_series_point/music_update/cost_update/device_usage_update），这些原本落到未知帧分支触发全量 `/api/state` 重拉 + ~15 次 ModelRc 交换，home 页每 5 s 卡一下。
   - 解决：`classify_ws_text` 把这些周期帧降级为 `WsEvent::TelemetryOnly`，dispatch 跳过昂贵重拉路径。

5. **rustc 1.95.0 ICE**
   - 问题：`rustc_passes::dead::check_mod_deathness` 渲染未用字段诊断时切片越界 panic（`models`/`xiaomi`）。
   - 解决：crate 级 `#![allow(dead_code)]` 让该 pass 不构建诊断，绕过编译器 bug；被保留的协议字段（Scene.color、Cost.rate_yuan_per_kwh 等）为线格式完整性无害保留。

6. **交叉编译 pkg-config sysroot 污染主机构建**
   - 问题：非后缀 `PKG_CONFIG_SYSROOT_DIR/LIBDIR` 同时作用于 x86_64 主机构建，导致原生依赖（fontconfig/drm/gbm）解析到 aarch64 sysroot、桌面链接拉进 ARM64 libc.so.6 失败。
   - 解决：`.cargo/config.toml` 所有 pkg-config 变量加 `_aarch64_unknown_linux_gnu` 后缀，仅作用于交叉目标；链接用 mold + Jammy arm64 sysroot（glibc 2.35）。

7. **BlueZ 5.64 命令差异**
   - 问题：`bluetoothctl devices Paired` 在 5.64 被拒绝。
   - 解决：改用 `bluetoothctl paired-devices` 取配对集，`bluetoothctl devices` 全量枚举后按配对集打标；`--timeout N scan on` 定时发现。

8. **AR BLE 配网旁路（legacy hciconfig leadv 失效）**
   - 问题：BlueZ 5.50+ 在 bluetoothd 运行时忽略 `hciconfig leadv` 老路径，眼镜 bluer 扫描器看不到设备。
   - 解决：`ar-provision-bringup.sh` 改走 bluetoothctl D-Bus Advertising1（`advertise on` 连接式 ADV_IND），GAP 名 `qsm368_home`、UUID `5c8e7a00-...-0000`；60 s 心跳重申广播；用 Bash 而非 Python 以省 211 MB 紧凑 rootfs。

9. **网关 UI ↔ AR 眼镜的负载/鉴权隔离（Phase 9/10）**
   - 问题：眼镜是可穿戴遥控面板而非仪表盘，全量 Snapshot ~10 KB 对其 WiFi/BLE 链路偏重；且暴露到 LAN 需鉴权，但本机 Slint UI 不能被鉴权卡住。
   - 解决：`_project_snapshot` 折成 ~2 KB `ArSnapshot`，`/api/ar/ws` 丢弃眼镜不渲染的帧；`ar_token_gate` 中间件对非环回强制 Bearer、环回豁免；WS 因绕过 HTTP 中间件而在端点内重复做 `?token=` 校验。

---

## 8. 部署 / 运行 / 状态

### 8.1 后端

- 部署在网关 `/opt/smart-home-backend/`，由 `a7z_ar/AR_linux_a7z/tools/deploy_backend_phase9.py` 推送（自动备份 `.bak-phase9/`、生成 `AR_TOKEN` 写入 `/etc/smart-home-backend.env`（chmod 600）、重启服务），回拉用 `pull_backend.py`。
- systemd 单元 `smart-home-backend.service`：`User=root`（需特权驱动 nmcli/bluetoothctl），`After/Wants` mosquitto/NetworkManager/bluetooth；`ExecStart=/usr/bin/python3 -m uvicorn smart_home_backend.main:app --host 0.0.0.0 --port 8765`；环境变量 `SMART_HOME_STATE / MQTT_BROKER=127.0.0.1:1883 / SENSOR_URL=http://106.126.2.127:5000 / WIFI_IFACE=wlan0 / BT_SCAN_SECS=8`，`EnvironmentFile=-/etc/smart-home-backend.env`（前导 `-` 使首启可选）。
- 日志 `journalctl -u smart-home-backend -f` 或 `/var/log/smart-home-backend.log`。
- `ar-provision.service`：`ExecStart=/opt/ar-provision/bringup.sh`，`After/Requires bluetooth.service`，SIGTERM/TimeoutStopSec=5。

### 8.2 前端 UI

- 部署在网关 `/opt/smart_home_slint/`，`ExecStart=/opt/smart_home_slint/smart_home`，`Restart=always`，日志 `/var/log/smart_home.log`。
- `smart-home.service`：`After` 含 `cam-mjpeg.service smart-home-backend.service systemd-tmpfiles-setup.service`；**`Conflicts=gt911-touch.service`**（Slint 直接读输入设备与 uinput 注入互斥）；环境 `SLINT_KMS_ROTATION=90 / BACKEND_URL=http://127.0.0.1:8765 / IDLE_SECS=60 / CAM_URL=http://127.0.0.1:8090/stream`。
- **部署铁律**：务必拷 `tools/mali-perf.conf` 到 `/etc/tmpfiles.d/`；MQTT_BROKER/XIAOMI_BRIDGE_URL/SENSOR_URL/WIFI_IFACE/BT_SCAN_SECS 等已迁入 Python 后端，**不要加回 UI 单元**。
- `src/main.rs` 的 `DEFAULT_BACKEND` 仍是老 Pi5 期 `192.168.6.187:8765`，部署时由 service 的 `BACKEND_URL=127.0.0.1:8765` 覆盖；裸跑 `cargo run` 需自设 `BACKEND_URL`。

### 8.3 构建

- 交叉编译目标 `aarch64-unknown-linux-gnu`（Jammy arm64 sysroot `/opt/sysroot-jammy-arm64`，mold 链接，`jobs=40`）。
- `new/tools/build-remote.sh`：rsync 到 40 核构建服 `10.24.79.1:2424`（user/pass=eea），`cargo build --release --target aarch64-...`，取回二进制。
- release profile：`lto=false, codegen-units=16, strip=true, opt-level=3, panic=abort`（为 40 核构建服优化，牺牲 ~10–15% 运行时换 ~70% 编译墙时，嵌入式瓶颈在 GPU 非 CPU 可接受）。

### 8.4 客户端矩阵

| 客户端 | 链路 |
|--------|------|
| `smart-home-slint/`（本机 UI） | `http://127.0.0.1:8765` |
| `a7z_ar/smart_home_slint_a7z/`（A7Z 家居 UI） | `http://192.168.3.199:8765` + Bearer token |
| `a7z_ar/ar-hud-slint/`（A7Z 骑行 HUD，Phase 9） | `/api/ar/snapshot` · `/api/ar/ws` · `/api/ar/control` |

### 8.5 状态

- Phase 8 前后端解耦、Phase 9 AR 远程终端、Phase 10 动态设备协议均已落地并在网关生产机（`192.168.3.199`）运行；本机 UI 上板 ~62.97 fps。
- `new/` 为已冻结 scratch 副本，确认无回溯需求后可整目录删除。
- 米家仍为内嵌 mock（生产 MIoT 客户端可按同一 REST 契约后续替换）；真机绑定走可选 `devices.yaml`，缺省纯模拟。
