# 居家模式 UI (smart_home_slint_a7z · A7Z)

## 1. 概述

`smart_home_slint_a7z` 是骑行头盔融合系统「居家模式」的图形前端：一套用 **Rust + Slint** 实现的全屋智能家居中控 UI。它从原有的 Dart/Flutter 客户端 **全量移植**（8 阶段迁移，见 `MIGRATION_PLAN.md`），并在 A7Z（Cubie A7Z）板卡上以 systemd 服务常驻运行，占据 X11 `:0` 全屏。

角色与定位：

- **纯客户端 / 表现层**。它自身不持有业务真值，而是连接一台独立的 **Pi5 FastAPI 后端**（`/api/state` + `/api/ws` + 17 个 REST 端点），后端在 Flutter→Slint 迁移中「原封不动复用」。UI 只负责渲染 state 快照 + 把用户操作 POST 回后端。
- **三条外部数据源汇聚**：① Pi5 家庭后端（房间/设备/场景/能耗/安防/自动化/家庭成员/活动流）；② 本机 **米家云桥**（`xiaomi-bridge` FastAPI，代理小米 MIoT 云 + 局域网 HTTP）；③ 云端 **EC200U 采集服务器**（骑行传感器 GPS/温湿度/加速度 + ASR 语音识别结果）。
- **两套并存的 UI 范式**：v1「侧栏 + 房间网格 + 底部 6 Tab」的传统家居面板；以及 v2「Big Picture / Steam 大图模式」——瓦片网格 + 手势导航 + AR 环形（radial ring）三级钻取 + Ambient/Conjured 唤出模式，为 AR 眼镜/手势输入优化。二者共用同一份 `models::State`。
- 同目录的 `AR in home design/` 是**面向 AR 眼镜端的严格设计规范交付包**（OPTIC Home OS · 45° FOV 1080p 透视 HUD 的 MUST/NEVER 约束 + HTML 参考屏），与 Slint 实现互为设计权威与落地。

平面归属：属于 A7Z 头戴计算单元的「应用平面」，与 `ar-hud`（骑行 HUD）互斥共享同一 X11 显示——`smart-home.service` 显式 `Conflicts=ar-hud.service`，同一时刻仅一个 active。

> 平台注记：`README.md` 的性能/架构章节仍以最初移植目标 **QSM368ZP-WF（RK3568，Mali G52）** 为背景描述；但当前实际部署目标是 **A7Z**，其 PowerVR GL 栈损坏，被迫切换到 CPU 软件渲染器（详见 §7）。因此报告中 RK3568 数据为移植期基线，A7Z 为现役运行环境。

---

## 2. 硬件与平台

| 项目 | 值 / 说明 |
|---|---|
| 现役板卡 | **A7Z（Cubie A7Z）**，X11 + lightdm 显示栈 |
| 移植期基线板卡 | QSM368ZP-WF，SoC **RK3568**（Cortex-A55 ×4 + Mali G52） |
| 运行系统 | Ubuntu 22.04 aarch64，kernel 4.19.232（BSP） |
| 渲染后端（A7Z） | Slint `winit-software`（CPU 光栅）——A7Z PowerVR GL 的 DRI2 authenticate 失败，femtovg 在呈现全屏层时 100% CPU/0fps，软渲绕过 GL |
| 渲染后端（RK3568 期） | `linuxkms-noseat` + femtovg（OpenGL ES 2.0，替换 flutter-pi） |
| 显示面板 | 64 Hz LVDS（移植期基线，帧率上限 64fps） |
| 本地摄像头 | MIPI-CSI sensor → `/dev/video14`（`gst-launch v4l2src → jpegenc @10fps`） |
| 云端摄像头 | MaixCam Pro（`192.168.6.196`）→ VPS mediamtx `121.205.88.239:8554` RTSP 推流 |
| 视频硬解 | jellyfin-ffmpeg7 7.1.3-5 + rkmpp（H.264 硬解）；系统 ffmpeg 4.4.2 为备份 |
| VPU 驱动节点 | `/dev/mpp_service`（Rockchip） |
| BLE / 传感器 | 通过后端桥暴露（BLE bridge `:8091`），设备侧 FCM360 手套等由其它子系统提供 |

