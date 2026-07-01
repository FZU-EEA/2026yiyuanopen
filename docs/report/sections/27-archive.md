# 归档: XRHUD Android + BSD 60GHz 雷达 + pygame/Chromium HUD

> 归档路径: `a7z_ar/_archive/`，包含四个互相演进的子项目:
> `AR_hud`(Android/ESP32 原型)、`AR_hud_linux`(pygame 移植)、
> `AR_hud_slint`(Rust/Slint 移植)、`optic-home-hud`(Chromium kiosk 智能家居 HUD)。
> 本章为「事无巨细」逐文件、逐协议、逐帧字段的技术归档。

## 1. 概述

本子系统是**智能骑行头盔 AR HUD 显示链路**与**AR 眼镜床头智能家居面板**的早期原型与演进归档，全部沉淀在 `a7z_ar/_archive/` 下。四个目录代表了同一「AR 抬头显示」需求在不同显示技术栈上的四次迭代：

| 子项目 | 语言/栈 | 运行平面 | 定位 |
|--------|---------|----------|------|
| `AR_hud` | Kotlin(Android) + MicroPython(ESP32-S3) | 手机/XR 眼镜 Android 端 + ESP32 采集端 | 最初原型：骑行导航 HUD(XRHUD) + BSD 盲区雷达监视(BsdApp) |
| `AR_hud_linux` | Python3 + pygame + SDL2 | Radxa Cubie A7Z 的 DP-1 直出(kmsdrm) | 把 XRHUD 的 Android 覆盖层移植到 Linux，背景换成 OSM 瓦片地图 |
| `AR_hud_slint` | Rust + Slint(linuxkms) | Radxa Cubie A7Z DP-1，1920×1080 原生直出 | 因 pygame/SDL2-KMSDRM 在 A7Z 的 IMG EGL 栈跑成 offscreen，改用 Slint 软件渲染器 |
| `optic-home-hud` | HTML/CSS/JS + Chromium kiosk + Python(BlueZ D-Bus) | A7Z Chromium kiosk 输出到 USB-C DP Alt | AR 眼镜「卧室夜间」智能家居主控面板 + 手机 BLE 遥控 + Wi-Fi 配网 |

**在整个融合系统中的位置**：这些是「显示与人机交互平面」的归档产物。骑行方向由 ESP32 采集心率/速度/导航/转向灯与 60GHz 毫米波盲区雷达(BSD)数据，通过 BLE 送到 AR HUD 显示；家居方向由 A7Z 作为 AR 眼镜床头主控，通过 MQTT 从 qsm368(RK3568)镜像家居状态、通过 BLE 接受手机遥控。这些原型的协议(`HR:/SPD:/TURN:` 文本包、AT6010 HCI 帧、`0xBD` BLE 通知包)与 A7Z DP-Alt 上屏踩坑经验，最终沉淀进现役的 `ar-hud-slint` / `smart-home-slint` / `ar-ble-hub`。

## 2. 硬件与平台

### 2.1 SoC / 板卡

- **Radxa Cubie A7Z**：Allwinner **A733**(aarch64)，Mali **G52** GPU，IMG BXM 专有 EGL 栈。显示走 **USB-C DP Alt → DP-1 连接器**，1920×1080@60，DRM 设备 `/dev/dri/card0`。TCPC 芯片为 **et7304**。
- **ESP32-S3**：BSD 雷达采集/桥接端 + XRHUD 导航发送端，MicroPython 固件。板载 **WS2812 NeoPixel 在 GPIO48**。
- **qsm368 (RK3568)**：`smart-home-slint` 主机，本机跑 mosquitto broker :1883，作为 A7Z OPTIC HUD 的上级家居状态源(见 optic MQTT spec)。
- Android 手机 / XR 眼镜：跑 XRHUD、BsdApp 两个 Kotlin App。

### 2.2 传感器与固件

- **BSD 60GHz 毫米波盲区雷达**，代码里出现两种模组：
  - `bsd_radar.py` 抬头注释写 **MS60-3015 60GHz BSD 雷达模组**，UART 115200，帧头 `AA 55`。
  - `bsd_uart.py`/`bsd_ble.py`/`bsd_bridge.py` 用 **AT6010** 芯片方案，HCI 帧魔数 `0x5A`，波特率 **921600**。这是主力方案(BsdApp 与 A7Z 桥接均按 AT6010 解析)。
