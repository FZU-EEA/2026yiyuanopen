# BLE 中枢 (ar-ble-hub · A7Z 唯一 central)

> 仓库路径:`a7z_ar/ar-ble-hub`
> 包名/版本:`ar-ble-hub` 0.1.0(Rust 2021 edition)
> 目标平台:`aarch64-unknown-linux-gnu`(A7Z 板上原生 cargo 编)

---

## 1. 概述

`ar-ble-hub` 是 Cubie A7Z 板上 **唯一** 的 BLE central(中心)进程。它独占蓝牙控制器 `hci0`,把 v2 连接方案(`ar-network-spec/10-ble-connection-scheme.md`)中"A7Z 作为总汇聚点"的角色落地为一个 systemd 常驻守护进程。它一进程扇出(fan-out)对接三类外设,并按需仲裁 UI 模式:

| 数据源 | GATT 传输 | 在 hub 内的去向 |
| ------ | -------- | -------------- |
| `glove_L` / `glove_R`(控制手套) | 输入帧(Notify) | 输入平面 → A7Z 本地 **解算**(校准归一化 → 手势/腕滚)→ `/dev/uinput` 虚拟键盘 → smart_home / ar-hud 的 FocusScope |
| `200helmet`(骑行头盔遥测) | telemetry(Notify + Read 轮询) | 原样转发到 `/run/ar-helmet.sock`,供 `ar-hud` 消费 |
| `ar_radar`(RK3588 全向雷达威胁环) | 威胁行(Notify-only) | 与头盔遥测走 **同一** unix socket,`ar-hud` 渲染 OmniThreatRing |
| `qsm368_home`(家庭网关信标) | 仅供参考(已弃用) | 家在不在改由 **家庭 WiFi SSID** 判定(`home.rs`) |

它取代了旧的 `ar-mode-switcher`:旧方案是"启动一个 UI 然后停摆",新方案是在 **骑行 / 家居两种 UI 模式下都持续持有手套输入连接**,只根据头盔/家庭 WiFi 存在性切换 **显示** 单元(`ar-hud.service` ↔ `smart-home.service`)。

**核心定位**:一个"BLE 汇聚 + 本地手势解算 + UI 模式仲裁"三合一的守护进程,处于 A7Z 的输入/显示控制平面。README 自述状态为 skeleton,但真正跑在生产板上的关键路径(raw L2CAP ATT 引擎、24 字节手套帧解析、手势/腕滚解算、uinput 注入、模式仲裁、家庭 WiFi 检测)均已实现并单元测试;只有旧 bluer 引擎与 `input.rs` 的指针式路径是保留的参考/桩。

---

## 2. 硬件与平台

| 部件 | 型号/参数 | 备注 |
| ---- | -------- | ---- |
| 主板/SoC | Cubie A7Z(唯一 BLE central) | 板上原生 cargo 构建,无交叉编译 |
| BLE 控制器 | **AIC8800D80** | 单 LE-initiator 槽(single LE-initiator slot);这是整套架构最强的物理约束 |
| 蓝牙接口 | `hci0` | 由 hub 独占;bluetoothd 被运行时停掉 |
| 手套 MCU | **FCM360W**(经 raw L2CAP 验证) | `glove_L` 固定 MAC `00:9C:17:26:50:D0`(LE Public) |
| 头盔模组 | F413(`200helmet`) | LE **Random Static** 地址,每次 BLE 重启换地址 → 必须按名扫 |
| 雷达 | RK3588(`ar_radar`,bluez-peripheral) | 广播用控制器 **PUBLIC** 身份地址(无隐私) |
| 键盘注入 | `/dev/uinput` 虚拟键盘 | 厂商 `0x1209` / 产品 `0xA7E0` / 版本 1 / 名称 "ar-ble-hub glove",BUS_USB |

### 关键地址/常量速查

- 手套默认地址 `DEFAULT_GLOVE_ADDR = 00:9C:17:26:50:D0`(可用 `AR_GLOVE_ADDR` 覆盖)
- L2CAP 常量:`AF_BLUETOOTH=31`、`BTPROTO_L2CAP=0`、`SOL_BLUETOOTH=274`、`BT_SECURITY=4`、`BT_SECURITY_LOW=1`、`L2CAP_CID_ATT=4`、`BDADDR_LE_PUBLIC=1`、`BDADDR_LE_RANDOM=2`
- 头盔遥测 socket:`/run/ar-helmet.sock`
- 校准文件:`/etc/ar-glove/calib.json`
- 日志:`/var/log/ar-ble-hub.log`(spec unit) / `/var/log/ar-glove.log`(生产 unit)