引脚/寄存器级细节：本子系统是纯应用层 UI，不直接操作 GPIO/USART/I2C；传感器与 BLE 帧由 Pi5 后端 / EC200U 服务器 / BLE bridge 归一化为 HTTP/JSON 后再进入 UI。米家侧的「寄存器级」寻址体现为 MIoT 的 `siid/piid/aiid`（见 §5）。

---

## 3. 软件架构与关键模块

进程模型：单一 `smart_home` aarch64 二进制。主线程跑 Slint 事件循环（UI 属性读写全部在 UI 线程），另起一个 **2-worker 的 tokio 多线程运行时**处理所有网络 I/O；跨线程回推 UI 用 `slint::invoke_from_event_loop`。

### 3.1 Rust 源码（`src/`）

| 模块 | 职责与关键逻辑 |
|---|---|
| `main.rs`（2606 行） | 入口 + 全部 UI 回调装配 + tokio 运行时 + 定时器。构造 `AppWindow`，装配 v2 手势回调（`wire_gesture!` 宏映射 8 向手势 + Summon）、设备/场景/音乐/安防/自动化/摄像头/门铃/BLE/锁屏回调；起 WS 监听、动态协议消费者、米家轮询、EC200U 采集轮询、状态拉取主循环、时钟/锁屏/空闲三个 `slint::Timer`。含大量「Flutter 逐函数镜像」的纯函数：`dev_icon`/`relative_time`/`scene_actions_for`/`compute_power_curve_path`/`lock_palette_for`/`aggregate_curves` 等。 |
| `api.rs` | Pi5 后端 HTTP + WebSocket 客户端。`Api::new` 派生 ws/ble/cam URL；`fetch_state`、`toggle_device`、`activate_scene`、`set_device_value`、`music_cmd`、`set_family_presence`、`set_security_mode`、`set_automation_enabled`、`schedule_timer`、`set_device_command`、`get_ble_status`、`ble_send`。`ws_loop_v2` 持久 WS + 指数退避重连（500ms→10s），并解析 Phase 10「动态设备协议」帧（inventory/device_added/removed/changed）。 |
| `models.rs` | serde 反序列化 Pi5 `/api/state` JSON 的全部结构（`State`/`Room`/`Device`/`Scene`/`Telemetry`/`Weather`/`Cost`/`Activity`/`Automation`/`MotionEvent`/`RoomTimeSeries`/`DeviceUsage`/`BleStatus`）。模块级 `#![allow(dead_code)]`，未知字段 serde 忽略以便后端演进。大量 camelCase↔snake_case `rename`/`alias`。 |
| `xiaomi.rs` | 米家云桥客户端（`127.0.0.1:8088`）。`CURATED` 4 设备表 + `Power::BoolProp`/`Power::IntAction` 两种电源语义 + LAN HTTP 混合路由。轮询 `/prop/get`、写 `/prop/set`、动作 `/action`；TV 走 `192.168.6.245:6095` keyevent。产出合成「米家」房间注入 state。（详见 §5、§7） |
| `camera.rs` | MJPEG-over-HTTP 解码循环。`run_mjpeg`/`run_mjpeg_cam2`/`run_mjpeg_doorbell` 三路独立（各自 `AtomicBool` 取消标志）。手写 `multipart/x-mixed-replace` 扫描：忽略 boundary 文本，直接找 JPEG SOI(`FF D8`)/EOI(`FF D9`) 自定界；`MIN_FRAME_GAP=66ms` 限 ~15fps；`image` crate 仅编 jpeg feature；`SharedPixelBuffer<Rgba8Pixel>` 跨事件循环边界传像素、UI 线程再造 `Image`；buf 超 4MB 时截断防爆。 |
| `v2_nav.rs` | v2「Big Picture」导航状态机。`NavState`（context TileGrid/Detail、分页、焦点、input_lock、Ambient/Conjured `Mode`、内嵌 `RingState`）。`dispatch()` 处理 8 向手势 + Select/Back/PageNext/PagePrev/Summon；`build_tiles_from_state`（v3 简化为「仅设备瓦片」首屏）、`build_slint_model`（4×3 分页 + 宽瓦片跨列布局）、动态协议增量 `add/remove/mutate_device`。Idle 阈值 5s 自动回落 Ambient。 |
| `ring.rs` | AR 环形三级钻取纯逻辑（**无 Slint/HTTP 依赖，带 15 个单测**）。`Rooms→Devices→Adjust`；`RingCmd::{Toggle,SetValue,Collapse}`；乐观本地翻转 + 命令下发；`ring_status()` 四态（在线/离线 × 普通/Adjust）离线告警文案。 |
| `gesture_source.rs` | 统一 `Gesture` 枚举（Up/Down/Left/Right/Select/Back/PageNext/PagePrev/Summon）。键盘（Slint FocusScope）与 `spawn_mock`（`GESTURE_AUTO_DEMO=1` 的脚本化演示序列）两条传输汇聚到同一状态机。 |
| `icons.rs` | Material Icons 码点表（从 Flutter SDK `codepoints` 抽取），`icon_char(name)->char`，未知名回退 `home_outlined` 防 tofu。字体 `assets/MaterialIcons-Regular.otf` 由 slint-build 编入二进制。 |

