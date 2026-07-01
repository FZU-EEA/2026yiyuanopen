# 设备网络与协议规范 (ar-network-spec)

## 1. 概述

`ar-network-spec` 是 A7Z AR 头显（HMD）**整套设备网络的权威规范集**（single source of truth）。它把「A7Z 眼镜 + 智能头盔 + 双手手套 + 全向雷达 + 智能家居网关」这几个异构设备之间的 **WiFi 数据平面** 与 **BLE 平面（发现 / 遥测 / 输入 / 雷达）** 全部定义在一个目录里，一份文档覆盖每一台设备说的每一种协议。它本身**不是运行时代码**（除 `ref/` 下两份可部署的 RK3588 雷达外设参考实现外），而是约束 `ar-ble-hub`、`ar-hud-slint`、`smart-home-backend`、头盔固件、手套固件、雷达外设固件的**接口契约层**。

系统中的定位与角色：

- **所属平面**：横跨两个平面。BLE 平面负责「发现（discovery）+ 遥测（telemetry）+ 输入（input）+ 雷达（radar）」；WiFi 平面负责「家居数据（home data）」。
- **核心设计规则（plane split）**：BLE 管发现 / 遥测 / 输入 / 雷达；WiFi 管家居数据。网关（gateway）的 BLE 广播**只是成员信标**（membership beacon），永远不承载数据。
- **A7Z 的中心地位**：A7Z 是整个网络里**唯一的 BLE 中央（sole BLE central）**，也是显示终端。一个进程（`ar-ble-hub`）独占 `hci0`，所有 BLE 连接由它扇出。
- **模式仲裁**：戴头盔（BLE 在场）→ 骑行模式（Bike）；否则关联到固定家里 WiFi SSID（`AR_HOME_SSID`）→ 家居模式（Home）；带迟滞（hysteresis），防抖不黑屏。

规范阅读顺序（README 定义）：`中文报告.md`（中文综述）→ `00-network-architecture.md`（架构总图）→ `10-ble-connection-scheme.md`（连接方案）→ `20/21/22/23`（四份 BLE 协议）→ `30-wifi-gateway-api.md`（WiFi API）→ `40-radar-threat-frame.md`（雷达威胁帧）；`rk3588-radar-ble-spec.md` 是给 3588 同学的自包含交付文档。

---

## 2. 硬件与平台

### 2.1 设备清单（device inventory）

| 设备 | 硬件 | 角色 | WiFi IP | BLE GAP 名 | 所属平面 |
|------|------|------|---------|-----------|----------|
| **A7Z**（Radxa Cubie A7Z） | AIC8800D80 BT 5.4（USB）；IMG BXM GPU | BLE 中央 + 显示；跑 `ar-ble-hub`、`ar-hud.service`/`smart-home.service` | `192.168.3.203`（wlan0，DHCP） | 中央，别名 `OPTIC HUD` | BLE 中央（全部）+ WiFi 客户端 |
| **qsm368 网关** | QSM368ZP-WF，RK3568；RTL8821CS WiFi/BT（UART BT 4.1） | 智能家居后端（`smart-home-backend`，FastAPI `:8765`）；BLE 成员信标 | `192.168.3.199` | `qsm368_home` | WiFi 服务端 + BLE 信标 |
| **头盔** | ESP32 + 传感器/GPS/雷达 | 骑行遥测源（GATT server） | 无 | `200helmet`（兼容旧名 `XR_HUD_ESP32`） | BLE 外设（遥测） |
| **手套 左/右** | Quectel **FCM360W**（Eswin ECR6600F，WiFi6+BLE5）+ ADS1115×? + MPU6500；早期规范写 ESP32-S3 | 控制输入（GATT server） | 无 | `glove_L` / `glove_R` | BLE 外设（输入） |
| **全向雷达** | RK3588 + Velodyne **VLP-16** LiDAR | 全向威胁源（BLE 外设，或 WiFi UDP） | 视部署 | `ar_radar` | BLE 外设（雷达）/ WiFi UDP |

> 头盔、手套、雷达 BLE 端**没有 IP**，从不接 WiFi。网关数据只走 WiFi；其 BT 4.1 射频太弱，蓝牙只做成员信标。

### 2.2 A7Z 蓝牙控制器实测能力

A7Z USB BT = **AICSemi AIC8800D80，BT 5.4**。板上 HCI 直接探测（`AR_linux_a7z/tools/bt_capacity_probe.py`）：

| 指标 | 值 |
|------|-----|
| LE ACL 数据缓冲 | **14** |
| LE 白名单槽位 | **14** |
| 角色 | central + peripheral，支持「边扫描边维持多连接」（dual-role, concurrent scan+connect） |
| 并发上限 | 按 **~14 路并发 LE 连接** 配置 |
| 当前负载 | 头盔 + 2 手套 = 3 路（加雷达 = 4 路），余量充足 |

### 2.3 FCM360W 手套引脚表（实现级）