### GATT 服务 / 特征 UUID(来自 `registry.rs`)

| 用途 | UUID |
| ---- | ---- |
| 网络成员标记(所有设备都广播) `AR_NET_SVC` | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` |
| 手套 service `GLOVE_SVC` | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0001` |
| 手套输入特征 `GLOVE_INPUT_CHR` | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002` |
| 雷达 service `RADAR_SVC` | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005` |
| 雷达威胁行特征 `RADAR_CHR` | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006` |
| 头盔 service `HELMET_SVC`(沿用旧 XR_HUD_ESP32) | `4fafc201-1fb5-459e-8fcc-c5c9c331914b` |
| 头盔特征 `HELMET_CHR`(128 位规范) | `beb5483e-36e1-4688-b7f5-ea07361b26a8` |
| 头盔真实特征(F413 实机) | 16 位 `0xFFE1`(BLE-UART,Notify+Read) |

> 关键取舍:实机 F413 头盔把遥测挂在通用 `0xFFE1` 上,而不是 128 位规范 UUID。`discover_char()` 两者都认,**实机以 `0xFFE1` 为准**。

---

## 3. 软件架构与关键模块

进程模型:`#[tokio::main(flavor = "current_thread")]` 单线程 tokio 运行时 + 若干 **专用阻塞线程**(raw socket 不能跑 async)。三个 BLE reader 线程通过一个 `mpsc::unbounded_channel::<HubEvent>` 把帧汇到主消费循环;主循环做解算并 2s 一跳做模式仲裁 + 校准热重载。

### 逐模块职责

| 模块 | 职责与关键逻辑 |
| ---- | ------------- |
| `main.rs` | 编排器。起 SIGTERM/SIGINT 处理;`AR_GLOVE_SIM=1` 分支走合成手套(不碰 hci0);spawn 三个 reader 线程(glove/helmet/radar),共享 `helmet_slot`/`radar_slot`/`rescan_req`;主 `consume` 循环:`rx.recv()` 路由帧、`tick`(2s)驱动仲裁与 calib 热重载。`handle_event()` 是解算主路径:calib 归一化 → `GestureSolver` → `RollSolver` → `KeySink`;Victory 手势单独走 `request_manual_toggle()`。**D2 fix**:shutdown 时 **不** 拆 UI 单元(避免黑屏)。 |
| `l2cap.rs` | **生产 BLE 传输**(裸 L2CAP ATT,绕过 bluetoothd)。含 `run_glove_reader`(独占控制器 setup + 预扫 + 持手套链 + 协作重扫服务者)、`run_helmet_reader`(第 2 条 central,遥测→socket)、`run_radar_reader`(第 3 条 central,威胁行→socket);ATT 客户端原语 `open_att`/`att_write`/`att_read`(poll 版)/`att_read_until`/`discover_char`/`discover_input_cccd`;控制器编排 `setup_controller`/`ensure_central`/`scan_all_named`(script -qec 起 PTY 跑 btmgmt find)。 |
| `registry.rs` | 设备注册表:`SourceKind`(Helmet/Glove(Hand)/Radar)、`SourceSpec`(名字+service+char)、全部 UUID 常量、`discovery_uuids()` 过滤器种子、`GATEWAY_NAME="qsm368_home"`(已弃用)。 |
| `glove.rs` | 24 字节手套帧解析(带 SOF/LEN/CRC8/EOF 信封)。`Frame::parse` 校验信封 + 逐字段小端解码;`crc8` 为 CRC-8/SMBUS;`Gesture` 枚举 0..10 映射;`calibrated()` 读 flags bit1。7 个单测(含 36 字节 raw-IMU 变体、坏 CRC/SOF/EOF 拒收)。 |
| `calib.rs` | 逐指校准:`open[5]`/`fist[5]`/`imu_level[3]`;`norm(finger,raw)` 带符号 span 归一化到 0..1000(自动处理反向传感器);serde JSON 持久化,与 `glove_calib` app 共享格式。 |
| `gesture.rs` | 手势解算:`classify()` 在归一化空间用阈值判 Pinch/Victory/Open/Fist;`GestureSolver` 边沿触发(`STABLE_N=2` 帧去抖 + 松回中立才 re-arm)。 |
| `roll.rs` | 腕滚解算:`roll = atan2(accel_y, accel_z)`,累加器每 `STEP_RAD=0.20`(约 11°)出一格 Left/Right 步进。 |
| `keymap.rs` | 另一条 Glove→Action 映射(用 quat x 作相对腕滚代理,`STEP=6000` q15 detent);`sim` 走这条路。手势直接映射 Select/Summon/Back。 |
| `keysink.rs` | `/dev/uinput` 虚拟键盘(纯 libc open/ioctl/write,无 evdev crate)。注册 5 键 Left/Right/Enter/Space/Esc;`send()` 发 down+SYN+up+SYN 完整击键。 |
| `mode.rs` | UI 模式仲裁(带迟滞):`ModeArbiter`,头盔在→Bike(快进)、头盔丢→保 15s、家庭 WiFi 确认 10s→Home、都没有→保持;Victory 手势=粘性手动锁(2s 去抖,头盔边沿清除)。`activate()` 走 systemctl start/stop。 |
| `home.rs` | 家庭存在信号:`on_home_wifi()` 比对 `AR_HOME_SSID`;`current_ssid()` 用 `iwgetid -r` 回退 `nmcli`。 |
| `helmet_sock.rs` | `/run/ar-helmet.sock` unix socket 服务端;`broadcast::channel(64)`;每个 ar-hud 客户端订阅,慢客户端 Lagged 跳过。 |
| `ble.rs` | 旧 bluer 引擎(`#![allow(dead_code)]`)。保留 `HubEvent` 类型与作为参考/回退;`main` **不** 启动它。含 scan-once→connect-N→subscribe-N + service-UUID 发现过滤。 |
| `input.rs` | 抽象 `InputEvent` + `InputSink` trait + `LogSink`(桩)。被 keymap/keysink 取代,保留指针式路径与 `glove::to_input` 测试。 |
| `sim.rs` | `AR_GLOVE_SIM=1` 的合成手套脚本:OPEN→右滚2格→PINCH→FIST 循环,不起 BLE 引擎。 |

