# 骑行 HUD (ar-hud-slint · A7Z)

## 1. 概述

`ar-hud-slint` 是运行在 **Radxa Cubie A7Z（QSM368ZP）** 板卡上、通过 **AR 眼镜（DP Alt 输出）** 呈现的骑行抬头显示（HUD）子系统。它是 `ar_hud_linux` 早期 Python/pygame 版本的 **Rust + Slint 重写版**，用 Slint 的 femtovg（OpenGL ES 2.0）/软件光栅渲染取代 pygame。

在整个「2026 移远智能骑行头盔 + AR 眼镜 + 手套 + 智能家居 + 4G 语音」融合系统里，它处于 **A7Z 显示/呈现平面（presentation layer）**，扮演「所有传感与导航数据的最终可视化终端」：

- 从头盔（BLE `200helmet` / 遗留 `XR_HUD_ESP32`）或 ar-glove 中继的 Unix socket 拿心率/速度/雷达威胁；
- 从 RK3588 全向雷达（UDP）拿 360° 威胁点；
- 用本地 mbtiles 矢量地图做「车头朝上（heading-up）」的战术导航图；
- 可选接入智能家居网关（HTTP/WS）显示房间/设备/场景（HOME 模式，骑行模式下已从画面移除）。

设计遵循 `AR riding design/spec/`（V2 规范，1920×1080、45° FOV、90 Hz），核心原则：安全第一（中央 640×360 净空区）、瞬时可读、默认低亮度、系统「存活」提示、无装饰。

设计规范铁律（见项目记忆 AR HUD V2 spec is law）：UI 必须严格照 `spec/` 走，不得自由发挥「现代流体」风格。

## 2. 硬件与平台

| 项目 | 值 / 型号 |
|---|---|
| SoC / 板卡 | Radxa Cubie A7Z，型号 QSM368ZP，8 核 ARM64 |
| GPU | Imagination IMG BXM（PowerVR 系）|
| OS | Ubuntu 22.04 Jammy（板上原生构建）/ 目标运行 glibc 2.31（Debian 11 bullseye 交叉 sysroot）|
| 显示输出 | AR 眼镜（USB-C DP Alt），X11 on lightdm，分辨率锁 1920×1080 逻辑=物理 |
| 渲染后端 | Slint **软件光栅（renderer-software）** —— A7Z 的 PowerVR GL 栈损坏（DRI2 authenticate 失败、无 zink），GL 路径会黑屏 |
| 头盔传感 | BLE 外设，GAP 名 `200helmet`（V2）/ `XR_HUD_ESP32`（遗留）|
| 全向雷达 | RK3588 生产端（VLP-16 LiDAR → RKNN PointPillars），经 UDP 或 BLE 中继送威胁帧 |
| 手套（多源原型）| `glove_L` / `glove_R`（FCM360 + CH342，见项目记忆）|
| 智能家居网关 | QSM368ZP 后端，FastAPI 绑 `0.0.0.0:8765`，BLE 广播名 `qsm368_home` |

关键 GPU/显示决策来自同源项目 `smart-home-slint` 的踩坑：A7Z 上必须走 CPU 软件光栅（`SLINT_BACKEND=winit-software`），并锁定所有 DPI 缩放为 1.0。

## 3. 软件架构与关键模块

整体是「多个后台数据源线程 → 单一 `mpsc::Sender<HudData>` 通道 → 主线程 Slint 事件循环里的 50 ms Timer 汇聚 → 设置 MainWindow 属性」的单向数据流。主线程始终保持单线程 + 非 async；所有 async（bluer/tokio/reqwest/ws）都在各自的 OS 线程里跑 current-thread 运行时。