| 信号 | FCM360W 引脚 | 板边接口 | 挂载 |
|------|-------------|---------|------|
| I2C SCL | `GPIO02_I2C_SCL` | `J2-9` | ADS1115（`0x48`，ADDR=GND）+ MPU6500（`0x68`，AD0=GND） |
| I2C SDA | `GPIO03_I2C_SDA` | `J2-8` | 同上 |
| IMU INT | `GPIO16` | — | 可选（轮询模式可不接） |
| 板载 ADC | `GPIO14_ADC4`（`misc.ADC0`） | `J1-10` | flex[4]（预留，当前空置） |
| 命令上行桥 | UART2 TX `GPIO13`（`J2-5`） | → UART0 RX `GPIO5`（`J1-2`） | QPY 发 `ble ...` 命令给 CLI |
| 事件下行桥 | UART0 TX `GPIO6`（`J1-3`） | → UART2 RX `GPIO17`（`J2-4`） | CLI 事件回流 QPY |

- flex 通道分配（`bend[]`）：`bend[0]` 拇指 = ADS1115 `AIN0`（板载已焊，实测 1740 mV）；`bend[1..3]` 食/中/无名 = `AIN1..3`（待接）；`bend[4]` 小指 = 板载 ADC（GPIO14/J1-10，待接）。
- IMU 实为 **MPU6500**（`WHO_AM_I=0x70`，非 MPU6050 的 0x68），寄存器兼容；平放 Z≈1020 mg。
- UART 桥两端均 **115200 8N1**（CLI 控制台固定波特率）。
- FCM360W 可用 GPIO 集：`6–10, 12–16, 19`；`GPIO20–25` 不可用（`Pin()` 直接崩溃）。

### 2.4 关键网络地址 / 端口

| 项 | 值 |
|------|-----|
| A7Z IP | `192.168.3.203`（wlan0） |
| 网关 IP:端口 | `192.168.3.199:8765`（`0.0.0.0` 绑定） |
| A7Z 雷达 UDP 监听 / SUB 源端口 | `udp/6691`（`AR_RADAR_PORT`） |
| RK3588 雷达订阅监听端口 | `udp/6692`（`AR_RADAR_SUB_PORT`） |
| 网关 LiDAR 入口 | `udp/6699`（VLP-16 广播，网关本地） |
| 家里 WiFi SSID | 固定，配置为 `AR_HOME_SSID` |

---

## 3. 软件架构与关键模块

本目录以文档为主，逐文件说明：

| 文件 | 职责 | 关键逻辑 |
|------|------|----------|
| `README.md` | 目录导航 + Quick reference | 定义阅读顺序、设备清单、成员 UUID、模式规则 |
| `中文报告.md` | 中文综述 | 双平面架构、协议、模式仲裁、健壮性、硬件实测、实现状态 |
| `00-network-architecture.md` | 架构总图（EN） | 设备清单、两平面、身份/寻址注册表（§3）、端到端数据流、已知约束 |
| `10-ble-connection-scheme.md` | BLE 多连接方案 v2 | scan-once→connect-N→subscribe-N、输入/模式/数据三平面解耦、容量预算、模式状态机（§9） |
| `20-ble-helmet-protocol.md` | 头盔遥测 GATT | `KEY:value;…\n` 行协议、必填/推荐/导航/雷达键、5 Hz 节奏、`*HH` 校验、测试夹具 |
| `21-ble-glove-protocol.md` | 控制手套 GATT | 28 字节 `SOF/LEN/CRC8/EOF` 信封、24 字节负载表、手势枚举、haptic 回传、校准 |
| `22-glove-fcm360w-implementation.md` | 手套 FCM360W 实现规范 | 传感器采集（ADS1115/板载ADC/MPU6500）、CLI-BLE UART 桥、与 §21 偏差清单、hub 配合改动 |
| `23-ble-radar-protocol.md` | 雷达 BLE GATT | `ar_radar` 外设、Notify `…0006` 承载 `RADAR:` 行、MTU 分片、中央/外设两侧行为 |
| `30-wifi-gateway-api.md` | WiFi 网关 API | `/api/ar/snapshot`、`/api/ar/ws`、`/api/ar/control`、Bearer token、slim schema |
| `40-radar-threat-frame.md` | 雷达威胁帧（bearing 模型） | 网关算最近-每方位、UDP 单播到 A7Z、VLP-16 解码、RK3588 发送契约（§7） |
| `rk3588-radar-ble-spec.md` | 3588 交付文档（自包含） | checklist、GATT/广播、帧格式、VLP-16 生产逻辑、常见坑、验收标准 |
| `ref/ar_radar_ble_min.py` | 极简冒烟版外设 | 无 LiDAR，推绕圈假威胁 + 心跳，验证 BLE 链路 |
| `ref/ar_radar_ble_peripheral.py` | 全功能雷达外设参考实现 | numpy VLP-16 解码 + GATT Notify + 分片 + 校验 |

### 3.1 消费端软件组件（各平面落点）

| 组件 | 仓库 | 平面 |
|------|------|------|
| `ar-ble-hub` | `ar-ble-hub/` | BLE 中央：discovery+filter、手套输入→uinput、头盔遥测、模式仲裁（`mode.rs`/`registry.rs`/`home.rs`） |
| `ar-hud` | `ar-hud-slint/` | 骑行 UI；`ble.rs`（单源头盔）、`ble_multi.rs`（多源原型）、`gateway_client.rs`（WiFi）、`radar_udp.rs` |
| `smart-home` UI | `smart_home_slint_a7z/` | 家居 UI，WiFi 客户端 |
| backend | `smart-home-backend/` | 网关 FastAPI；`/api/ar/*`；BLE 成员信标（`tools/ar-provision-bringup.sh`） |
| `ar-mode-switcher` | `ar-mode-switcher/` | v1（已被 `ar-ble-hub` 取代）：单源模式切换 |