- 雷达特性：**BSD 触发模式——仅当检测到目标时才上报**(注释 "Radar only transmits when a target is detected")。

### 2.3 引脚表(照抄源码)

| 端 | 外设 | 引脚/参数 | 出处 |
|----|------|-----------|------|
| ESP32-S3 | AT6010 雷达 UART1 | TX=GPIO11, RX=GPIO10, 921600 baud, rxbuf=4096 | `bsd_uart.py`/`bsd_ble.py`/`bsd_bridge.py` |
| ESP32-S3 | 雷达接线(注意反向) | 雷达TX→GPIO10(RX)，雷达RX→GPIO11(TX) | `bsd_bridge.py` |
| ESP32(MS60) | 雷达 UART1 | tx=17, rx=18, 115200；雷达TX→GPIO18, 雷达RX→GPIO17 | `bsd_radar.py` |
| ESP32-S3 | WS2812 状态灯 | Pin(48), NeoPixel×1 | `bsd_uart.py`/`bsd_ble.py` |
| ESP32(XRHUD) | 左/右转向灯按钮 | GPIO4(左)/GPIO5(右)，`PULL_UP`，低电平有效 | `esp32_hud_sender/main.py` |
| A7Z | 显示连接器 | `/sys/class/drm/card0-DP-1/status` | 各 systemd 单元 |
| A7Z | eDP TX 调参 sysfs | `/sys/devices/virtual/edp/edp/attr/{bypass_training,hpd_mask,src_max_rate_debug}` | ar-hud.service |
| A7Z | Type-C 伙伴/altmode | `/sys/class/typec/port0/port0-partner{,/port0-partner.0/active}` | dp-hotplug-watcher.sh |

## 3. 软件架构与关键模块

### 3.1 `AR_hud/BSD` — ESP32 雷达采集/桥接(MicroPython)

- **`bsd_uart.py`**：AT6010 HCI 流式解析 → USB-CDC stdout 输出 `BSD:{count};r,a,v,id;...`，周期 150 ms。含 `AT6010Parser`(状态机找魔数、按 LEN 切帧、校验和)、`TargetCache`(按 id 缓存，800 ms 过期)。开机发送使能命令 `58 D1 01 01 2B 01`，打印 `BSD_READY`。WS2812：无目标灭、有目标按数量红/绿闪烁(周期 `max(100, 400-count*60)` ms)。
- **`bsd_ble.py`**：与 `bsd_uart.py` 同解析，但把结果通过 **BLE Nordic UART Service(NUS)** 以 `0xBD` 二进制包 notify 出去，同时 stdout 也打 `BSD:n:C/D;...`。含健壮的连接/广播看门狗(下文 §7)。
- **`bsd_bridge.py`**：精简版桥接，仅 stdout 文本输出 `BSD:<n>[;r,a,v,id]...`，rxbuf=512，最多 8 目标，校验失败时 `rewind` 回退一个字节重新找帧。
- **`bsd_radar.py`**：MS60-3015 方案(帧头 `AA 55`，命令 `06 A2`，14 字节定长帧)，纯串口调试打印。
- **`bsd_monitor*.py` / `bsd_gui.py` / `bsd_com_monitor.py` / `bsd_test.py`**：上位机侧监视工具。`bsd_monitor_linux.py` 是 Fedora curses TUI，手动指定 `/dev/ttyACM0`，解析 `BSD:{count};r,a,v,id;`；威胁分级 `r<8→2, r<20→1, else 0`；分区 `a<-13→L, a>+13→R, else C`。

### 3.2 `AR_hud/HUD/XRHUD` — 骑行导航 HUD(Android Kotlin + ESP32 发送端)