- **`src/main.rs`**：入口。选择数据源（`AR_HELMET_SOCK` socket 优先 → `--demo` → `AR_BLE_MULTI` 原型 → 默认 BLE）；启动雷达 UDP、网关 client、ctl_bridge、wifi_provision（受 `AR_HUD_NO_BLE` 门控）。50 ms Timer 里 drain 通道取最新帧、算 `anim_t`、更新时钟（UTC+8）、每 tick 重建边框威胁辉光图（`border_glow`）、投影 mbtiles 地图、算最近临界威胁 banner。含 `border_glow`（把整条边框逐像素画成一张 1920×1080 RGBA 图，按威胁精确方位做指数角度衰减 + 向内羽化 + 距离配色 + CRITICAL 闪烁）、`nearest_per_sector`（12×30° 扇区）、`clock_label`（方位→钟点）。
- **`src/data.rs`**：`HudData` 数据模型（遗留 BLE 字段 + V2 字段并存）、`RadarThreat{bearing_deg,dist_m,closing_kmh}`、`TurnDirection` 枚举（L/R/S/U/SL/SR → 数字码给 Slint）。
- **`src/ble.rs`**：真实 BLE 数据源（port 自 Android `BleManager.kt`）。含 `run_socket`（从 `/run/ar-helmet.sock` 读 ar-glove 中继的 `\n` 结尾 KEY:value 帧，含雷达存活自检 3 s 超时）、`run`（bluer 扫描→连接→订阅 Notify + 500 ms 轮询兜底）、**`ParseState`**（行缓冲协议解析器，`pub(crate)` 供雷达 UDP 复用）、`RADAR:` 帧解析、`*HH` XOR 校验、u16 帧序号回绕比较。
- **`src/radar_udp.rs`**：UDP 全向雷达消费端（ar-network-spec/40 Mode A）。绑 udp/6691，每 3 s 向 `HOST:6692` 发 `AR-RADAR-SUB v1\n` 订阅，收 `RADAR:`/`RADAR_OK:` 报文喂同一 `ParseState`；1 s 无报文即 fail-render（`radar_ok=false`）。仅当 `AR_RADAR_UDP=1` 且 `AR_RADAR_HOST` 设置时启用。
- **`src/mbtiles_map.rs`**：MVT mbtiles 直读矢量地图渲染器（方案 A2）。从 SQLite mbtiles 按需取 3×3=9 块 tile → gzip/zlib 解压 → mvt-reader 解码 → 按图层（transportation/water/building/route）分类 → 等矩形局部投影 + heading-up 旋转 → Slint Path 命令串。`M_PER_PX=0.4`。含 `project_polyline`（把 GPS 航点投影成蓝色引导线）。
- **`src/projection.rs`**：Web Mercator 瓦片数学（tile 256px）、bearing（前向方位角）、haversine 距离、`move_along`（沿方位移动）。
- **`src/gps_sim.rs`**：`--demo` 用 GPS 模拟器，沿固定金井（厦门）7 点 polyline 以 1 m/s 行走，`WAYPOINTS` 为 planetiler 生成 mbtiles 里自动挑选的真实 ~770m 干道段。
- **`src/gateway_client.rs`**：智能家居网关 client。先 GET `/api/ar/snapshot` 早渲染，再 WS 连 `/api/ar/ws?token=…`，逐帧 `ArWsFrame` → `GatewayMsg`；错误指数退避到 10 s。
- **`src/ctl_bridge.rs`**：控制回传，把眼镜侧操作 POST 到 `/api/ar/control`，带 32 项重试环缓冲。
- **`src/gateway_data.rs`**：网关 JSON schema 的 Rust 镜像（`ArDevice/ArRoomTelemetry/ArScene/ArAlert/ArSnapshot/ArWsFrame`）、`LinkState`、`CtlCmd`。`#![allow(dead_code)]` 同时规避 rustc 1.95.0 交叉编译 ICE。
- **`src/wifi_provision.rs`**：BLE 配网/心跳旁路（Stage 4），一次性 30 s 扫 `qsm368_home` 广播作为存活指示，扫完即退出释放适配器。
- **`src/ctl_input.rs`**：控制输入桩，`CTL_AUTO_DEMO=1` 时每 6 s 注入一条控制命令（3 设备切换 : 1 场景激活）。
- **`src/ble_multi.rs`**：多源 BLE 订阅原型（scan-once→connect-N→subscribe-N→merge），`AR_BLE_MULTI=1` 启用，同时握 helmet + 双手套；不解析成 HudData，仅日志。
- **`src/demo.rs`**：合成数据源，10 Hz（100 ms tick），8 航点路线循环 + 4 个绕方位圆振荡的雷达威胁（覆盖 TRACKED/CLOSING/CRITICAL）。
- **UI（Slint）**：`ui/main.slint`（1920×1080 主窗，顶部状态条 + 边框威胁环 + 威胁 banner + 速度大字 + 车头朝上地图 + 转向提示卡）、`ui/theme.slint`（全部设计 token 照抄 spec）、`ui/components/*.slint`。