### 3.2 Slint UI（`ui/`）

- `main.slint`：v2 根窗口 = `AppScaffold`（StatusBar + TileGridPage|DeviceDetailPage + HintBar）+ 一堆浮层兄弟（NotificationBanner/TimerSheet/各 Dialog/LockScreen/DoorbellOverlay）。保留 `RoomData`/`FavoriteData`/`BottomNavItem` 结构给迁移期 Rust 回调（标注 MIGRATED，v2 不读但 setter 无害）。
- `theme.slint`、`data-types.slint`：设计令牌 + 共享 struct。
- `components/`（30+ 组件）：`device-tile`、`tile-grid-page`、`device-detail-page`、`radial-ring`、`ambient-corners`、`app-scaffold`、`status-bar`、`hint-bar`、`ac-panel-dialog`、`tv-remote-dialog`、`ble-detail-dialog`、`camera-dialog`、`doorbell-overlay`、`lock-screen`、`energy-page`、`security-page`、`power-curve`、`music-card`、`family-strip`、`scene-detail-dialog`、`timer-sheet` 等；`_retired/*.slint.bak` 为 v1 退役件。

### 3.3 构建

- `build.rs`：`slint_build::compile_with_config("ui/main.slint", style="fluent")`。
- `Cargo.toml`：slint 1.8（`backend-linuxkms-noseat` + `backend-winit` + `renderer-femtovg` + **`renderer-software`**（A7Z 必需）+ `compat-1-2`）；tokio 1.47、reqwest 0.12（rustls）、tokio-tungstenite 0.24、image 0.25（仅 jpeg）。release profile：thin LTO + codegen-units=1 + strip + `panic=abort`；另有 `release-dev` 快速迭代 profile。

---

## 4. 关键文件清单