- **`esp32_hud_sender/main.py`**：ESP32 BLE 服务端(设备名 `XR_HUD_ESP32`)，广播间隔 100 ms。内置 27 步导航脚本(福大科教园↔围头湾↔塘东村)，每 3 s 切步、每 500 ms(2Hz)发一包文本协议；读 GPIO4/5 转向灯按钮叠加到 `LS/RS`；心率在 `hr_base±3`、速度 `spd±2` 抖动。
- **`BleManager.kt`**：Android 中央端。扫描名为 `XR_HUD_ESP32` 的设备 → 连接 → 发现服务 → 写 CCCD 开 notify + **500 ms 轮询读作双保险**。含 `gattQueue` 串行化 GATT 操作防并发卡死；断开后 3 s 重扫。
- **`HudData.kt` / `HudView.kt` / `MainActivity.kt`**：数据模型(心率/速度/目的地/转向等)+ 自定义 Canvas 绘制。HudView **逻辑坐标系 800×480**，黑底(适合 AR 光学透视)，左右黄色光条=左右转向灯。
- **`BsdApp/`**：独立 Android App，雷达盲区可视化。`ble/BleManager.kt` 连 `BSD-Radar`(NUS)，解析 `0xBD` 包；`model/BsdData.kt` 定义 `BsdTarget`(range/angle/velocity/id)+ `zone`(±13° 分区)+ `threat`(range<8→2, <20→1)+ `speedKmh=velocity*3.6`；`ui/components/RadarCanvas.kt` 画扇形雷达(FOV 半角 40°、最大 30 m、弧线 5/10/20/30 m、扫描线动画、目标 alpha 淡入淡出)。

### 3.3 `AR_hud_linux` — pygame 移植(Python3)

- **`hud_data.py`**：`HudData` dataclass + `TurnDirection` 枚举 + 线程安全 `SharedState` + `parse_packet()`(解析 `K:V;...` 文本包，含 Linux 扩展 `LAT/LON/BRG`)。默认坐标 `24.5005,118.6400`(晋江)。
- **`ble_receiver.py`**：基于 `bleak` 的后台线程 asyncio 客户端，连 `XR_HUD_ESP32`，`SERVICE_UUID=4fafc201-...`，`CHAR_UUID=beb5483e-...`；bleak 缺失时优雅降级为 no-op。
- **`demo_source.py`**：无硬件时回放 27 步导航脚本，**在路点间线性插值 lat/lon** 让瓦片地图平滑平移。
- **`tile_map.py`**：OSM slippy-map 瓦片渲染器(`tiles/{z}/{x}/{y}.png`，256px)，Web 墨卡托投影，缺失瓦片画灰框，地图压暗 `dim_alpha=110` 保证白字可读，中心画车辆标记(白圈+蓝点)。
- **`hud_view.py`**：HudView.kt 的 pygame 移植(覆盖层)。
- **`main.py`**：pygame 主循环，合成「瓦片地图背景 + HUD 覆盖层」，SDL 驱动回退链 `kmsdrm→offscreen`，`+/-` 缩放，`q/Esc` 退出。
- **`tools/download_tiles.py`**：下载晋江区域(N24.56 S24.44 W118.58 E118.70，zoom 12-16)OSM 瓦片，限速 0.5 s/张(OSM <2 req/s)，打包成 `jinjiang_tiles.zip`。

### 3.4 `AR_hud_slint` — Rust/Slint 移植

- **`Cargo.toml`**：slint 1.8(`backend-linuxkms-noseat`+`renderer-software`+`compat-1-2`+`std`)、chrono、rand。release `panic=abort`、`strip=true`。
- **`src/main.rs`**：创建 `HudWindow`(1920×1080)，Linux 下若未设 `SLINT_BACKEND` 则设为 `linuxkms`；spawn demo 线程 + 每 10 s 刷 `HH:MM` 时钟线程；全部 UI 更新走 `slint::invoke_from_event_loop`。
- **`src/data.rs`**：`HudData`/`TurnDirection`，镜像 Python 版；默认坐标同样晋江 `24.5005,118.6400`。
- **`src/demo.rs`**：从 Python 27 步中精选 **6 个代表步**(直行/右转带信号/左转带信号/稍右/掉头/到达)，每 ~3 s(±200ms 抖动)循环，HR±3/SPD±2。
- **`ui/hud.slint`**：声明式 UI(SignalBar/HeartIcon/InfoBlock/HudWindow)。背景当前是 `#0a0a10` 纯色占位(v2 TODO 才接 OSM 瓦片)。