## 4. 关键文件清单

| 路径 | 作用 |
|---|---|
| `a7z_ar/ar-hud-slint/src/main.rs` | 入口、数据源选择、50ms Timer 汇聚、边框辉光图生成 |
| `a7z_ar/ar-hud-slint/src/data.rs` | HudData 模型、RadarThreat、TurnDirection |
| `a7z_ar/ar-hud-slint/src/ble.rs` | BLE/socket 数据源 + ParseState 协议解析 + RADAR 帧/校验 |
| `a7z_ar/ar-hud-slint/src/radar_udp.rs` | UDP 全向雷达消费端（Mode A 订阅/存活）|
| `a7z_ar/ar-hud-slint/src/mbtiles_map.rs` | MVT mbtiles 直读矢量地图 + heading-up 投影 |
| `a7z_ar/ar-hud-slint/src/projection.rs` | Web Mercator/bearing/haversine/move_along |
| `a7z_ar/ar-hud-slint/src/gps_sim.rs` | demo GPS 模拟器（金井 polyline，1 m/s）|
| `a7z_ar/ar-hud-slint/src/gateway_client.rs` | 智能家居网关 HTTP snapshot + WS 订阅 |
| `a7z_ar/ar-hud-slint/src/ctl_bridge.rs` | 控制回传 POST /api/ar/control + 重试环 |
| `a7z_ar/ar-hud-slint/src/gateway_data.rs` | 网关 JSON schema 镜像 + CtlCmd/LinkState |
| `a7z_ar/ar-hud-slint/src/wifi_provision.rs` | BLE 配网旁路（qsm368_home 30s 扫描）|
| `a7z_ar/ar-hud-slint/src/ctl_input.rs` | 控制输入 demo 桩（CTL_AUTO_DEMO）|
| `a7z_ar/ar-hud-slint/src/ble_multi.rs` | 多源 BLE 订阅原型（helmet+双手套 UUID）|
| `a7z_ar/ar-hud-slint/src/demo.rs` | 合成数据源（10Hz，威胁状态机）|
| `a7z_ar/ar-hud-slint/ui/main.slint` | 主窗布局（1920×1080）|
| `a7z_ar/ar-hud-slint/ui/theme.slint` | 设计 token（颜色/字号/间距/描边/动效）|
| `a7z_ar/ar-hud-slint/ui/components/omni-threat-ring.slint` | 边框威胁辉光渲染器（哑渲染）|
| `a7z_ar/ar-hud-slint/ui/components/heading-up-map.slint` | 车头朝上矢量地图 widget |
| `a7z_ar/ar-hud-slint/Cargo.toml` | 依赖 + release profile（thin LTO）|
| `a7z_ar/ar-hud-slint/build.rs` | slint-build 编译 UI（fluent 风格）|
| `a7z_ar/ar-hud-slint/.cargo/config.toml` | aarch64 交叉链接（bullseye sysroot + mold）|
| `a7z_ar/ar-hud-slint/systemd/ar-hud.service` | systemd 单元（X11 软光栅 + 环境变量）|
| `a7z_ar/ar-hud-slint/tools/deploy.sh` | 交叉二进制 + mbtiles 推板重启脚本 |
| `a7z_ar/ar-hud-slint/tools/gen_mbtiles.py` | 从 JSON 手工编码 MVT protobuf 生成 mbtiles |
| `a7z_ar/AR riding design/spec/*.md` | V2 设计规范（需求/行为/组件/token）|

## 5. 协议与数据格式