### 3.2 v1 → v2 连接方案演进

v1（`ar-mode-switcher`，Phase C）是**单源、模式互斥**：`Conflicts=` 让 `ar-hud.service` 与 `smart-home.service` 二选一；适配器像接力棒传递（`scanner.rs:73` 起服务前先丢弃发现流；`wifi_provision.rs` 一次性扫描后退出线程释放适配器给 `ble.rs`）；每 3 s 重跑一次 `discover_devices` 主动扫描。该模型无法承载常驻输入层，且「持多连接 + 每 3 s 主动扫描」抢射频时隙。

v2（`ar-ble-hub`）修正：**一个进程独占 hci0**，连接模型改为 **scan-once → connect-N → subscribe-N**，掉线靠 disconnect 事件补连（不再周期主动重扫）；三平面解耦（输入常驻 / 模式仲裁 / 数据走 WiFi）。

---

## 4. 关键文件清单

| 路径 | 作用 |
|------|------|
| `a7z_ar/ar-network-spec/README.md` | 目录导航、阅读顺序、Quick reference |
| `a7z_ar/ar-network-spec/中文报告.md` | 中文综合报告（方案 + 实现状态 + 待办） |
| `a7z_ar/ar-network-spec/00-network-architecture.md` | 网络架构总图 + 身份/寻址注册表 |
| `a7z_ar/ar-network-spec/10-ble-connection-scheme.md` | BLE 多设备连接方案 v2 + 模式状态机 |
| `a7z_ar/ar-network-spec/20-ble-helmet-protocol.md` | 头盔 `200helmet` 遥测 GATT 协议 |
| `a7z_ar/ar-network-spec/21-ble-glove-protocol.md` | 控制手套 `glove_L/R` GATT 协议 |
| `a7z_ar/ar-network-spec/22-glove-fcm360w-implementation.md` | 手套 FCM360W 主控实现规范与偏差 |
| `a7z_ar/ar-network-spec/23-ble-radar-protocol.md` | 全向雷达 BLE GATT 协议 |
| `a7z_ar/ar-network-spec/23-ble-radar-protocol.中文.md` | 上文中文版 |
| `a7z_ar/ar-network-spec/30-wifi-gateway-api.md` | 智能家居网关 HTTP/WS API |
| `a7z_ar/ar-network-spec/40-radar-threat-frame.md` | 雷达威胁帧 bearing 模型 + RK3588 发送契约 |
| `a7z_ar/ar-network-spec/40-radar-threat-frame.中文.md` | 上文中文版 |
| `a7z_ar/ar-network-spec/rk3588-radar-ble-spec.md` | RK3588 雷达 BLE 发送自包含交付规范 |
| `a7z_ar/ar-network-spec/ref/ar_radar_ble_min.py` | 极简冒烟外设（验证 BLE 链路） |
| `a7z_ar/ar-network-spec/ref/ar_radar_ble_peripheral.py` | 全功能 VLP-16 雷达 BLE 外设参考实现 |

---

## 5. 协议与数据格式

### 5.1 身份与寻址注册表（single source of truth）

**BLE GAP 名**（大小写敏感、无 MAC 后缀，名字即角色锚）：`200helmet`（兼容 `XR_HUD_ESP32`）、`glove_L`、`glove_R`、`qsm368_home`、`ar_radar`。

**BLE service / characteristic UUID：**

| UUID | 含义 |
|------|------|
| `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` | 网络成员标记（全设备广播，种子 discovery filter） |
| `4fafc201-1fb5-459e-8fcc-c5c9c331914b` | 头盔遥测 **服务** |
| `beb5483e-36e1-4688-b7f5-ea07361b26a8` | 头盔遥测 **特征**（Notify + Read） |
| `5c8e7a00-…-3b3a0001` | 手套 **服务** |
| `5c8e7a00-…-3b3a0002` | 手套 **输入** 特征（Notify） |
| `5c8e7a00-…-3b3a0003` | 手套 **状态** 特征（Notify） |
| `5c8e7a00-…-3b3a0004` | 手套 **控制/haptic** 特征（Write） |
| `5c8e7a00-…-3b3a0005` | 雷达 **服务** |
| `5c8e7a00-…-3b3a0006` | 雷达 **威胁行** 特征（Notify）——承载 `RADAR:`/`RADAR_OK:` 行 |
| `5c8e7a00-…-3b3a0008` | 雷达 **控制** 特征（Write，可选/未来） |

### 5.2 头盔遥测行协议（`20-ble-helmet-protocol.md`）

- 广播 GAP 名 `200helmet`，GATT 外设，一主服务一 Notify 特征；ADV 需带成员 UUID + 遥测服务 UUID。
- 帧 = UTF-8 ASCII，`KEY:value;KEY:value;...\n`，每行一个 Notify 包，≤180 字节（默认 ATT_MTU=185），键顺序无关，未知键忽略，缺键沿用旧值。
- 连接间隔 30–60 ms；ATT_MTU 默认 185；无配对（Just Works）。