### 3.5 `optic-home-hud` — Chromium kiosk 智能家居 HUD

- **4 屏 HTML**(`screens/`)：`hud-main.html`(床头主控)、`scene-control.html`(场景切换)、`device-detail.html`(净化器详情)、`energy-security.html`(能源/安防)，另加 `bathroom-mirror.html`。均自包含 CSS+JS，严格遵循 AR-HOME-DESIGN 规范(纯黑底、唯一强调色 `#7be3ff`、安全区 1520×840、最小字号 20px、字重≤500、禁渐变/圆角/阴影/hover)。
- **`rotator.html`**：kiosk 实际入口，`<iframe>` 每 8000 ms 轮播 5 屏，通过本地 SSE(`127.0.0.1:8088/events`)接收手机 BLE 遥控命令(next/prev/pause/jump/nav)，nav/select/back 用 `postMessage` 转发进 iframe。
- **`tools/optic_ble.py`**：**BlueZ D-Bus GATT 外设**(设备名 `OPTIC HUD`) + localhost SSE 桥。BLE Write 命令字节 → CommandBus → SSE → rotator.html。含 Wi-Fi 扫描/配网/状态三个 characteristic。
- **`tools/net_provision.py`**：封装 `nmcli` 的 Wi-Fi 扫描/连接/写 MQTT 配置。
- **`tools/status_bus.py`**：全局 `STATUS` 单例(深拷贝分发 + 订阅回调)。
- **`tools/optic_share.py`**：**HTTPS(:8443)静态分享**——因 Web Bluetooth 要求安全上下文，用自签证书让手机能打开 remote.html。
- **`tools/deploy_a7z.py`**：paramiko SFTP 部署 + systemd 安装 + 停 ar-hud + 起 optic 三服务 + scrot 截图。
- **`tools/audit.py`**：规范自检(P0/P1/P2)，正则扫 HTML 里禁用样式(linear/radial-gradient、backdrop-filter、hover/active/focus、text-shadow、overflow scroll 等)与安全区/字号/字重。

## 4. 关键文件清单