| 路径（相对仓库根 `a7z_ar/`） | 作用 |
|---|---|
| `smart_home_slint_a7z/README.md` | 子系统总览：性能、架构图、板上部署路径、米家重登、依赖、性能调优记录、已知限制 |
| `smart_home_slint_a7z/MIGRATION_PLAN.md` | Flutter→Slint 8 阶段迁移计划（Phase 0–8，全部 ✓） |
| `smart_home_slint_a7z/src/main.rs` | 入口 + 事件循环 + 全部回调 + tokio 任务 + Flutter 镜像纯函数 |
| `smart_home_slint_a7z/src/api.rs` | Pi5 HTTP/WS 客户端 + 动态设备协议帧解析 |
| `smart_home_slint_a7z/src/models.rs` | `/api/state` JSON 的 serde 结构 |
| `smart_home_slint_a7z/src/xiaomi.rs` | 米家云 + LAN HTTP 混合路由，4 设备 CURATED 表 |
| `smart_home_slint_a7z/src/camera.rs` | 三路 MJPEG 解码（primary/cam2/doorbell） |
| `smart_home_slint_a7z/src/v2_nav.rs` | v2 瓦片导航状态机 + Ambient/Conjured + 分页布局 |
| `smart_home_slint_a7z/src/ring.rs` | AR 环形三级钻取纯逻辑 + 单测 |
| `smart_home_slint_a7z/src/gesture_source.rs` | 手势枚举 + mock 演示序列 |
| `smart_home_slint_a7z/src/icons.rs` | Material Icons 码点表 |
| `smart_home_slint_a7z/ui/main.slint` | v2 根窗口 + 浮层装配 |
| `smart_home_slint_a7z/ui/components/*.slint` | 30+ UI 组件 |
| `smart_home_slint_a7z/tools/smart-home.service` | systemd 单元（X11 + 软渲 + 网关地址 + 与 ar-hud 互斥） |
| `smart_home_slint_a7z/tools/build-remote.sh` | 40 核构建服务器交叉编译 helper |
| `smart_home_slint_a7z/Cargo.toml` / `build.rs` | 依赖/特性/profile + Slint 编译配置 |
| `AR in home design/AR-HOME-DESIGN-CONSTRAINTS.md` | AR HUD 设计强制约束（657 行，17 章+3 附录） |
| `AR in home design/design-system/{tokens,components}.css`、`geometry-spec.md`、`scale-to-fit.js`、`screen-template.html` | AR 设计系统资产 |
| `AR in home design/reference-screens/*.html` | 5 个 P0 参考屏（hud-main/scene-control/device-detail/energy-security/launcher-index） |

---

## 5. 协议与数据格式

### 5.1 Pi5 后端 REST（`http://192.168.3.199:8765`）

| 方法 + 路径 | 载荷 | 作用 |
|---|---|---|
| `GET /api/state` | — | 全量状态快照 |
| `POST /api/devices/{id}/toggle` | — | 设备开关 |
| `POST /api/devices/{id}/value` | `{"value": f64}` | 连续值（亮度/温度/开合度/音量） |
| `POST /api/devices/{id}/command` | `{"command": str}` | TV 键 / AC 模式风速（缺 handler 返回 404，调用方容忍） |
| `POST /api/scenes/{id}/activate` | — | 激活场景 |
| `POST /api/music/command` | `{"command": "toggle"/...}` | 音乐传输控制 |
| `PUT /api/family/{id}/presence` | `{"present": bool}` | 家庭成员在场 |
| `PUT /api/security/mode` | `{"mode": "disarm"/"home"/"away"/"sleep"}` | 安防模式 |
| `PUT /api/automations/{id}/enabled` | `{"enabled": bool}` | 自动化开关 |
| `POST /api/timers` | `{device_id, action, seconds_from_now, label}` | 一次性定时（自动开/关） |

### 5.2 WebSocket（Phase 10：`/api/ar/ws`）

- 从旧 `/api/ws`（全量广播）切到 `/api/ar/ws`（投影 ArWs* 帧），否则消费者永远看不到动态帧类型。
- 鉴权：`?token=` 查询参（WS 绕过 HTTP 中间件，无法用 header）。
- 收到任意帧即触发一次 `GET /api/state` 全量再水合；`Ping` 自动回 `Pong`。
- 动态设备协议帧（`kind` 字段）：
  - `inventory` → `{inventory:{devices:[...]}}`（空 inventory 视为 noop，避免抹掉 /api/state 的真实 17 设备表）
  - `device_added` → `{device:{...}}`
  - `device_removed` → `{deviceId}`
  - `device_changed` → `{deviceId, on, value, valueLabel}`
  - 设备对象字段：`id/name/roomId/type/on/value/unit/valueLabel/capabilities[]`