---

## 4. 关键文件清单

| 路径 | 作用 |
| ---- | ---- |
| `a7z_ar/ar-ble-hub/Cargo.toml` | 包定义;bluer 0.17(仅 bluetoothd feature)、tokio current-thread、serde、tracing;release profile thin-LTO/单 codegen/strip,**不用** panic=abort(因 push 脚本跑 cargo test) |
| `a7z_ar/ar-ble-hub/README.md` | 架构表、状态、构建部署、下一步 |
| `a7z_ar/ar-ble-hub/src/main.rs` | 编排器 + 解算主路径 + 优雅关闭 |
| `a7z_ar/ar-ble-hub/src/l2cap.rs` | 生产裸 L2CAP ATT 引擎(三 reader + 控制器编排) |
| `a7z_ar/ar-ble-hub/src/glove.rs` | 24B 手套帧信封解析 + CRC8 + 单测 |
| `a7z_ar/ar-ble-hub/src/calib.rs` | 逐指校准归一化 + JSON 持久化 |
| `a7z_ar/ar-ble-hub/src/gesture.rs` | 手势分类 + 边沿去抖 |
| `a7z_ar/ar-ble-hub/src/roll.rs` | 加速度计腕滚 → Left/Right 步进 |
| `a7z_ar/ar-ble-hub/src/keysink.rs` | /dev/uinput 虚拟键盘(裸 libc) |
| `a7z_ar/ar-ble-hub/src/keymap.rs` | Glove→Action(sim 路径) |
| `a7z_ar/ar-ble-hub/src/mode.rs` | 模式仲裁状态机 + systemctl |
| `a7z_ar/ar-ble-hub/src/home.rs` | 家庭 WiFi SSID 检测 |
| `a7z_ar/ar-ble-hub/src/helmet_sock.rs` | /run/ar-helmet.sock 遥测转发 |
| `a7z_ar/ar-ble-hub/src/registry.rs` | 设备/UUID 注册表 |
| `a7z_ar/ar-ble-hub/src/ble.rs` | 旧 bluer 引擎(dead_code 参考) |
| `a7z_ar/ar-ble-hub/src/sim.rs` | 合成手套脚本 |
| `a7z_ar/ar-ble-hub/src/input.rs` | 输入抽象(桩) |
| `a7z_ar/ar-ble-hub/docs/finger-gesture-map.md` | 手指/手势/动作/按键全链对应表(含实测 raw 阈值) |
| `a7z_ar/ar-ble-hub/systemd/ar-ble-hub.service` | 规范版 systemd 单元(bluer 依赖 bluetoothd) |
| `a7z_ar/ar-ble-hub/tools/ar-glove.service` | **生产** systemd 单元(raw L2CAP,`AR_GLOVE_ADDR`+`AR_HELMET=1`) |
| `a7z_ar/ar-ble-hub/tools/glove_gatt.py` | 参考探针 Python 脚本(证明 AIC8800 能持 central 链) |