| 路径(相对仓库根) | 作用 |
|------------------|------|
| `a7z_ar/_archive/AR_hud/BSD/bsd_uart.py` | AT6010 HCI→USB-CDC 文本 `BSD:{count};...`，主采集固件 |
| `a7z_ar/_archive/AR_hud/BSD/bsd_ble.py` | AT6010→BLE NUS `0xBD` 通知包，含广播/notify 看门狗 |
| `a7z_ar/_archive/AR_hud/BSD/bsd_bridge.py` | 精简桥接，stdout `BSD:<n>;r,a,v,id`，校验失败回退重找帧 |
| `a7z_ar/_archive/AR_hud/BSD/bsd_radar.py` | MS60-3015 方案(帧头 AA55/命令 06A2/14B 定长) |
| `a7z_ar/_archive/AR_hud/BSD/bsd_monitor_linux.py` | Fedora curses TUI 上位机，威胁/分区分级 |
| `a7z_ar/_archive/AR_hud/HUD/XRHUD/esp32_hud_sender/main.py` | XRHUD ESP32 BLE 服务端 + 27 步导航脚本 |
| `a7z_ar/_archive/AR_hud/HUD/XRHUD/app/.../BleManager.kt` | Android 连 XR_HUD_ESP32，notify+轮询双保险 |
| `a7z_ar/_archive/AR_hud/HUD/XRHUD/app/.../HudView.kt` | 800×480 逻辑坐标 HUD Canvas 绘制 |
| `a7z_ar/_archive/AR_hud/BsdApp/app/.../ble/BleManager.kt` | 连 BSD-Radar，解析 0xBD，notify 超时看门狗 |
| `a7z_ar/_archive/AR_hud/BsdApp/app/.../model/BsdData.kt` | BsdTarget/zone(±13°)/threat(8/20m)/speedKmh |
| `a7z_ar/_archive/AR_hud/BsdApp/app/.../ui/components/RadarCanvas.kt` | 扇形雷达可视化(FOV40°/30m/扫描线) |
| `a7z_ar/_archive/AR_hud_linux/ar_hud_linux/hud_data.py` | HudData+SharedState+文本包解析(含 LAT/LON/BRG) |
| `a7z_ar/_archive/AR_hud_linux/ar_hud_linux/ble_receiver.py` | bleak 客户端连 XR_HUD_ESP32 |
| `a7z_ar/_archive/AR_hud_linux/ar_hud_linux/tile_map.py` | OSM 瓦片 Web 墨卡托渲染器 |
| `a7z_ar/_archive/AR_hud_linux/ar_hud_linux/demo_source.py` | 27 步脚本回放 + lat/lon 插值 |
| `a7z_ar/_archive/AR_hud_linux/ar_hud_linux/main.py` | pygame 主循环，SDL 驱动回退链 |
| `a7z_ar/_archive/AR_hud_linux/tools/download_tiles.py` | 晋江区域 OSM 瓦片下载器(zoom12-16) |
| `a7z_ar/_archive/AR_hud_linux/systemd/ar-hud.service` | DP-Alt sysfs 序列 + Conflicts=smart-home |
| `a7z_ar/_archive/AR_hud_linux/systemd/dp-hotplug-watcher.sh` | Type-C 伙伴轮询 → 重启 ar-hud |
| `a7z_ar/_archive/AR_hud_slint/src/main.rs` | Slint 初始化 + demo/clock 线程 |
| `a7z_ar/_archive/AR_hud_slint/src/demo.rs` | 6 代表步 demo 回放 |
| `a7z_ar/_archive/AR_hud_slint/ui/hud.slint` | Slint 声明式 HUD UI |
| `a7z_ar/_archive/optic-home-hud/rotator.html` | Chromium kiosk 5 屏轮播 + SSE 遥控桥 |
| `a7z_ar/_archive/optic-home-hud/tools/optic_ble.py` | BlueZ D-Bus GATT 外设 + SSE + Wi-Fi 配网 |
| `a7z_ar/_archive/optic-home-hud/tools/net_provision.py` | nmcli Wi-Fi 扫描/连接/写 MQTT conf |
| `a7z_ar/_archive/optic-home-hud/tools/optic_share.py` | HTTPS:8443 自签证书静态分享(Web Bluetooth) |
| `a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py` | paramiko 部署 kiosk+ble+share |
| `a7z_ar/_archive/optic-home-hud/tools/audit.py` | AR 家居设计规范 P0/P1/P2 自检 |
| `a7z_ar/_archive/optic-home-hud/service/optic-*.service` | kiosk / BLE / share 三个 systemd 单元 |

## 5. 协议与数据格式

### 5.1 XRHUD 导航文本协议(BLE/UTF-8，一行一包)

```
HR:72;SPD:35;DEST:公司;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n
```

字段：`HR`心率(int)、`SPD`速度km/h(int)、`DEST`目的地、`TIME`剩余时间、`DIST`剩余距离、`LOC`当前位置、`TURN`转向、`TDIST`距下一转向距离、`LS`/`RS`左/右转向灯(0/1)。
`TURN` 取值：`L`左转/`R`右转/`S`直行/`U`掉头/`SL`稍左/`SR`稍右/`N`无。
Linux 扩展(可选，驱动瓦片视口)：`LAT:24.5005;LON:118.6400;BRG:90.0\n`

- **BLE Service UUID**：`4fafc201-1fb5-459e-8fcc-c5c9c331914b`
- **Characteristic UUID**：`beb5483e-36e1-4688-b7f5-ea07361b26a8`(READ|NOTIFY)
- **CCCD**：`00002902-...`；设备名 `XR_HUD_ESP32`；广播间隔 100 ms；发包 2 Hz。

### 5.2 AT6010 HCI 雷达帧(UART，921600)

```
帧: 5A | LEN | TYPE(0x07) | payload | CHECK
BSD payload(TYPE=0x07): u16 obj_num + u16 reserved + [s8 range_m, s8 angle_deg, s8 velo_ms, u8 id] × obj_num
```