### 5.3 米家 MIoT 协议（`xiaomi-bridge` `http://127.0.0.1:8088`）

桥侧持有登录/会话/RC4 加密，UI 只发 JSON RPC：

- `GET /devices` → `{devices:[{did, isOnline, ...}]}`（在线状态刷新，客户端 ~30s）
- `POST /prop/get` → `{"params":[{did,siid,piid}]}` → `{result:[{did,siid,piid,code,value}]}`（`code==0` 才取 value）
- `POST /prop/set` → `{"params":[{did,siid,piid,value}]}`（BoolProp 写）
- `POST /action` → `{"params":{did,siid,aiid,in:[]}}`（IntAction 写：off_aiid=1）

**CURATED 4 设备（DID 来自板上 `/devices`）**：

| 设备 | DID | 类型 | 电源语义 | value(siid,piid) | LAN |
|---|---|---|---|---|---|
| 米家插座3 | `781037707` | plug | BoolProp(siid2,piid1) | — | — |
| 小爱音箱 Play 增强版 | `543514677` | speaker | BoolProp(siid2,piid2) | (2,1) 音量 0-100 | — |
| 小米电视 S55 Mini LED | `803471708` | tv | IntAction(read 2/1, action_siid2, off_aiid1, on=None) | (4,1) | `192.168.6.245:6095` |
| REDMI G Pro 27U 显示器 | `903459707` | tv | IntAction(同上) | (4,1) | 未探测 |

- **TV 混合路由**：音量/静音/关机走云 MIoT；D-pad/home/back/menu/enter 走 LAN `http://<ip>:6095/controller?action=keyevent&keycode=<key>`（免鉴权、<5ms）。
- **软静音**：音量在「保存值 ↔ 0」间切换（避开 siid8/piid1 误黑屏雷区）；音量步进每次 keyevent +1，`presses.min(50)` 上限。

### 5.4 EC200U 采集 / ASR（`http://106.126.2.127:5000`，2s 轮询）

- `GET /data/latest` → `{ts, lat, lon, alt, spd, temp, humi, ax, ay, az}`（`ts>0` 判有数据），映射为「位置/海拔速度/温湿度/加速度」4 指标卡。
- `GET /latest` → `{text}`（ASR 识别结果，去重后更新 `asr_text`）。

### 5.5 BLE bridge（`http://<host>:8091`）

- `GET /status` → `{connected, last_data, rx_count, tx_count, messages:[{data, ts}]}`
- `POST /send`（raw body = cmd，非 JSON）→ `{sent: bool}`

### 5.6 摄像头 MJPEG

- 本地 CSI：`http://<host>:8090/stream`（`Content-Type: multipart/x-mixed-replace; boundary=...`）
- MaixCam relay：`http://127.0.0.1:8091/stream`
- 帧界定：JPEG `FF D8`…`FF D9` 自定界（不依赖 boundary）。

---

## 6. 数据流与工作流程

启动到稳态：