必填键：`HR`(bpm)、`SPD`(km/h 整数，向后兼容)、`SPD_KMH`(float，优先)、`HDG`(0–360 真北)、`LAT`/`LON`(WGS84)、`SAT`(卫星数，≥4 自动置 GPS:1)、`BAT`(0–100)。
推荐键：`DUR`(秒)、`BT`/`ANT`/`GPS`/`RADAR_OK`(0/1)、`BRG`(HDG 别名)。
导航键（仅有 turn-by-turn 时）：`DEST`/`TIME`/`DIST`/`LOC`/`TURN`(`L`/`R`/`S`/`U`/`SL`/`SR`/`-`)/`TDIST`/`LS`/`RS`。

后向雷达（lane 模型，头盔加装雷达时）：
```
RADAR:<frame_id>,<lane>,<dist_m>,<closing_kmh>[|...]\n
lane := L1|L2|L3 (1=左, 2=中, 3=右后车道); dist_m 0–200(>200 丢); closing_kmh 有符号,正=接近
```
每帧最多 3 threats。可选行尾 `*HH` NMEA 式 XOR 校验（`*` 前整行字节异或，2 位 hex），有 `*` 才校验、不过丢行；无 `*` 照收（向后兼容）。可选 `SRC:200helmet` 键做日志归属。

节奏：状态快照 5 Hz（200 ms）；`LAT;LON` 5 Hz 交织；`RADAR:` 活动威胁时 10 Hz；导航 1 Hz 或变更时。总空口 <25 kbps。

### 5.3 控制手套帧协议（`21-ble-glove-protocol.md`）

**传输信封**（每个 Notify 一帧，自校验）：
```
SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)
```
- `LEN` = `24`（基础）或 `36`（raw-IMU 变体）；线上 = 28 或 40 字节。
- `CRC8` = CRC-8/SMBUS（poly `0x07`，init `0x00`，MSB-first），over `LEN ‖ payload`。
- 校验不过（SOF/LEN/CRC/EOF 任一）整帧丢弃。

**24 字节负载字段表**（相对 `payload[0]`，小端）：

| Off | Size | 字段 | 类型 | 编码 |
|----:|-----:|------|------|------|
| 0 | 1 | `hdr` | u8 | bit7–4=proto 版本(`0x1`)；bit0=手(0=L,1=R) |
| 1 | 1 | `seq` | u8 | 每帧计数，255→0 回绕，消费端查丢包 |
| 2 | 1 | `gesture` | u8 | 离散手势枚举 |
| 3 | 1 | `flags` | u8 | 状态位 |
| 4 | 2 | `bend[0]` 拇指 | u16 | 校准后 flex `0..1000`（0=伸直，1000=全屈） |
| 6/8/10/12 | 2×4 | `bend[1..4]` 食/中/无名/小 | u16 | 同上 |
| 14 | 2 | `quat_w` | i16 | 单位四元数 q15（`value/32767`） |
| 16/18/20 | 2×3 | `quat_x/y/z` | i16 | q15 |
| 22 | 2 | `aux` | i16 | 默认=自上帧线性加速度峰值(mg)，tap 检测 |

raw-IMU 变体（`LEN=36`，Control cmd `0x07` 开启）在 `aux` 后追加：`acc_x/y/z`(i16 mg)、`gyr_x/y/z`(i16, 0.01°/s)。

**gesture 枚举**：0 `NONE`、1 `OPEN`、2 `FIST`、3 `POINT`、4 `PINCH`（主选择/点击）、5 `VICTORY`、6 `THUMBS_UP`、7 `OK`、8 `GRAB`、9 `RELEASE`、10 `TAP`、255 `UNKNOWN`。
**flags 位**：0 `IMU_OK`、1 `CALIBRATED`、2 `CHARGING`、3 `LOW_BATT`(<15%)、4 `GESTURE_STABLE`、5 `BUTTON`。

**状态帧**（Status 特征，1 Hz，8 字节）：`battery_pct`(u8)、`flags`(u8)、`temp_c`(i8，0x80=n/a)、`fw_ver`(u8)、`uptime_s`(u16)、`rate_hz`(u8)、`hand`(u8)。

**控制/haptic 命令**（中央→手套，Write Without Response，byte0=命令）：`0x01 HAPTIC`(intensity:u8,dur_ms:u16,pattern:u8)、`0x02 CALIB_BEND_START`、`0x03 CAPTURE_OPEN`、`0x04 CAPTURE_FIST`、`0x05 ZERO_IMU`、`0x06 SET_RATE`(hz:u8, 20–100)、`0x07 SET_RAW_IMU`(on:u8)、`0x08 SLEEP`、`0x09 WAKE`。

连接间隔 15–30 ms（比头盔更紧，输入延迟敏感），slave latency 0，supervision 2–4 s；Input 50 Hz 默认，Status 1 Hz。四元数 Hamilton 约定 w-first，6 轴 IMU yaw 会漂需 `ZERO_IMU`。

### 5.4 FCM360W 手套实现偏差（`22`）

固件用 CLI GATT Server 路径（QPY 的 `addOrClearService` 是固件级死缺陷，官方 EOL）。QPY ↔ CLI 走两根飞线 UART 桥。GATT 布局写死为 16-bit UUID：