- 魔数 `FRAME_MAGIC=0x5A`，`BSD_TYPE=0x07`，`HEADER_SIZE=3`(MAGIC+LEN+TYPE)，目标结构 4 字节。
- 校验 `CHECK = sum(frame[:-1]) & 0xFF`；`total = 3 + LEN + 1`。
- 目标解包格式串 `"bbbB"`(s8,s8,s8,u8)；从 offset=4 起(跳过 reserved u16)。
- 使能命令：`58 D1 01 01 2B 01`。

### 5.3 MS60-3015 帧(bsd_radar.py，UART 115200)

```
帧(14B定长): AA55 | 06A2(命令) | 长度2B | 数据6B | CRC1B
```
- CRC = 所有字节之和低 8 位；`distance = uint16_le * 0.01 m`；`angle = int16_le * 0.01 °`。

### 5.4 BSD BLE 通知包(bsd_ble.py → BsdApp)

```
[0xBD][count:u8][r:s8, a:s8, v:s8, id:u8] × count
```
- 魔数 `0xBD`(BsdApp 校验 `data[0]!=0xBD` 丢弃)，count 上限 20(受 MTU 限制，BsdApp 请求 MTU=64)。
- **BLE = Nordic UART Service(NUS)**：Service `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`；TX(notify)`6E400003-...`；RX(write)`6E400002-...`；设备名 `BSD-Radar`；广播间隔 150 ms；notify 周期 150 ms；目标 800 ms 过期。

### 5.5 BSD 文本上报(串口/上位机)

```
bsd_uart.py:   BSD:{count};r,a,v,id;...        (150 ms)
bsd_ble.py:    BSD:{count}:{C|D};r,a,v,id;...  (C=BLE已连 D=未连)
bsd_bridge.py: BSD:<n>;r,a,v,id;...            (n=0 为心跳)
```
- 上位机语义：`threat = 2 if r<8 else 1 if r<20 else 0`；`zone = L if a<-13 else R if a>13 else C`。

### 5.6 OPTIC 家居 BLE GATT(optic_ble.py)

- Service `12345678-1234-5678-1234-56789abcdef0`；设备名 `OPTIC HUD`；广播 MinInterval=100ms/MaxInterval=150ms(payload≤31 字节，丢弃 tx-power)。
- 命令 char `...def1`(write/write-without-response)：单字节命令表
  `0x00 prev / 0x01 next / 0x02 pause / 0x03 resume`；
  `0x10..0x14` jump 到 MAIN/SCENE/DEVICE/OVERVIEW/BATHROOM；
  `0x20 up / 0x21 down / 0x22 left / 0x23 right / 0x24 select / 0x25 back`。
- Wi-Fi 扫描 char `...def2`(write/notify，返回逐条 `{ssid,rssi,sec,current}` JSON + `{done,count}`)。
- Wi-Fi 配置 char `...def3`(write，JSON `{ssid,psk,mqtt_host,mqtt_port,mqtt_user,mqtt_pass}`)。
- 状态 char `...def4`(read/notify，返回 `STATUS.snapshot()` JSON，截断 512 字节)。
- 本地 SSE：`http://127.0.0.1:8088/events`(仅绑 127.0.0.1，keepalive 15 s)。
- HTTPS 分享端口 :8443；MQTT 默认 :1883。

## 6. 数据流与工作流程

### 6.1 骑行 HUD 链路(XRHUD / AR_hud_linux / AR_hud_slint)

1. ESP32 采集心率/速度/导航/转向灯(或回放 27 步脚本)，2 Hz 组 `HR:...;RS:1\n` 文本包。
2. ESP32 BLE 广播 `XR_HUD_ESP32`，Android/Linux/Slint 端扫描并连接。
3. 中央端订阅 notify(Android 额外 500ms 轮询兜底)，逐行解析入 `HudData/SharedState`。
4. 显示层渲染：Android=800×480 Canvas；Linux=OSM 瓦片背景+覆盖层；Slint=1920×1080 软件渲染。
5. Linux/Slint 用 `LAT/LON`(或插值)驱动瓦片视口平移。

### 6.2 BSD 盲区雷达链路