1. `main()` 读环境变量（`BACKEND_URL`/`BACKEND_TOKEN`/`SENSOR_URL`/`XIAOMI_BRIDGE_URL`/`IDLE_SECS`/`AR_RADIAL`），建 `AppWindow`，初始化底部导航 + 锁屏调色板。
2. 从 `/var/lib/smart_home/last_state.json` 载入上次快照（后端离线也能显示旧态）。
3. 起 tokio 任务群：WS 监听（`ws_loop_v2`）、动态协议消费者、米家 10s 轮询、EC200U 2s 轮询、安全 10s tick、状态拉取主循环、环命令执行器。
4. WS 每来一帧 → `tx.send(())` → 主循环 `fetch_state()` 全量水合 → 注入米家合成房间（`room_xiaomi`，先 retain 去重）→ `invoke_from_event_loop` → `apply_state()` 铺 v1 属性 + `rebuild_v2_tiles()` 铺 v2 瓦片/环 → 缓存 `last_state` + 落盘 raw JSON。
5. 用户操作（点/手势）→ 对应 `on_*` 回调 → 乐观本地翻转 + `rt_handle.spawn` 异步 POST；`xiaomi:` 前缀 ID 分流到云桥，否则走 Pi5。
6. 三个 UI 定时器：时钟 30s（含锁屏时段调色板）、空闲 5s（超 `IDLE_SECS` 弹锁屏）、v2 idle 200ms（Conjured 超 5s 回落 Ambient + 倒计时条）。
7. 门铃：`recent_motion` 中出现新 `kind=="doorbell"` → 弹全屏浮层 + 起 doorbell MJPEG + 15s 自动消隐；「开门」查找锁设备下发 value=1。

```mermaid
flowchart TD
  subgraph board["A7Z 板上"]
    UI["smart_home (Slint/Rust)\nUI线程 + 2-worker tokio"]
    XB["xiaomi-bridge FastAPI :8088"]
    CAM["cam-mjpeg :8090\n(CSI /dev/video14)"]
    RLY["maixcam-relay :8091\n(rkmpp 硬解)"]
  end
  PI5["Pi5 后端 :8765\n/api/state /api/ar/ws"]
  MICLOUD["小米云 MIoT\napi.io.mi.com (RC4)"]
  TVLAN["小米电视 LAN :6095"]
  VPS["mediamtx VPS\n121.205.88.239:8554"]
  MAIX["MaixCam Pro\n192.168.6.196"]
  EC["EC200U 采集云 :5000\n/data/latest /latest(ASR)"]

  PI5 -->|"WS 帧触发 + REST 全量"| UI
  UI -->|"toggle/value/scene/security..."| PI5
  XB -->|"prop/get 轮询 10s"| UI
  UI -->|"prop/set /action + LAN keyevent"| XB
  XB --> MICLOUD
  UI -->|"D-pad/音量/关机"| TVLAN
  CAM -->|"MJPEG 15fps"| UI
  RLY -->|"MJPEG"| UI
  MAIX -->|"RTSP 推流"| VPS --> RLY
  EC -->|"2s 轮询 传感器+ASR"| UI
```

---

## 7. 关键技术与攻坚

1. **A7Z GL 崩溃 → 软件渲染**
   问题：A7Z 上 UI 呈现全屏层（尤其空闲锁屏）时 femtovg 100% CPU、0fps。
   根因：A7Z PowerVR GL 栈损坏——DRI2 authenticate 失败、zink 缺席，femtovg 在 render-prep 里空转。
   解决：Cargo 开 `renderer-software` 特性，`smart-home.service` 设 `SLINT_BACKEND=winit-software`，CPU 光栅绕过 GL。

2. **X11 vs DRM master 之争**
   问题：早期 `linuxkms-noseat` 与 lightdm 抢 DRM master，只有关掉显示管理器才工作。
   解决：改走 X11/winit 路径（`DISPLAY=:0` + `XAUTHORITY=/var/run/lightdm/root/:0`），`SLINT_FULLSCREEN=1` 无边框全屏覆盖 lightdm 面板；`Conflicts=ar-hud.service` 保证同一显示只有一个 active。

3. **小米电视电源的 MIoT 怪癖（IntAction）**
   问题：`prop/set` piid=1 返回 `-704220043`；探测 aiid 2/3/4 全 `-704040005`（action not found）。
   根因：TV/显示器 piid=1 是只读 int 枚举（0/1），且固件只暴露 `turn-off`（off_aiid=1），无 cloud 开机 action（关屏后整颗 SoC 断电，无网络监听）。
   解决：`Power::IntAction` 抽象（读走 prop、写走 action）；开机方向直接放弃并 log；关机走 aiid=1。物理已验证 TV 断电。