| 角色 | UUID | Handle（实测） | §21 对应 |
|------|------|---------------:|----------|
| Primary service | `0x180B` | 14 | `…0001` |
| Control（A7Z→手套） | `0x2A2D` | 16 | Control `…0004` |
| Input frame（notify） | `0x2A2F` | 19 | Input `…0002` |
| Status（读写） | `0x2A2E` | 22 | Status `…0003`（无 Notify，降级为 Read） |

关键偏差：① UUID 固定 16-bit；② 广播**无法携带 membership UUID**（只有 Flags + 设备名）→ hub 必须为手套加**按名过滤例外**；③ notify 载荷 = **hex-ASCII 编码**（CLI 命令行不能带二进制），56/80 字符，hub 先 `unhexlify` 再走 §21 信封校验；④ 端上无 `math` 模块，**恒发 raw-IMU 变体（LEN=36）**，四元数填单位占位 `(32767,0,0,0)`，姿态由 A7Z 跑 Madgwick 融合；⑤ Status 改 Read-on-demand。上电序列（UART2 发）：`echoclose` → `ble_switch_mode ecr_ble_cmd` → `ble init 0` → `ble set_dev_name glove_L`（仅首刷）→ `ble start_adv 1 0x30 0x30 7`。推流命令 `ble notify <conn> 19 <80-hex>\r\n`（≈98 字节 @115200 ≈8.5 ms/帧，理论上限 ~117 帧/s）。速率：设计 50 Hz，验收底线 25 Hz。

### 5.5 雷达威胁帧（bearing 模型，`40` / `23`）

```
RADAR:<frame_id>,<bearing_deg>,<dist_m>,<closing_kmh>[|<bearing_deg>,<dist_m>,<closing_kmh> …]\n
RADAR_OK:<0|1>\n
```
- `frame_id`：u16 十进制，0–65535 回绕，**每发一行 `RADAR:` 必须 +1**（A7Z 按序丢旧帧）。
- `bearing_deg`：**相对车头**，`0`=正前，顺时针（`90`=右、`180`=正后、`270`=左），`[0,360)`。
- `dist_m`：该方位最近目标（米）。`closing_kmh`：可选，正=接近，不算填 `0`（VLP-16 无多普勒）。
- 一行最多 **12** threats（每 30° 一扇），稀疏（只列非空扇）。可选 `*HH` XOR 校验，present-but-invalid 丢整行。
- 颜色带（消费端渲染）：<40 m 红、40–89 m 琥珀、≥90 m 绿。

**BLE 传输（23）**：外设 `ar_radar`，Notify 特征 `…0006` 承载全部行；连上后协商 ATT MTU（AIC8800D80 ≥247），一行超单 Notify 时按 `\n` 拆多包（无需分片头，`\n` 是唯一边界）；节奏 `RADAR:` 10 Hz、`RADAR_OK:` ≥2 Hz。

**WiFi UDP 传输（40）**：网关绑 6699 解 VLP-16 → 算最近-每方位 → **单播** `udp://192.168.3.203:6691`（`AR_RADAR_PORT`）。两种发现模式：Mode A（推荐，DHCP-proof）——RK3588 绑 `udp/6692` 收 A7Z 每 3 s 发的 `AR-RADAR-SUB v1\n`（源端口 6691），学到地址后回流，10 s 无续订丢订阅；Mode B（静态推送）——配死 `192.168.3.203:6691` 无条件发。A7Z 侧 1 s 无任何数据报即 fail-render。可选紧凑二进制帧：`u16 frame_id | u8 flags | u8 count | count×{u8 bearing_half(deg/2) ; u16 dist_cm ; i8 closing_kmh}`（≈4+4×count 字节）。

### 5.6 VLP-16 解码（生产逻辑）

VLP-16 UDP 包 **1206 字节**，头 `0xFF 0xEE`；12 个 block，每 block = `flag(u16)+az(u16)+32 通道×(dist(u16)+refl(u8))`，末尾 `ts(u32)+factory(u2)`；32 通道 = 2 firing × 16 线。
- 方位角 `az_度 = az/100.0`（0.01° 单位），第 2 firing 用插值半角 `az+Δaz/2`。
- 距离 `dist_米 = dist × 0.002`（2 mm 单位）。
- 俯仰角固定 `OMEGA = [-15,1,-13,3,-11,5,-9,7,-7,9,-5,11,-3,13,-1,15]°`；高度 `z = dist_米 × sin(OMEGA)`。
- 过滤：地面 `z < ZMIN`（默认 -1.0 m）、近身 `r < 0.5 m`、超距 `r > 200 m`。
- 转车头系 `bearing = (az_度 − az0) mod 360`，`az0` = LiDAR 前向安装方位（必须标定，台架朝前=0）。
- 分 12 扇取最近 `扇号 = floor((bearing+15)/30) mod 12`（扇 0 居中于 0°，与消费端 `((bearing+15)/30)%12` 一致），每扇留最小 dist。
- 整圈判定：本包首方位 < 上一包首方位 − 180 视为一圈结束，发一行。

### 5.7 WiFi 网关 API（`30`）