1. 60GHz 雷达仅在有目标时经 UART(921600)吐 AT6010 HCI 帧到 ESP32-S3(GPIO10/11)。
2. ESP32 `AT6010Parser` 切帧校验 → `TargetCache`(800ms 过期) → 二选一输出：
   - USB-CDC 文本 `BSD:{count};r,a,v,id`(给 Linux/Fedora 上位机)。
   - BLE `0xBD` 二进制包(给 Android BsdApp)。
3. 消费端计算 zone(±13°)/threat(8m/20m) 并可视化(扇形雷达 / TUI)。

### 6.3 OPTIC 家居 HUD 链路

```mermaid
flowchart LR
  phone["手机 Web Bluetooth"] -->|"BLE Write 命令字节"| ble["optic_ble.py<br/>BlueZ D-Bus GATT"]
  ble -->|"CommandBus"| sse["SSE 127.0.0.1:8088"]
  sse -->|"EventSource"| rot["rotator.html<br/>Chromium kiosk"]
  rot -->|"postMessage"| screens["screens/*.html 4屏"]
  qsm["qsm368 RK3568<br/>mosquitto :1883"] -->|"MQTT optic/snapshot,delta"| bridge["mqtt_bridge.py"]
  bridge -->|"SSE"| rot
  phone -->|"BLE Write Wi-Fi 配置"| ble
  ble -->|"nmcli"| net["net_provision.py"]
```

## 7. 关键技术与攻坚

1. **A7Z USB-C DP-Alt 上不了屏(HPD 不触发)**
   - 根因：Allwinner A733 BSP 的 USB-C→DP-Alt 通路即使插了 DP 显示器也不可靠地拉 HPD，`card0-DP-1/status` 不可信；BSP 的 SBU mux 胶合逻辑坏了导致 AUX 链路训练超时。
   - 解决：systemd `ExecStartPre` 四步 sysfs 序列——① `echo on > card0-DP-1/status` 强制暴露内建 fallback 模式表(含 1920x1080@60)；② `bypass_training=1` 跳过 AUX 链路训练；③ `hpd_mask=0x11` 伪造 HPD-assert 位让 eDP 状态机脱离 Plugout；④ `src_max_rate_debug=540` 对齐 HBR2。`ExecStopPost` 复位这些位。

2. **pygame/SDL2-KMSDRM 在 A7Z 跑成 offscreen**
   - 根因：板子的 IMG BXM 专有 EGL 栈与 SDL2 KMSDRM 后端不兼容，`main.py` 驱动回退链最终落到 `offscreen`，无像素上屏。
   - 解决：改用 `AR_hud_slint`(Slint `renderer-software` 纯软件光栅，`backend-linuxkms-noseat` 直接开 `/dev/dri/card0`)，绕开 EGL。这是从 pygame→Slint 迭代的根本动因。

3. **DP 热插拔无 udev 事件**
   - 根因：HPD 不可信，桌面那套 udev+显示管理器的热插拔自动化在这块板上不成立。
   - 解决：`dp-hotplug-watcher.sh` 轮询 Type-C 伙伴 `port0-partner` + altmode `active=yes` + DRM `status=connected`，在进入「DP-attached」态时 `systemctl restart ar-hud.service` 让其 ExecStartPre 重跑 DP 修复并抓新模式表。

4. **单 DRM master 竞争**
   - 根因：ar-hud 与 smart-home 都要 `/dev/dri/card0` 的 DRM master，互斥。
   - 解决：systemd 单元声明 `Conflicts=smart-home.service`，切换自动化；optic 部署脚本也先 `systemctl stop ar-hud`。

5. **BLE notify 丢失/连接句柄漂移(ESP32 NimBLE 端)**
   - 根因：NimBLE 的 `conn_handle` 从 1 起且断连后会漂移，`gatts_notify` 用旧句柄失败。
   - 解决(`bsd_ble.py`)：缓存 `_active_handle`，失效时探测句柄 1..6；连续 20 次(~3s)失败置 `_needs_advertise` 重新广播；另加 5 s 广播看门狗。