### 5.1 头盔 BLE / socket 协议（`ParseState`）
- GATT：Service UUID `4fafc201-1fb5-459e-8fcc-c5c9c331914b`，Characteristic UUID `beb5483e-36e1-4688-b7f5-ea07361b26a8`。
- 状态行：`KEY:value;KEY:value;...\n`。已解析键：`HR`（心率 int）、`SPD`（速度 int）、`DEST`、`TIME`、`DIST`、`LOC`、`TURN`（L/R/S/U/SL/SR）、`TDIST`、`LS`/`RS`（转向灯 1/0）、`RADAR_OK`（1/0）。
- 可选行尾 `*HH` XOR 校验（2 位十六进制，大小写皆可），XOR 覆盖 `*` 前所有字节；有校验但不匹配 → 整行丢弃；无 `*HH` → 原样通过。

### 5.2 雷达威胁帧（`RADAR:`）
- 线格式：`RADAR:<frame_id>,<bearing>,<dist>,<closing>[|<bearing>,<dist>,<closing>…]`
- `frame_id`：u16 序号，半区间回绕比较（`incoming - last ∈ 1..0x7FFF` 为「更新」，`0`=重复、`≥0x8000`=旧/乱序 → 丢弃）。
- `bearing_deg`：车头相对方位，`[0,360)`，0=正前、90=右、180=后、270=左；归一化 `rem_euclid(360)`。
- `dist_m`：距离（米）→ 状态：`≥90` TRACKED，`40..89` CLOSING，`<40` CRITICAL。
- `closing_kmh`：闭合速度，缺省 0（LiDAR 无多普勒）。
- 单个 threat 组解析失败会被容忍跳过（不会清空整环）；仅 header 表示零威胁帧。

### 5.3 UDP 全向雷达（ar-network-spec/40 Mode A）
- A7Z 监听/源端口 `6691`（`AR_RADAR_PORT`），RK3588 订阅端口 `6692`（`AR_RADAR_SUB_PORT`）。
- 订阅报文：`AR-RADAR-SUB v1\n`，每 3 s 从源端口 6691 发往 `HOST:6692`。
- 收 `\n` 结尾的 `RADAR:`/`RADAR_OK:` 报文，1 s 无报文即 fail-render。

### 5.4 智能家居网关（HTTP/WS，JSON）
- Base：`http://192.168.3.199:8765`（systemd 里 `GATEWAY_URL`；main.rs 注释举例 `192.168.3.199:8765`）。
- `GET /api/ar/snapshot`（Bearer token）→ `ArSnapshot{rooms,devices,scenes,securityMode,recentAlerts,asr,revision}`。
- `WS /api/ar/ws?token=…` → `ArWsFrame`（`{"kind":"hello|device_update|telemetry_brief|alert|asr|security_mode|scene_activated", …}`，camelCase 别名）。
- `POST /api/ar/control`：`{"op":"scene|device_toggle|device_value|security_mode|alert_ack", ...}`。
- Token 为空 = 无鉴权（loopback/LAN）。

### 5.5 多源 BLE UUID（ble_multi）
- 网络成员服务 UUID：`5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000`。
- helmet：service `4fafc201-…914b` / char `beb5483e-…26a8`。
- glove_L / glove_R：service `5c8e7a00-…0001` / char `5c8e7a00-…0002`。

### 5.6 mbtiles / MVT
- MBTiles 1.3（SQLite），TMS y 坐标（`y_tms = (1<<z)-1 - y_xyz`），Z14。
- 瓦片可 gzip（`1f 8b`）/ zlib（`78 9c/01/da/5e`）/ 裸 protobuf。
- 图层（OpenMapTiles/planetiler profile）：`transportation`（motorway/trunk/primary/secondary → 主干，其余次要，跳过 rail/transit）、`water`、`building`、`route`（自定义）。MVT extent 默认 4096。

## 6. 数据流与工作流程