**鉴权**：Bearer-token 中间件 `ar_token_gate`。回环（`127.0.0.1`）豁免；LAN 请求需 `Authorization: Bearer <token>`；WS 端点用 `?token=` query（FastAPI WS 绕过 HTTP 中间件）。token 由 `secrets.token_urlsafe(24)` 生成到 `/etc/smart-home-backend.env`（chmod 600），客户端读 `/etc/ar-hud/env`（或 `/etc/smart-home-client/env`）。

**端点**：`GET /api/ar/snapshot`（开机全量，slim ~2.5 KB vs `/api/state` ~7.9 KB）；`WS /api/ar/ws?token=…`（实时流，服务端 `store.subscribe(forward)` 投影 slim 帧，非 AR 帧服务端丢弃）；`POST /api/ar/control`（`ArControlRequest`）。

**Schema**（Pydantic，`smart_home_backend/models.py` "Phase 9"）：`ArSnapshot`(rooms/devices/scenes/recent_alerts/security_mode/asr/revision)、`ArDevice`(id/name/room/type/on/value/reachable)、`ArRoomTelemetry`(room/temp_c/humidity/pm25)、`ArScene`、`ArAlert`(severity info/warn/critical)、`ArControlRequest`。WS tagged union `ArWsFrame`（`#[serde(tag="kind", rename_all="snake_case")]`）：`snapshot`/`device_update`/`room_telemetry`/`scene`/`alert`/`security_mode`/`asr`。控制命令 `CtlCmd`：`Scene`(id)、`DeviceToggle`(id)、`DeviceValue`(id,value f64)、`SecurityMode`(mode)、`AlertAck`。闭环 <1 s：control → mutate store → broadcast → `device_update` 回显。

**客户端架构**（`gateway_client.rs`）：专用线程 + current-thread tokio；`reqwest` 开机拉 snapshot；`tokio-tungstenite::connect_async` 持 WS，断线指数退避 ≤10 s；`ctl_bridge.rs` POST control 带 32 深度离线重试环。以 `GATEWAY_URL` 是否设置为门（未设则纯骑行 HUD，WiFi 层严格附加）。

---

## 6. 数据流与工作流程

四条端到端数据流：

1. **骑行遥测**：`200helmet` IMU/GPS/雷达 → GATT Notify（`KEY:value` 行 + 可选 `*HH`）→ A7Z `ar-ble-hub` → ar-hud UI（速度/朝向地图/雷达条）。单向，眼镜从不写头盔。
2. **手套输入**：`glove_L/R` 5 弯曲 + IMU → 28 字节信封 Notify → `ar-ble-hub` 解析校验 → InputEvent → `/dev/uinput` → 当前 UI。haptic 确认经控制特征回传。
3. **家居控制**：网关传感器/设备 → 后端 store → `WS /api/ar/ws`（slim 投影帧，走 WiFi）→ A7Z 家居 UI。用户动作 → `POST /api/ar/control` → 后端 → broadcast → WS 回显（闭环）。
4. **全向雷达**：VLP-16 → RK3588 解码 → 每 30° 取最近 → BLE Notify（`…0006`）或 WiFi UDP 单播 → A7Z 中央/监听 → 转发 `/run/ar-helmet.sock` → ar-hud `ParseState` `RADAR` 分支 → `OmniThreatRingV2` 全向告警环。

**模式仲裁**（`ar-ble-hub/src/mode.rs`，带迟滞）：

| 规则 | 计时 |
|------|------|
| 头盔在场 → Bike（快进） | 连接事件即触发，≤ 一个 tick |
| 头盔丢失 → 维持 Bike | `HELMET_LOST_GRACE = 15 s`（吸收 RF 闪烁/短暂摘戴） |
| 家里 WiFi 关联 → Home（且头盔已离场） | `HOME_CONFIRM = 10 s`（防路过蹭网） |
| 两者皆无 | **保持上一模式**，骑行中绝不黑屏 |
| 手套 `Victory` 手势 | 黏性手动切换，头盔边沿自动解锁；`MANUAL_COOLDOWN = 2 s` |

```mermaid
flowchart TD
    subgraph BLE["BLE 平面 (ar-ble-hub 独占 hci0)"]
        GL["glove_L"] -->|"28B 信封 Notify"| HUB["ar-ble-hub"]
        GR["glove_R"] -->|"28B 信封 Notify"| HUB
        HM["200helmet"] -->|"KEY:value 行 Notify"| HUB
        RD["ar_radar (RK3588+VLP-16)"] -->|"RADAR: 行 Notify …0006"| HUB
        GW["qsm368_home 信标"] -.->|"成员 UUID 广播"| HUB
    end
    HUB -->|"融合 InputEvent"| UINPUT["/dev/uinput"]
    HUB -->|"遥测/雷达行"| SOCK["/run/ar-helmet.sock"]
    HUB -->|"模式仲裁 systemctl"| MODE{"戴盔?"}
    MODE -->|"是"| BIKE["ar-hud.service (骑行)"]
    MODE -->|"否 + 家里 WiFi"| HOME["smart-home.service (家居)"]
    UINPUT --> BIKE
    UINPUT --> HOME
    SOCK --> BIKE
    subgraph WiFi["WiFi 平面 (数据)"]
        BACKEND["网关 FastAPI 192.168.3.199:8765"]
    end
    HOME <-->|"snapshot/ws/control (Bearer)"| BACKEND
```