---

## 5. 协议与数据格式

### 5.1 手套输入帧(24 字节基础 + 36 字节 raw-IMU 变体)

信封(`glove.rs`):

```text
SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)
```

- `LEN` = payload 长度(24 基础帧,36 raw-IMU 变体)
- `CRC8` = CRC-8/SMBUS(poly `0x07`,init `0x00`,MSB-first,无反射无终异或)对 `LEN || payload` 计算
- 任何 SOF/LEN/CRC/EOF 校验失败的通知直接丢弃,不允许改状态

payload 逐字段(小端,offset 见代码):

| offset | 字段 | 说明 |
| ------ | ---- | ---- |
| 0 高 4 位 | `version` | 帧版本 |
| 0 bit0 | `hand_bit` | 左右手位 |
| 1 | `seq` | 序号 |
| 2 | `gesture` | 板载手势枚举 0..10(hub 侧其实自算,一般为 0) |
| 3 | `flags` | bit1 = 已校准(on-glove 判过) |
| 4..14 | `bend[5]` u16 | 拇/食/中/无/小,校准后 0..1000 |
| 14..22 | `quat[4]` i16 | w,x,y,z 单位四元数 q15;固件发单位阵(32767,0,0,0) |
| 22 | `aux` i16 | 上一帧峰值线加速度(mg),tap 检测用 |
| 24..30 | `accel[3]` i16 | 原始加速度 x/y/z(mg)(仅 36B 变体) |
| 30..36 | `gyro[3]` i16 | 原始陀螺 x/y/z(0.01 deg/s)(仅 36B 变体) |

> 两代手套都把手势合成 + 腕滚留给 A7Z 算,且都发原始 IMU;新 FCM360 手套会置 `FLAG_CALIBRATED`(bend 直接 0 或 1000),legacy 手套发 raw flex 由 A7Z 用 calib.json 归一化。

### 5.2 手套 ATT 输入特征 UUID(wire order)

`GLOVE_INPUT_UUID_LE`(128 位小端)= `02 00 3a 5b 6f 9d 10 9a 3e 4c 21 9b 00 7a 8e 5c`(即 `…0002`);雷达 `RADAR_CHAR_UUID_LE` 仅首字节 `0x06`;头盔 `HELMET_CHAR_UUID_LE` = `a8 26 1b 36 07 ea f5 b7 88 46 e1 36 3e 48 b5 be`;`FFE1_UUID_LE` = `e1 ff`;`CCCD_UUID_LE`(0x2902)= `02 29`。

### 5.3 使用到的 ATT 操作码

| 操作 | 字节 |
| ---- | ---- |
| Exchange MTU Request(请求 247) | `02 f7 00` |
| Exchange MTU Response | `0x03` |
| Find Information Request | `04 <start_lo> <start_hi> ff ff` |
| Find Information Response | `0x05`(fmt=1 → 16 位,step 4;fmt=2 → 128 位,step 18) |
| Error Response(Attr Not Found = 表尾) | `0x01` |
| Read Request | `0a <handle_lo> <handle_hi>` |
| Read Response | `0x0b` |
| Write Request(写 CCCD 开 Notify=0x0001) | `12 <cccd_lo> <cccd_hi> 01 00` |
| Write Response | `0x13` |
| Handle Value Notification | `1b <handle_lo> <handle_hi> <value…>` |

### 5.4 头盔遥测 / 雷达威胁行