1. `main()` 设置 tracing、创建 `MainWindow`、建 `mpsc::channel::<HudData>()`。
2. 按优先级启动数据源线程：`AR_HELMET_SOCK=1` → `ble::run_socket`（读 `/run/ar-helmet.sock`）；否则 `--demo` → `demo::run`；否则 `AR_BLE_MULTI=1` → demo + `ble_multi`；否则默认 `ble::run`（bluer 扫 `200helmet`）。
3. 可选：`radar_udp::spawn`（UDP 雷达）、`gateway_client::spawn` + `ctl_bridge::spawn` + `wifi_provision::spawn`（网关，受 `AR_HUD_NO_BLE` 门控）。
4. 各源线程解析成 `HudData` 帧 send 进通道。
5. 主线程 50 ms Timer：`try_recv` drain 取最新帧、算 `anim_t`、更新 UTC+8 时钟、`border_glow` 重建边框辉光图、mbtiles 投影地图 + route polyline、算 <40m 最近临界威胁 → banner，全部 set 进 `MainWindow` 属性。
6. Slint 事件循环在主线程渲染（软件光栅）到 X11 全屏窗口。

```mermaid
flowchart TD
  helmet["头盔 BLE 200helmet"] --> hub["ar-glove hub /run/ar-helmet.sock"]
  hub --> sock["ble::run_socket"]
  radar["RK3588 全向雷达 UDP"] --> udp["radar_udp (6691/6692)"]
  demo_src["demo::run 合成源"] --> chan
  sock --> chan["mpsc HudData 通道"]
  udp --> chan
  gw["智能家居网关 HTTP/WS 8765"] --> gwc["gateway_client"]
  chan --> timer["主线程 50ms Timer 汇聚"]
  gwc --> timer
  timer --> props["MainWindow 属性"]
  props --> slint["Slint 软件光栅 X11 全屏"]
  slint --> glasses["AR 眼镜 1920x1080"]
```

## 7. 关键技术与攻坚

- **A7Z PowerVR GL 栈损坏 → 黑屏**：根因 DRI2 authenticate 失败、无 zink，GL 路径在 AR 眼镜上黑屏/忙等（与 smart-home 同故障）。解决：启用 Cargo `renderer-software` 特性，systemd 里 `SLINT_BACKEND=winit-software` 走 CPU 光栅绕过 GL。
- **DPI 缩放乱掉**：解决：systemd 里锁 `SLINT_SCALE_FACTOR=1.0`、`WINIT_X11_SCALE_FACTOR=1.0`、`GDK_SCALE=1` 等，保证 1920×1080 逻辑=物理。
- **bike 模式黑屏（BLE 争用 hci0）**：根因 ar-hud 的 `wifi_provision` BLE 扫描会拉起 bluetoothd，触发 ar-glove（raw L2CAP 独占 hci0）的 Conflicts，撕掉 bike 模式。解决：`AR_HUD_NO_BLE=1` 门控跳过该扫描；`AR_HELMET_SOCK=1` 改从 ar-glove 的 Unix socket 读头盔遥测，ar-hud 自身不碰 BLE 栈。
- **雷达链路断了却显示「在线」**：根因 ar-ble-hub 雷达 L2CAP 断开时只是静默、不发 `RADAR_OK:0` 哨兵。解决：消费端自检存活——socket 路径 3 s 无 RADAR token、UDP 路径 1 s 无报文即 `mark_radar_offline()`（`radar_ok=false`），环 dim 到 0.3、banner 抑制防幻影威胁。
- **UDP 乱序/重复帧**：解决：`frame_id` u16 半区间回绕比较，只接受严格更新的帧。
- **线路噪声损坏帧污染 UI**：解决：`*HH` XOR 校验，校验失败整行丢弃，绝不半更新状态（有单测覆盖）。
- **威胁环画成一格格网格感**：根因早期用一排离散边缘 tile。解决：改为整条边框逐像素画成单张 RGBA 图（`GLOW_TAU=18°` 沿周指数衰减 + `GLOW_PFADE=14px` 向内羽化 + 距离配色 + `blink` 0.7s CRITICAL 闪烁），读作一条统一辉光、无缝无格。
- **rustc 1.95.0 交叉编译 ICE**：根因 `gateway_data` 模块 `check_mod_deathness` 切片越界。解决：模块顶 `#![allow(dead_code)]` 既消死代码告警又绕开 ICE（与 A7Z ar-hud cross-build 记忆一致）。
- **CJK 列对齐错乱**：根因 `format!("{:<6}")` 按字节计。解决：`truncate_cjk` 按字符（char）截断/补空格。
- **地图无 route 图层**：根因 mbtiles 无 `route` 图层，`f.route_d` 恒空。解决：现场把 `gps_sim::WAYPOINTS` 投影成 polyline 当蓝色引导线。
- **交叉编译不装 native 依赖**：bluer 用纯 Rust zbus（免 libdbus）、reqwest 用 rustls（免 OpenSSL）、rusqlite `bundled`（免 sysroot libsqlite3）。