---

## 7. 关键技术与攻坚

1. **v1 适配器接力争用 → v2 hub 独占 hci0**
   - 问题：Phase C 单源模型用 `Conflicts=` 二选一，适配器像接力棒传递，且每 3 s 主动重扫抢射频，无法承载常驻输入层。
   - 根因：多进程争 BlueZ 适配器 + 持多连接时主动扫描抢时隙。
   - 解决：`ar-ble-hub` 一个进程独占 hci0，UI 不写任何 BLE（经 uinput + 本地 socket 取数据）；连接模型改 scan-once→connect-N→subscribe-N，掉线靠 disconnect 事件补连。

2. **网关 BLE 射频太弱 → 家居检测改用 WiFi SSID**
   - 问题：A7Z 无法可靠隔空看到 `qsm368_home`。
   - 根因：RK3568 UART BT 4.1 射频弱。
   - 解决：家居检测键在**固定家里 WiFi SSID**（`AR_HOME_SSID`），BLE 信标只承载成员 UUID 做 discovery-filter 成员身份。

3. **拥挤 RF 混测串扰 → 固定身份 + 过滤发现 + 自校验帧**
   - 问题：一屋子 BLE 设备同开，发现噪声 + 帧混淆。
   - 解决：① 全设备广播成员 UUID `…0000`，hub 用 BlueZ discovery filter（transport=LE，种子 `{membership, helmet-svc, glove-svc}`）在控制器层滤掉外来广播；② 手套 `SOF/LEN/CRC8/EOF` 信封 + 头盔 `*HH` 校验让误路由/截断/字节序错帧被拒收（belt-and-suspenders，挡软件故障非空口损坏）；`AR_BLE_NOFILTER=1` 可关过滤调试。

4. **门口/院子模式抖动、骑行中信号全无黑屏 → 迟滞状态机**
   - 问题：朴素 presence 切换在过渡区抖动、双信号丢失黑屏。
   - 解决：两可靠信号（头盔在场 = BLE、在家 = 固定 WiFi SSID）+ 15 s 宽限 + 10 s 确认 + 「两者皆无保持上一模式」；头盔在家充电误判用 `Victory` 手势掰回。

5. **FCM360W QPY BLE 死缺陷 → CLI GATT Server + UART 桥**
   - 问题：QPY `addOrClearService` 固件级死缺陷、官方 EOL；QPY 无 `math` 模块、`I2C.read()` 必须 `stopBit=1`（否则恒返回 -1）。
   - 解决：BLE 走 CLI 固件 GATT Server 命令集，QPY↔CLI 两根飞线 UART 桥（115200）；帧 hex-ASCII 编码过 CLI；姿态融合下沉到 A7Z（恒发 raw-IMU 变体）；hub 加按名过滤例外（广播无法带 membership UUID）。
   - 冲突坑：CH342 A 口与「命令上行」飞线（UART0 RX）打架，调试拔线、部署插线（建议做跳线帽）。

6. **50 Hz 帧预算无冗余（FCM360W）**
   - 问题：主循环 20 ms 预算里 ADS1115 四通道全读 ~10–12 ms、UART2 发送 8.5 ms，理论刚好够 50 Hz 无余量。
   - 解决：ADS1115 **每帧只读 2 通道 round-robin**（单指 25 Hz，机械带宽 <10 Hz 够用）；采样/发送 `_thread` 双线程重叠、队列深 2 满则丢旧帧；撑不住则 `SET_RATE` 降 25 Hz（验收底线）。

7. **A7Z WiFi-only 收不到 VLP-16 有线 UDP 广播 → 网关单播/BLE 被连**
   - 问题：AP 一般不把有线段 UDP 广播转发给无线客户端。
   - 解决：网关/3588 端解码 VLP-16 缩成 per-bearing 最近，**单播** UDP 过桥（广播不过，单播过），或走 BLE 被 A7Z 连（无 WiFi 依赖，liveness 免费）。

8. **RK3588 雷达外设 BlueZ 慢广播/connectable 默认关 → A7Z 裸 L2CAP 连不上（2026-06-21 头号坑）**
   - 问题：BlueZ 默认广播间隔 ~1.28 s 且 connectable 默认关；A7Z AIC8800 裸 L2CAP 连接期扫描在 300+ 设备拥挤 RF 里抓不到慢广播 → `LE Create Connection` 超时（HCI `Unknown Connection Identifier 0x02`，偶 `0x3e`）。
   - 解决：起广播前 `btmgmt -i hci0 connectable on` + 把广播间隔设快（~60 ms）`echo 96 > /sys/kernel/debug/bluetooth/hci0/adv_{min,max}_interval`（debugfs 重启丢，放 systemd `ExecStartPre`）。设快后裸连一次成功、稳定流（frames=256+）。头盔/手套天生广播快所以一直能连。

9. **Legacy LE 广播 31 字节放不下两个 128-bit UUID + 名字 → 极简版只广播名字**
   - 问题：两个 128-bit UUID(32 B) + 名字溢出 31 字节（"Advertising data too long"）。
   - 解决：`ar_radar_ble_min.py` 只广播 GAP 名（`includes=NONE`），成员/服务 UUID 连接后经 GATT 发现；并给 `RadarAdvert` 加读写 `TxPower` 属性满足 BlueZ ≥5.66 注册探测。