6. **Android GATT 并发卡死 / notify 不稳**
   - 解决(XRHUD `BleManager.kt`)：`gattQueue` 串行化所有 GATT 操作；notify 之外再 500 ms 轮询读作双保险；断开 3 s 重扫。BsdApp 侧则用 8 s→3s notify 超时看门狗自动 disconnect+重连(`connect()` 前反射调用 `BluetoothGatt.refresh()` 清缓存)。

7. **Web Bluetooth 安全上下文限制**
   - 根因：`navigator.bluetooth` 要求安全上下文，LAN 明文 http:// 不算。
   - 解决：`optic_share.py` 用 openssl 自签证书(SAN 含 `IP:192.168.3.203`)在 :8443 提供 HTTPS，手机 remote.html 才能用 BLE。

8. **BLE 广播 payload 超 31 字节**
   - 解决(`optic_ble.py`)：128-bit UUID 占 18 字节，加 flags(3)+9 字符名(~11)≈30 字节，主动丢弃 tx-power 以不越界。

9. **AR 家居设计规范强约束 + 自动核查**
   - 解决：`audit.py` 用正则把「禁用样式」做成 P0 检查(gradient/backdrop-filter/hover/active/focus/text-shadow/overflow scroll)+ 安全区/字号≥20px/字重≤500/交互密度上限，交付要求 4 屏 P0=0。

## 8. 部署 / 运行 / 状态

### 8.1 目标板与账号
- A7Z：IP **192.168.3.203**，用户 **radxa**，密码 **radxa**(deploy 脚本硬编码)。

### 8.2 AR_hud_linux
- `rsync` 到 `/opt/ar-hud-linux/`，`pip3 install bleak`，装 `ar-hud.service`。
- `systemctl disable --now smart-home && systemctl enable --now ar-hud`(共享 DRM master)。
- 运行：`python3 -m ar_hud_linux.main --demo --ble --fullscreen --no-cursor`。开发：`--windowed --size 1280x720`；`+/-` 缩放。
- 前置：BSP DTB `altmode@0 vdo` 修复(`/etc/kernel/postinst.d/zz-fix-typec-dp-vdo`)。
- **现状注记**：因 SDL2-KMSDRM offscreen 问题，此路在 A7Z 上实际不出画面，已被 Slint 版取代(源码明确写明 offscreen 兜底以让热插拔逻辑存活)。

### 8.3 AR_hud_slint
- 板上原生编译最省事：`cargo build --release` → `target/release/ar-hud`；`SLINT_BACKEND=linuxkms ./ar-hud` 验证 DP-1 输出。
- 交叉编译可选(`aarch64-unknown-linux-gnu` + Ubuntu22.04 arm64 sysroot)。
- systemd `ar-hud.service`(与 linux 版同 DP-Alt 序列 + `Conflicts=smart-home`)，日志 `journalctl -u ar-hud -f` / `/var/log/ar-hud.log`。

### 8.4 optic-home-hud
- `python tools/deploy_a7z.py`：SFTP 到 `/usr/share/optic-hud/` → 装 optic-hud/optic-ble/optic-share 三单元 → 停 ar-hud → 起三服务 → scrot(`DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0`)。
- `optic-hud.service`：Chromium `--kiosk --use-gl=egl --start-fullscreen --no-sandbox` 打开 rotator.html，绑 `graphical.target`(After lightdm)，`Restart=on-failure RestartSec=3`。
- `optic-ble.service`：`Requires=bluetooth.service`，`ExecStartPre` btmgmt connectable/advertising on。
- 自检：`python tools/audit.py`，交付证明 4 屏 P0=0/P1=0/P2=0。版本 v2.4.1，提交日 2026-05-26。
- 已知限制：apt 已切阿里云源；Chromium 需 `libnss3/libnspr4/fonts-liberation`(deploy 不装依赖)；瓦片旋转(bearing)未实现(北向上)；MQTT/mqtt_bridge.py 属另一 spec，缺失时 optic_ble 静默等待。

### 8.5 ESP32 端
- MicroPython：上传对应脚本为 `main.py` 重启自运行(XRHUD)或直接跑 bsd_*.py。BSD 采集端 USB-CDC 或 BLE 二选一。