## 8. 部署 / 运行 / 状态

**构建**：板上原生 `cargo build --release`（Ubuntu 22.04，装 rustc/cargo/libfontconfig/freetype/xkbcommon/input/udev/gbm）；或 x86 交叉 `cargo build --release --target aarch64-unknown-linux-gnu`（`.cargo/config.toml` 指向 `/opt/sysroot-bullseye-arm64` + mold 链接器，`build.jobs=12`）。release profile：`opt-level=3`、`lto="thin"`、`codegen-units=1`、`strip=true`。

**部署（`tools/deploy.sh`）**：目标板 `192.168.3.203`（用户/密码 `radxa/radxa`，sshpass+scp），推 `target/aarch64-.../release/ar-hud` → `/tmp/ar-hud-new`，推 `assets/map/jinjing.mbtiles`（planetiler 生成，OpenMapTiles schema，bbox `118.58,24.44,118.70,24.56`）→ `/tmp`，`install -m 755` 到 `/usr/local/bin/ar-hud`、`install -m 644` 到 `/usr/share/ar-hud/jinjing.mbtiles`，`systemctl restart ar-hud`。手动安装：`install -m 644 systemd/ar-hud.service /etc/systemd/system/`，`daemon-reload`，`enable --now`。

**systemd（`ar-hud.service`）**：`After/Requires=lightdm.service`，`WantedBy=graphical.target`，`User=root`，`Restart=on-failure`/`RestartSec=3`。关键环境变量：
- `DISPLAY=:0`、`XAUTHORITY=/var/run/lightdm/root/:0`
- `SLINT_BACKEND=winit-software`、`SLINT_SCALE_FACTOR=1.0`、`WINIT_X11_SCALE_FACTOR=1.0`、`GDK_SCALE=1` 等（锁缩放）
- `GATEWAY_URL=http://192.168.3.199:8765`（配 `EnvironmentFile=-/etc/ar-hud/env` 里的 `AR_TOKEN`，前导 `-` 使文件可选）
- `AR_HUD_NO_BLE=1`（禁 ar-hud 自己扫 BLE）、`AR_HELMET_SOCK=1`（从 `/run/ar-helmet.sock` 读头盔）
- `ExecStart=/usr/local/bin/ar-hud --demo`，`ExecStartPost=/usr/local/bin/ar-hud-fullscreen`（wmctrl/xdotool 把 winit 窗移到 DP-1 全屏，板上手装）。

**运行时数据文件**：`/usr/share/ar-hud/jinjing.mbtiles`（MVT 矢量地图，代码常量 `MBTILES_PATH`）、可选 `/usr/share/ar-hud/roads.json`（遗留 GeoJSON 降级）。

**冲突**：`ar-hud.service` 与 `smart-home.service` 都争 `/dev/dri/card0` DRM master，同一时刻只能跑一个（`systemctl stop smart-home; start ar-hud`）。

**日志**：`journalctl -u ar-hud -f` 或 `/var/log/ar-hud.log`。

**状态**：Rust+Slint V2 重写已上板运行，通过软件光栅在 X11/lightdm 全屏；`--demo` 合成源可离线验证所有威胁状态；真实链路（ar-glove socket 头盔遥测 + RK3588 UDP 雷达 + mbtiles 矢量地图）已打通。运行时可通过环境变量在 demo/socket/BLE/multi-BLE 之间切换。