10. **Windows 调试机 FCM360W 双坑**（A7Z/BlueZ 不受影响）
    - 连接前 `await BleakClient(addr).unpair()` + `winrt=dict(use_cached_services=False)`，否则撞「残留配对记录 300 ms 断链 + GATT 缓存」。

---

## 8. 部署 / 运行 / 状态

### 8.1 systemd / 进程布局

| 进程 | 独占 | 职责 |
|------|------|------|
| `ar-ble-hub` | hci0（独占） | 全部 BLE 连接；手套融合→uinput；头盔/雷达遥测→socket；`systemctl` 模式仲裁 |
| `ar-hud.service` | DP-1 显示 | 骑行 UI；从 hub socket 读遥测；消费 uinput |
| `smart-home.service` | DP-1 显示 | 家居 UI；WiFi 数据；消费 uinput |
| 网关 backend | — | FastAPI `:8765`；`/api/ar/*`；BLE 成员信标（`tools/ar-provision-bringup.sh`） |

`ar-hud` 与 `smart-home` 对显示互斥（`Conflicts=`），但输入平面共享（在 `ar-ble-hub` 里）。

### 8.2 环境变量 / 逃生开关

- `AR_HOME_SSID`（家里 WiFi SSID）、`GATEWAY_URL`（网关地址门）。
- `AR_FORCE_MODE`（钉死 UI 模式）、`AR_BLE_NOFILTER=1`（关 discovery filter）、`AR_BLE_MULTI=1`（启用 `ble_multi.rs` 多源原型）。
- 雷达：`AR_RADAR_PORT`(6691)、`AR_RADAR_SUB_PORT`(6692)、`AR_RADAR_HOST`、`AR_RADAR_AZ0`（前向标定）、`AR_RADAR_ZMIN`(-1.0)、`AR_RADAR_CHUNK`(180，MTU 没抬设 20)、`AR_RADAR_CHECKSUM`、`LIDAR_UDP`(6699)。

### 8.3 部署 / 运维脚本与工具

- `AR_linux_a7z/tools/bt_capacity_probe.py`（HCI 能力探测）、`push_ble_hub.py`。
- 网关 `smart-home-backend/tools/ar-provision-bringup.sh`（广播成员 UUID）。
- 雷达冒烟：`sudo pip install bluez-peripheral; sudo python3 ref/ar_radar_ble_min.py`；接真雷达：`sudo pip install bluez-peripheral numpy; sudo AR_RADAR_AZ0=<方位> python3 ref/ar_radar_ble_peripheral.py`。
- 验收（A7Z 侧日志）：`radar L2CAP ATT connected` + `radar threat-line char located` + `radar notify enabled` + 持续 `radar frame stream alive`。

### 8.4 实现状态

| 模块 | 状态 |
|------|------|
| `ar-ble-hub/`（多源订阅 + discovery filter + 手套 28B CRC 信封 + home WiFi 检测 + 迟滞仲裁） | ✅ A7Z 原生 `cargo build --release` 通过；`cargo test` 4 项全过 |
| `ar-hud-slint/src/ble_multi.rs`（多源原型 `AR_BLE_MULTI=1`） | ✅ 编译通过 |
| `ar-hud-slint`（旧名修复：`ble.rs` 兼容 `200helmet`/`XR_HUD_ESP32`；`wifi_provision.rs` `ARHUD-GW`→`qsm368_home`） | ✅ 编译通过 |
| 雷达消费端（`ParseState` `RADAR:`/`RADAR_OK` + `*HH` + frame_id 排序 → `radar_threats`；`radar_udp.rs` Mode-A；`OmniThreatRingV2`） | ✅ 上板 `cargo test --release` 14/14 + 视觉验收（2026-06-20，未提交时点） |
| FCM360W 手套 BLE 通道（写/notify/MTU512/稳定连接） | ✅ 真板端到端验证；CLI notify 吞吐压测（定 50 vs 25 Hz）= 唯一硬风险待办 |
| RK3588 雷达外设 `ref/` 参考实现 | ✅ 解码/分扇与消费端对齐校验；需板 + VLP-16 实测 BLE 全链 |
| 网关 bringup 脚本 / 工具 | ✅ 完成 |

### 8.5 待开发 / 后续

1. 手套固件量产（`glove_L/R` 五弯曲 + IMU，含 28 字节信封 + CRC + 成员 UUID）。
2. 头盔固件（GAP 名改 `200helmet`）。
3. `UinputSink`：把手套 InputEvent 真正写 `/dev/uinput`（指针/点击/拖拽）。
4. 头盔遥测转发：hub 开 unix socket，`ar-hud` 的 `ble.rs` 改成从 socket 读。
5. 真机饱和压测：手套/头盔/雷达到位后实测并发连接稳定上限（当前 3–4 路 / 上限 ~14）。
6. FCM360W 待验证项：CLI notify 吞吐压测、`echoclose` 后事件行是否仍输出、双手套并发、振动马达 PWM 引脚选型（避开 GPIO20+ 崩溃区）。