4. **TV 遥控/音量走 LAN 而非云**
   问题：云 `send_key` 返回 `INVALID OPERATION`；导航到 launcher 后 miio 云通道休眠，`prop/set` 报 `-704042011`（device unreachable）。
   解决：`192.168.6.245:6095` 未公开 HTTP `keyevent` 接受 up/down/left/right/enter/home/back/menu/volumeup/volumedown/power，<5ms 且云拒绝的键也能发；音量按 delta 连按 volumeup/down（步进 1，间隔 20ms，上限 50 次）。

5. **软静音避雷**
   问题：探 siid4/piid2 静音无效；相邻 siid8/piid1 实为「显示开关」，写 false 会黑屏吓用户。
   解决：软静音——音量在「保存值 ↔ 0」间切换，复用可靠的音量写路径，100% 生效。

6. **MaixCam 视频硬解（123%→20% CPU）**
   问题：软 ffmpeg 4.4.2 `h264` 软解 + `mjpeg` 软编 = 123% CPU。
   解决：jellyfin-ffmpeg7 + `-hwaccel rkmpp -c:v h264_rkmpp` + SW scale = 20.6% CPU（6×↓）。RGA scale filter 因 librga 1.10.4 与驱动不匹配 fallback 到 libswscale（升级 RGA 驱动可再降 <10%）。

7. **三路摄像头生命周期隔离**
   问题：tab 切换泄漏解码 task；一路取消误杀另一路。
   解决：primary/cam2/doorbell 各持独立 `AtomicBool` 取消标志，进安防 tab 起、离开取消，互不干扰；MJPEG 帧 15fps 节流 + buf>4MB 截断。

8. **米家轮询脱离 Pi5 抖动 + 空 inventory 保护**
   米家桥独立 10s tick（`/prop/get` 快轮询 + `/devices` 每 3 tick 刷在线），不受 Pi5 WS 抖动影响。Phase 10 后端在 WS 连接瞬间会先发一个空 inventory 帧（此刻 `_project_inventory()` 返回 []），消费者显式把空 inventory 当 noop，避免抹掉 `/api/state` 铺的真实 17 设备表。

9. **离线韧性**
   `last_state.json` 落盘 + 载入；`fetch_state` 失败回退缓存快照仍注入米家房间；`gateway_online` 独立于 `online`，环形 Adjust 层离线显示「未保存·⚠离线不会确认」。安全 10s tick 保证 WS 停摆也周期重绘。

10. **AR 手势导航 + 输入锁**
    键盘/mock 两路手势汇聚 `dispatch()`；翻页 550ms、Select 450ms、Back 400ms 输入锁（`schedule_unlock`）防连触；Ambient/Conjured 双模，任意方向键在 Ambient 隐式 Summon，Conjured 空闲 5s 自动回 Ambient。环形逻辑 `ring.rs` 纯函数 15 单测覆盖。

11. **AR 眼镜端设计硬约束（`AR in home design`）**
    45° FOV 1080p 透视 HUD 的不可协商规范：背景必须 `#000000`（黑=透视）、文字 ≥20px（像素角 ≈0.024°）、唯一 accent `#7be3ff`、矩形圆角=0、禁 hover/渐变/box-shadow/backdrop-filter、单屏 ≤24 可见/≤7 可交互元素、安全区 (200,120)–(1720,960)、强制 `scale-to-fit.js` 适配 1920×1080。

---

## 8. 部署 / 运行 / 状态

### 板上路径

```
/opt/smart_home_slint/smart_home                 # aarch64 二进制（字体已编入）
/opt/xiaomi-bridge/{app.py,miot_cloud.py,login_cli.py}
/opt/cam-stream/{cam-mjpeg-server.py,maixcam-relay.py}
/var/lib/xiaomi-bridge/session.json              # MIoT service_token
/var/lib/smart_home/last_state.json              # UI 离线兜底快照
/etc/systemd/system/{smart-home,cam-mjpeg,maixcam-relay,xiaomi-bridge}.service
/etc/systemd/system/xiaomi-bridge.service.d/secrets.conf   # MI_ACCOUNT_USER/PASS
/etc/smart-home-client/env                        # BACKEND_TOKEN（可选）
/var/log/smart_home.log
```