- 头盔:`KEY:value;…` ASCII,`\n` 结尾;Notify + Read(500ms 轮询)。hub 原样字节转发到 `/run/ar-helmet.sock`。
- 雷达:`RADAR:` / `RADAR_OK:` 行,Notify-only,>=2Hz 心跳;一行可能跨多次通知,hub **不** 重组,原样转发(ar-hud 的 ParseState 按 `\n` 分帧)。

### 5.5 uinput 键盘映射

| Action | 按键 | 键码 |
| ------ | ---- | ---- |
| Summon | Space | 57 |
| Back | Esc | 1 |
| Select | Enter | 28 |
| Left | ← | 105 |
| Right | → | 106 |

### 5.6 手势阈值(归一化空间,`gesture.rs::classify`)

- **Pinch**:thumb>400 且 index>400 且 middle<350(只 gate 中指,不要求无名/小指伸直 —— 现场实测捏合时小指常不自主弯曲)
- **Victory**:index<300 且 middle<300 且 ring>600 且 pinky>600(拇指 don't-care)→ 模式切换
- **Open**:全指<250 → Summon
- **Fist**:全指>700 → Back
- 去抖:`STABLE_N=2` 帧(约 70ms @28Hz)稳定才触发一次,松回 None 才 re-arm

### 5.7 环境变量开关

| 变量 | 作用 |
| ---- | ---- |
| `AR_GLOVE_ADDR` | 覆盖手套 MAC(默认 `00:9C:17:26:50:D0`) |
| `AR_GLOVE_SIM=1` | 合成手套,不碰 hci0 |
| `AR_NO_GLOVE=1` | 跳过手套链,仅当扫描/重扫服务者(台架测雷达用) |
| `AR_HELMET=1` | 开头盔按名扫(`200helmet`) |
| `AR_HELMET_ADDR=..` | 手动固定头盔地址(测试) |
| `AR_RADAR=1` | 开雷达按名扫(`ar_radar`) |
| `AR_RADAR_ADDR=..` | 手动固定雷达地址 |
| `AR_HOME_SSID` | 家庭 WiFi SSID,判"在家" |
| `AR_GLOVE_TRACE=1` | 逐帧打印归一化 bend + raw flex(调手势) |
| `AR_BLE_NOFILTER=1` | 关 bluer 发现过滤(旧引擎) |
| `RUST_LOG` | tracing 级别(默认 info) |

---

## 6. 数据流与工作流程

启动与稳态(生产 raw L2CAP 路径):

1. systemd 起 `ar-glove.service`(root),注入 `AR_GLOVE_ADDR` + `AR_HELMET=1`。
2. `run_glove_reader` 调 `setup_controller()`:停 `ar-mode-switcher` + `bluetooth`,`hciconfig hci0 down/up`,`ensure_central()`(btmgmt power off→le on→connectable off→advertising off→power on),settle 1.5s。
3. `prescan_sources()`:radio 还空闲时 **一次** 按名扫(`200helmet` + 可选 `ar_radar`),把地址写进共享 slot;再 `ensure_central()` 复位。
4. glove reader `connect_and_pump`:`open_att` 连 LE Public → MTU 交换(247)→ Find Information 扫到输入特征的 CCCD → 写 `0x0001` 开 Notify → 循环收 `0x1b` 通知,每 40B payload 发 `HubEvent::Frame{Glove}`。
5. helmet reader(等 4s)/radar reader(等 6s)错峰启动,各从 slot 取地址开第 2/3 条 central 链,遥测/威胁行 → `helmet_tx.send()` → socket。
6. 主 `consume` 循环收 `HubEvent`:手套帧走 calib→gesture→roll→uinput;头盔/雷达帧写 socket;`Connected{Helmet}` 触发 `arbiter.set_helmet(true)` 快进 Bike。
7. 每 2s `tick`:刷新家庭 WiFi、应用迟滞、按需 systemctl 切 UI 单元;检测 calib.json mtime 变化则热重载。

```mermaid
flowchart TD
  GL["手套 glove_L (FCM360W)"] -->|"Notify 24B/36B 帧"| GR["run_glove_reader (L2CAP ATT)"]
  HM["头盔 200helmet (F413)"] -->|"0xFFE1 Notify+Read"| HR["run_helmet_reader"]
  RD["雷达 ar_radar (RK3588)"] -->|"威胁行 Notify"| RR["run_radar_reader"]
  GR -->|"HubEvent::Frame"| CH["mpsc channel"]
  HR -->|"HubEvent::Frame"| CH
  RR -->|"HubEvent::Frame"| CH
  CH --> CONS["main consume 循环"]
  CONS -->|"手套帧"| SOLVE["calib 归一化 → gesture → roll"]
  SOLVE -->|"Action"| KS["KeySink /dev/uinput"]
  KS --> UI["smart_home / ar-hud FocusScope"]
  SOLVE -->|"Victory"| ARB["ModeArbiter 手动锁"]
  CONS -->|"头盔/雷达帧"| SOCK["/run/ar-helmet.sock"]
  SOCK --> HUD["ar-hud"]
  CONS -->|"每 2s tick"| ARB
  ARB -->|"systemctl start/stop"| MODE["ar-hud.service ↔ smart-home.service"]
```

---

## 7. 关键技术与攻坚

1. **AIC8800D80 上 bluer/bluetoothd 无法做 central** → 根因:bluetoothd 的后台扫描/自动连接占死单 LE-initiator 槽,`Device1.Connect()` 返回 EBUSY;且置了 `HCI_ADVERTISING` 时内核把 L2CAP LE connect 走从机(定向广播)路径并以 EINVAL 拒绝 → 解决:自己用裸 libc L2CAP ATT socket 做 central。可行配方(btmon+raw HCI 于 2026-06-15 证实):bluetoothd OFF · `btmgmt le on` · **advertising OFF** · LE Extended Create Connection(legacy 0x000d 形式会 Command Disallowed);advertising 清掉后内核走 `hci_connect_le_scan()`(central),普通 ATT socket 即可连并流。

2. **单 LE-initiator 槽下同时持三条链** → 根因:AIC8800 只有一个发起槽,持链时无法按名扫描 → 解决:glove reader 在链 **建立前** 做唯一预扫填充 helmet+radar 的共享 slot;三个 reader 错峰(glove 先→helmet 4s→radar 6s)。

3. **头盔/雷达每次重启换随机地址,缓存失效** → 根因:LE Random Static 地址每次 BLE 重启重随机 → 解决:**协作重扫**(cooperative rescan):helmet/radar reader 连续失败 3 次即置共享 `rescan_req` 标志;glove reader 看到后主动放弃 radio(丢手套链)、按名重扫刷新 slot、再重连。单次扫描同时刷新 helmet+radar 两个 slot(避免二次 power-cycle 加倍手套抖动)。带指数退避:`RESCAN_COOLDOWN_INIT=45s`、`×2`、封顶 `RESCAN_COOLDOWN_MAX=180s`,头盔缺席时不刷屏。

4. **btmgmt find 在无 PTY 时返回 devices=0** → 根因:btmgmt 的 discovery 只在有控制 TTY 时累积 `dev_found` 结果 → 解决:`scan_all_named()` 用 `script -qec "btmgmt -i hci0 find -l" /dev/null` 给它一个 PTY;直接调 btmgmt(不依赖 service PATH 上有 `timeout`)。

5. **3588 雷达 Notify 有 >4s 空档导致威胁环每 37s 闪断** → 根因:RKNN 推理卡顿/心跳抖动使链活着但 notify 有 >4s 间隙,单次 4s 读超时被误判死链 → 解决:雷达 reader 用 `RADAR_IDLE_DEAD=5`(5×4s≈20s 持续静默才判死),收到任意字节即复位 idle 计数。

6. **AIC8800 上 POLLHUP 不总触发,死链靠超时判** → 解决:`att_read` 用 `poll()`(比阻塞 SO_RCVTIMEO 更可靠)带超时;手套链读超时即判死重连;socket 设 `SO_RCVTIMEO=2s` 让 `att_read_until` 的重试预算保持响应。

7. **MTU 响应迟到 >10s 会截断 40B 帧** → 根因:该链上 MTU response 可能晚几秒才到 → 解决:`discover_input_cccd` 用 `att_read_until(&[0x03],10)` 一直读到真见到 MTU 响应,跳过 straggler;失败则用默认 MTU 继续。

8. **ar-hud 起 UI 拉起 bluetoothd 引发骑行模式黑屏(bike-hci0-unify)** → 根因链:Victory→ar-hud 的 wifi_provision 拉起 bluetoothd → systemd `Conflicts=bluetooth` 杀掉 ar-glove → 其 shutdown 拆掉 ar-hud → 黑屏 → 解决:(a)生产 unit **不** 声明 `Conflicts=bluetooth.service`,ar-glove 改为运行时自己 `setup_controller` 停 bluetoothd 占 hci0;(b)**D2 fix**:hub shutdown 时 **不** `stop_all()` 拆 UI 单元(ar-glove 有 `Restart=always`,瞬时重启不能清屏,仲裁下一 tick 会重申正确模式)。

9. **手套不发手势/腕滚,A7Z 本地解算** → 固件发单位四元数(32767,0,0,0)与 gesture=0 → A7Z 自己:逐指 calib 归一化、`classify` 判手势、`atan2(ay,az)` 算腕滚。Pinch 判定实测调优:曾用 `pinky<350` gate 误拒真实捏合(t=1000 i=1000 m=0 r=80 p=626),改为只 gate `middle<350`。

10. **模式切换迟滞防抖屏** → `HELMET_LOST_GRACE=15s`(头盔丢后保 Bike 吸收 RF 抖动)、`HOME_CONFIRM=10s`(家庭 SSID 需关联够久防路过误切)、`MANUAL_COOLDOWN=2s`(Victory 防 50Hz toggle-storm);都没信号时 **保持** 上一模式,绝不中途黑屏。

---

## 8. 部署 / 运行 / 状态

### 构建部署(A7Z 板上原生)

```bash
cd /home/radxa/ar-ble-hub
cargo build --release
cargo test          # 手套帧解析器测试
sudo install -m0755 target/release/ar-ble-hub /usr/local/bin/
sudo install -m0644 systemd/ar-ble-hub.service /etc/systemd/system/
sudo systemctl disable --now ar-mode-switcher.service   # v2 取代 v1
sudo systemctl daemon-reload
sudo systemctl enable --now ar-ble-hub.service
```

> `ar-ble-hub` 与 `ar-mode-switcher` 都独占 `hci0`,绝不能同时开(unit 声明 `Conflicts=ar-mode-switcher.service`)。

### systemd 单元(两份)

- `systemd/ar-ble-hub.service`(规范/bluer 版):`After=bluetooth.service network-online.target`、`Wants=bluetooth.service`、`Conflicts=ar-mode-switcher.service`、`User=root`、`Environment=RUST_LOG=info`、`EnvironmentFile=-/etc/ar-ble-hub/env`(放 `AR_HOME_SSID`)、`Restart=on-failure`/`RestartSec=3`、日志 `/var/log/ar-ble-hub.log`。
- `tools/ar-glove.service`(**生产**/raw L2CAP 版):`After=network.target`、`Conflicts=ar-mode-switcher.service`(**故意不** conflict `bluetooth.service`)、`User=root`、`Environment=AR_GLOVE_ADDR=00:9C:17:26:50:D0` + `AR_HELMET=1`、`Restart=always`/`RestartSec=3`、日志 `/var/log/ar-glove.log`。

### release profile 要点

`opt-level=3`、`lto="thin"`、`codegen-units=1`、`strip=true`;**故意不用** `panic="abort"`,因为部署脚本 `push_ble_hub.py` 会跑 `cargo test --release`(手套帧解析测试),abort 会破坏测试 harness 构建。

### 运行状态

- **已实现且跑在生产板**:raw L2CAP ATT 三 reader 引擎、24B 手套帧解析(单测)、calib 归一化(热重载)、手势/腕滚解算、uinput 键盘注入、模式仲裁(迟滞)、家庭 WiFi 检测、头盔/雷达 → socket 转发、协作重扫。
- **保留为参考/桩**:`ble.rs` 旧 bluer 引擎(`#![allow(dead_code)]`,`main` 不启动)、`input.rs` 的 `LogSink`/指针式 `UinputSink`(README "Next steps" 列为待办,但实际 ring 桥已由 keymap/keysink 落地)。
- **诊断工具**:`tools/glove_gatt.py` 独立 Python 探针,证明 AIC8800D80 能持 central GATT 链并以约 xx Hz 流手套 40B 通知(脚本内含 btmgmt 前置配方)。