### systemd 单元要点（`smart-home.service`）

- `After=lightdm.service network-online.target`，`Requires=lightdm.service`，`Conflicts=ar-hud.service`。
- 环境：`DISPLAY=:0`、`XAUTHORITY=/var/run/lightdm/root/:0`、`SLINT_BACKEND=winit-software`、`SLINT_FULLSCREEN=1`、`SLINT_SCALE_FACTOR=1.0`、`BACKEND_URL=http://192.168.3.199:8765`、`SENSOR_URL=http://106.126.2.127:5000`、`IDLE_SECS=60`。
- `EnvironmentFile=-/etc/smart-home-client/env`（前导 `-` 使可选，首启不带 token 也能起）。
- `Restart=on-failure`、`RestartSec=3`，日志 append 到 `/var/log/smart_home.log`。

### 构建与部署

```bash
# 交叉编译（40 核构建服务器 10.24.79.1:2424，eea/eea）
tools/build-remote.sh aarch64        # rsync → rustup add aarch64 → cargo build --release
# 或本地
cargo build --release --target aarch64-unknown-linux-gnu

# 部署
scp target/aarch64-unknown-linux-gnu/release/smart_home root@192.168.6.195:/opt/smart_home_slint/
ssh root@192.168.6.195 systemctl restart smart-home

# 本地 dev
BACKEND_URL=http://192.168.6.187:8765 cargo run
```

### 米家重登（service_token 过期）

```bash
MI_ACCOUNT_USER=<phone> MI_ACCOUNT_PASS=<pw> MI_REGION=cn \
  python3 /opt/xiaomi-bridge/login_cli.py   # 图形验证码(data URL) + 短信 2FA
systemctl restart xiaomi-bridge
```

### 状态与性能（移植期基线，RK3568 / 64Hz 面板）

- 帧率 62.97 fps avg；UI 进程 CPU ~30–55%（单核）；整机 idle ~70%；内存 399MB/1.9GB；<1s 到首帧。
- 迁移全 8 阶段（Phase 0–8）✓，作为 systemd 服务运行。
- `cache-rendering-hint:true` 在静态子树开 GPU texture 缓存，性能进化 18→25→36→50→64fps。
- **A7Z 现役**：改软件渲染器运行（GL 损坏），性能特征以 CPU 光栅为准，非上述 GL 基线。

### 已知限制

| 问题 | 原因 | 绕过 |
|---|---|---|
| MaixCam stream 间歇 404 | 设备侧 rtmp_live app 未启动 | SSH MaixCam 手动拉起 |
| 小米电视云不支持开机 | 固件 MIoT spec 只暴露 off action | 物理遥控 / IR 网关 |
| 蜂窝 SIM 上传/下载 6 Mbps cap | 运营商限速 | 换大流量卡 |
| 跨运营商 peering 差 | 移动↔电信互联窄 | VPS 单侧 BBR 改善 |
| MaixCam 冷启动 4s 首帧 | RTSP probe + 等 I-frame | ffmpeg 常驻 |
| kernel 4.19 无 BBR 模块 | Quectel 魔改 BSP 缺模块 | VPS 单侧 BBR |

### 归档

- 板上：`/userdata/smart_home_slint-archive/`（源码 tar + git bundle + 二进制 + unit + README）
- 服务器：`eea@10.24.79.1:2424:/mnt/backup/ysara/smart_home_slint/`
- 交叉编译树：`/home/eea/smart_home_slint/`
- MaixCam 云接入文档：`github.com/stongry/2026yiyuan` branch `darken_neko` `maixcam-cloud-push/INTEGRATION_CONTEXT.md`
