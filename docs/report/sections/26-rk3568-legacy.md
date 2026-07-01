# RK3568 legacy UI + GT911 触摸驱动 + Ubuntu 移植

> 子系统 ID：`rk3568-legacy`
> 仓库根：`E:/2026socgit`
> 覆盖目录：`smart-home-ui/`、`touch-driver/`、`ubuntu-port/`

## 1. 概述

本子系统是「智能骑行头盔 + AR + 手套 + 智能家居 + 4G 语音」融合平台里的
**智能家居控制面板平面（legacy）** 及其运行载体的完整落地方案，由三块彼此
咬合的工程组成：

- **`ubuntu-port/`** —— 把移远 **QSM368ZP-WF（RK3568）** 开发板从原厂
  Buildroot 切换为 **Ubuntu 22.04 (jammy) arm64**，产出一整套可直接烧录的
  镜像（loader / uboot / boot / misc / rootfs），使任意一块同型号空板可
  「一次性烧好」。这是所有上层 UI 的运行基座。
- **`touch-driver/`** —— 解决 QSM368ZP 板 **GT911 电容触摸内核 IRQ 不触发**
  的用户空间触摸方案（500 Hz I²C 直接轮询 或 evdev 旋转中继 → uinput 注入）。
- **`smart-home-ui/`** —— 运行在该板上的 **Flutter / flutter-pi** 智能家居
  控制 UI（800×1280 LVDS，旋转成横屏），配套一个跑在 Raspberry Pi 5 上的
  **FastAPI 后端**（REST + WebSocket）。

**角色与定位：** 此平面是系统的「家居侧交互终端」。它与头盔/AR/手套等骑行
穿戴平面解耦，通过局域网 REST/WebSocket 与 Pi5 家居后端通信。

**重要状态标记（deprecation）：** `smart-home-ui/` 的 **Flutter 实现已停止
维护并归档**（`DEPRECATED.md`，日期 2026-04-18）。原因是 Flutter 在
Mali G52 上性能不足（Gaussian blur / drop-shadow fill-rate 昂贵、透明卡片
overdraw 严重、flutter-pi 的 atomic commit 链路无法稳定命中 64Hz vblank，
实测约 20fps）。继任项目 **`smart-home-slint/`**（Rust + Slint 1.16 +
FemtoVG OpenGL ES 2.0）实测 62.97fps 平均、CPU 12% 空闲、内存 ~105MB
（原 Flutter 约 180MB）。相应地，`touch-driver/` 也标注「仅旧 UI 栈需要」：
现行 Slint UI 经 linuxkms 后端直接读输入设备，与本触摸服务冲突，
`smart-home.service` 已声明 `Conflicts=gt911-touch.service`。

因此本章节记录的是一套「历史价值 + 运行基座」双重身份的子系统：Ubuntu 移植
镜像与 GT911 触摸方案仍是现役基座，Flutter UI 与后端契约作为设计/接口参考
保留。

## 2. 硬件与平台

### 2.1 SoC / 板卡摘要（QSM368ZP-WF）

| 项 | 参数 |
|---|---|
| SoC | Rockchip **RK3568**，4×Cortex-A55 @ 2.0 GHz |
| GPU | Mali **G52** |
| NPU | 1 TOPS（RKNN） |
| 存储 | 32 GB eMMC + 2 GB LPDDR4X |
| 无线 | WiFi 5（**RTL8821CS**）+ BT 4.2 |
| 显示 | HDMI 2.0 / **LVDS 1280×800** / MIPI DSI 1920×1080 |
| 网络 | 千兆以太网（**YT8531C** PHY） |
| 扩展 | Mini-PCIe（走 USB2，可插 EC200U/EC200A LTE）+ (U)SIM |
| 摄像头 | 2× MIPI CSI |
| 测试板号 | QSM368ZP-WF **v2.1**（120×100×22.25 mm，12V/5A） |
| 内核 | Linux **4.19.232**（Quectel BSP `rk3568_linux_r60_v1.3.2`） |
| rootfs | Ubuntu **22.04.4 LTS** arm64 |
| 上游资料 | <https://github.com/quectel-smart/QSM368ZP-WF> |

面板实际走 **LVDS 1280×800**，物理竖装为 **800×1280 portrait**，UI 通过
flutter-pi `-o landscape_left` 旋转 90° 成逻辑 1280×800 横屏。

### 2.2 GT911 触摸控制器引脚 / I²C

| 项 | 值 | 来源 |
|---|---|---|
| I²C 总线 | `/dev/i2c-4`（I2C bus 4） | `gt911-fast.c` / `gt911-poll.py` |
| I²C 7 位从地址 | **0x14** | 同上 |
| 状态寄存器 | **0x814E**（buffer status，bit7=ready，低 4 位=触点数） | 同上 |
| 触点基址 | **0x8150**（point base，每触点 8 字节） | 同上 |
| Product ID 寄存器 | **0x8140**（读 4 字节，前 3 为 ASCII 型号，如 "911"） | 同上 |
| RESET 引脚 | **GPIO 42**（内核 Goodix-TS 管理；unbind 会泄漏该 GPIO） | README / poll 脚本注释 |
| 最大触点数 | 5 | `MAX_POINTS` |
| 原始坐标域 | 横屏 x∈[0,1280], y∈[0,800] | poll 脚本 |
| 目标坐标域 | 竖屏 x∈[0,800], y∈[0,1280] | poll 脚本 |

**GT911 单触点字节格式（0x8150 起，8 字节/点）：**
`track_id(1) + x_lo(1) + x_hi(1) + y_lo(1) + y_hi(1) + size_lo(1) + size_hi(1) + reserved(1)`。
`raw_x = p[1] | (p[2]<<8)`，`raw_y = p[3] | (p[4]<<8)`（小端）。

### 2.3 关键 GPIO / 硬件点位（板级）

| 名称 | 位置 / 值 | 用途 |
|---|---|---|
| BOOT 开关 | **S1201**（ON 进 LOADER 模式） | 烧录 |
| Type-C OTG | **J0302** | 烧录时接 PC |
| Mini-PCIe | **J0701**（走 USB 2.0，非 PCIe） | LTE 模块（EC200U/EC200A） |
| LTE 电源 LED | **D0705** | 判模块上电 |
| LTE 网络 LED | **D0706** | 判模块联网 |
| 调试串口 | **UART2**，引出 **J1201** 测试点，TTL 3.3V，**115200 8N1** | 首次烧录排错 console |
| PWRKEY 长按 | `PWR_HLD: 0,0,A,0,1`（bank0/group0/pinA/pol0/hold=1s） | parameter.txt |
| GPU devfreq | `/sys/class/devfreq/fde60000.gpu/governor` | perf-governor |
| NPU devfreq | `/sys/class/devfreq/fde40000.npu/governor` | perf-governor |
| DRM card0 | 显示（flutter-pi 必须 pin `--drm-fd 3 3</dev/dri/card0`） | 部署脚本 |
| DRM card1 | NPU（误抓会退回 llvmpipe 软件渲染，黑屏） | README 排错 |

### 2.4 后端 / 网络主机

| 主机 | 地址 | 角色 |
|---|---|---|
| Pi5 家居后端 | **192.168.6.187:8765**（SSH 别名 `pi5`） | FastAPI REST + WebSocket |
| 构建服务器 | `build413` = **10.24.79.1:2424**，用户 `eea`（Flutter SDK + flutterpi_tool） | 交叉编译 |
| 目标板 | `qsm368` = **192.168.6.195**，用户 `root`（默认密码 `root`） | 运行 flutter-pi |
| MQTT/HA（可选） | 例：broker `192.168.6.1:1883`，HA `192.168.6.10:8123` | 真实设备接入 |

## 3. 软件架构与关键模块

### 3.1 touch-driver（GT911 用户空间触摸）

内核 `goodix-ts` 在本板 probe 成功、`/dev/input/event*` 也创建成功，但触屏
无任何事件输出，根因是 **TP_INT 信号极性与原理图标注不一致**（换 IRQ
trigger flag、改 GPIO 上拉、调 DTS interrupt-parent 全部无效）。于是走用户
空间方案。仓库里存在**两代实现**：

**第一代（直接 I²C 轮询，`touch-driver/gt911-fast.c` + `touch-driver/gt911-poll.py`）：**
- `gt911-fast.c`：C 高速轮询器。打开 `/dev/i2c-4`，`I2C_SLAVE_FORCE=0x14`，
  循环读 0x814E 状态 + 5 点数据（`1 + 5*8` 字节），`nanosleep 2ms`（**500 Hz**
  上限），解析后按 `"count x1 y1 x2 y2 …\n"` 写入 FIFO（默认 `/tmp/touch.fifo`，
  `mkfifo` 0666）；触点释放写 `"0\n"`；每帧读后写 0 清 0x814E 状态位。
  坐标变换（横屏→竖屏，swap + mirror X）：`sx = 800 - raw_y`（裁剪 0..800），
  `sy = raw_x`（裁剪 0..1280）。
- `gt911-poll.py`（本目录版本）：纯 Python I²C 轮询，直接把触摸经 `/dev/uinput`
  注入为 evdev 多点触摸。`time.sleep(0.01)`（100 Hz）。**注意其 emit 用
  `struct.pack("<IIHHi", …)` 为 16 字节**——这是 64 位内核下 24 字节
  `input_event` 的一个历史 bug（见 §7）。

**第二代（evdev 旋转中继，`smart-home-ui/target-files/usr-local-bin/gt911-poll.py`）：**
这是**现役上板版本**，思路彻底反转：不再抢 I²C，而是让内核 `goodix-ts`
继续拥有芯片（GPIO/reset/scan/电源状态由内核正确管理），本脚本仅做
**「横屏 evdev → 竖屏 evdev」的旋转中继**：
- `find_source_event_path("goodix-ts")`：遍历 `/proc/bus/input/devices`
  找内核触摸设备的 `/dev/input/eventN`（早启动最多等 30 s）。
- `EVIOCGRAB=0x40044590` 对源设备 **独占抓取**，使 flutter-pi 只能看到本
  中继输出的竖屏 uinput 设备（名 `gt911-poll-touch`，BUS_I2C=0x18，
  vendor 0xDEAD product 0xBEEF）。
- **正确的 24 字节事件格式** `EV_FMT="<qqHHi"`（`long sec, long usec, u16
  type, u16 code, s32 value`），且 `assert EV_SIZE==24`。
- 旋转由 3 个可调常量决定：`SWAP_AXES=True / MIRROR_X=True / MIRROR_Y=False`
  （QSM368ZP-WF 的工作组合）。映射：`px = 800 - ly`（短轴镜像），`py = lx`。
  即内核 ABS_X→本 ABS_Y、内核 ABS_Y→本（镜像）ABS_X，无状态。
- 对 8 种可能（4 旋转×2 镜像）预留调音，`touch-rotation-tuner.sh` 可现场
  sed 改常量并重启服务逐一试。

`gt911-touch.service`：`Type=simple`，`ExecStart=/usr/bin/python3
/usr/local/bin/gt911-poll.py`，`Restart=always / RestartSec=3`，
`After=multi-user.target`。

### 3.2 smart-home-ui / Flutter 客户端（`lib/`）

| 文件 | 职责 |
|---|---|
| `lib/main.dart` | 全部 widget（侧栏、Home、场景、活动时间线、通知横幅、锁屏/屏保）。刻意单文件，每个顶层 widget < ~200 行 |
| `lib/data.dart` | `HomeRepository` + Device/Room/Scene 领域模型；`_onPush` 处理 WebSocket 帧；不含 widget import 以保持可测 |
| `lib/api.dart` | REST + WebSocket 客户端，`apiBaseUrl` 默认 `http://192.168.6.187:8765`（可 `--dart-define=API_BASE=` 覆盖）；wire 类型镜像后端 Pydantic；WS 断开 2 s 自动重连并重吃全量快照 |
| `lib/theme.dart` | `AppColors` / `AppMetrics`（iOS 暖色 pastel），是 Slint 主题的 source of truth |
| `lib/shadow_cache.dart` | 阴影缓存（Mali G52 fill-rate 优化） |
| `pubspec.yaml` | Flutter 依赖：`http`、`web_socket_channel` |

UI 功能面：Home（磨玻璃侧栏、实时时钟+中文星期、收藏行、8 张传感器卡
室温/湿度/实时功耗/今日用电/PM2.5/CO₂/TVOC/空气综合、AQ 建议横幅、3 列
设备网格）、场景（点激活/长按看详情）、活动时间线（50 条环形缓冲 + 分类
过滤）、通知横幅（顶部下滑，4 s 自动消失）、能耗/自动化/安防/设置、
高级锁屏屏保（7 套时段渐变、6 s 呼吸辉光、夜间星空、196pt 分屏时钟、
天气英雄卡、上滑唤醒）。

### 3.3 smart-home-ui / FastAPI 后端（`backend/`，跑在 Pi5）

| 文件 | 职责 |
|---|---|
| `smart_home_backend/main.py` | FastAPI app + 路由 |
| `smart_home_backend/state.py` | **StateStore**（单一真相源）：每次 mutation 写 JSON + 向所有 WS 客户端广播；`load()` 里做 driver 路由 |
| `smart_home_backend/models.py` | Pydantic wire 类型（`Field(alias=...)` 输出 camelCase） |
| `smart_home_backend/seed.py` | 默认 rooms/devices/scenes/automations/favorites/music_catalog |
| `smart_home_backend/config.py` | `devices.yaml` 加载器（缺 pyyaml / 格式错都优雅回退纯模拟） |
| `smart_home_backend/drivers/` | `InMemory` / `Mqtt`（z2m/tasmota/ha-discovery/custom）/ `Hass` REST 驱动，及 `bluetooth.py`、`ec200u_sensor.py`、`mqtt_dslamp.py`、`wifi.py`、`xiaomi.py`、`_legacy.py` |

后端设计要点：开箱即全模拟（传感器 5 s tick 漂移、天气 30 s、音乐 1 s
ticker）；投放 `devices.yaml` 后逐设备/逐指标从模拟切真实，**无需改
Python**；未知设备保持模拟（部分配置即合法配置）；单进程共享一个
`_MqttBus`（连接池 + 5 s 重连回订 + `+`/`#` 通配 + SIGTERM 干净关闭）。

### 3.4 board-services（板上运行时服务，`smart-home-ui/board-services/`）

- `cam-mjpeg-server.py`：RK3568 CSI 摄像头 → MJPEG HTTP 服务。GStreamer
  管线向 **RKCIF** V4L2 驱动直接要 `video/x-raw,format=NV12`，让 CIF 硬件
  在片内做 Bayer→YUV（相比软件 `bayer2rgb` 从 ~100% 单核降到 ~5%）；Python
  层扫 JPEG SOI/EOI（0xFFD8..0xFFD9）分发。端点：`/stream`
  (`multipart/x-mixed-replace`)、`/snapshot`、`/health`。默认 320×240@5fps，
  端口 **8090**，整链 CPU < 10%。
- `perf-governor.service`：开机 one-shot 把所有 `cpu*/cpufreq/scaling_governor`、
  GPU/NPU devfreq governor 钉到 `performance`（默认 `simple_ondemand` 太慢，
  Mali G52 停在 200MHz 而 raster 线程要 800MHz 导致掉帧；板子市电供电可接受）。

## 4. 关键文件清单

| 路径 | 作用 |
|---|---|
| `touch-driver/gt911-fast.c` | 第一代 C 500Hz I²C 轮询器 → FIFO |
| `touch-driver/gt911-fast` | 上者的 aarch64 已编译产物 |
| `touch-driver/gt911-poll.py` | 第一代纯 Python I²C 轮询 → uinput（含 16 字节事件旧 bug） |
| `touch-driver/gt911-touch.service` | 触摸 systemd 单元 |
| `touch-driver/README.md` | 触摸方案总述 + 弃用状态说明 |
| `smart-home-ui/target-files/usr-local-bin/gt911-poll.py` | **现役** evdev 旋转中继（EVIOCGRAB + 24 字节事件） |
| `smart-home-ui/tools/deploy.sh` | build413 交叉编译 → 拉包 → tar-over-ssh 推板 → 重启 |
| `smart-home-ui/tools/touch-rotation-tuner.sh` | 现场 sed 改 SWAP/MIRROR 常量并重启逐一试旋转 |
| `smart-home-ui/tools/install-service.sh` | 安装 `smart-home.service` 自启 |
| `smart-home-ui/tools/sync-target-files.sh` | 推 `target-files/*` 到板对应绝对路径并重启 gt911-touch |
| `smart-home-ui/tools/smart-home.service` | flutter-pi systemd 单元 |
| `smart-home-ui/Makefile` | run/deploy/restart/log/tune-1..4 快捷入口 |
| `smart-home-ui/lib/{main,data,api,theme,shadow_cache}.dart` | Flutter 客户端源码 |
| `smart-home-ui/backend/` | Pi5 FastAPI 后端（含 drivers/、devices.yaml.example、deploy.sh、两个 service） |
| `smart-home-ui/board-services/` | cam-mjpeg-server.py / cam-mjpeg.service / perf-governor.service |
| `smart-home-ui/DEPRECATED.md` | Flutter→Slint 弃用记录（2026-04-18） |
| `ubuntu-port/images/` | 可烧录小文件：parameter.txt / loader / uboot.img / boot.img / misc.img / 8821cs.ko / SHA256SUMS |
| `ubuntu-port/scripts/` | setup-ubuntu / build-uboot-kernel / install-quectel-components / build-quectel-apps / pack-rootfs |
| `ubuntu-port/docs/RESTORE_GUIDE.md` | 烧录恢复步骤 + 勾选表 + 串口 |
| `ubuntu-port/docs/PARTITION_LAYOUT.md` | parameter.txt 逐字段解读 |
| `ubuntu-port/docs/KNOWN_ISSUES.md` | GT911 IRQ / DSI1 / persist 等 8 坑 + 决策日志 |
| `ubuntu-port/docs/BUILD_FROM_SDK.md` | 从 SDK 重建全流程 |
| `ubuntu-port/services/` | rtk-bt.service / rtl-wifi-reload.service |

## 5. 协议与数据格式

### 5.1 GT911 I²C 帧（字节级）

- 读状态：向 0x814E 写 2 字节地址（大端），读 1 字节；`ready=(s>>7)&1`，
  `count=s&0x0F`。
- 读触点：0x8150 起，每点 8 字节（见 §2.2）。
- 清状态：向 0x814E 写单字节 `0x00`（每帧处理后必做，否则芯片不更新）。
- 芯片验活：读 0x8140 4 字节，前 3 字节 ASCII（"911"）。

### 5.2 触摸中继坐标变换

```
源（内核 goodix-ts，横屏）: lx∈[0,1280], ly∈[0,800]
汇（本 uinput，竖屏）:      px∈[0,800],  py∈[0,1280]
SWAP_AXES=True, MIRROR_X=True, MIRROR_Y=False:
  px = 800 - ly      (短轴镜像)
  py = lx            (长轴成竖直)
  → 内核 ABS_X → 本 ABS_Y；内核 ABS_Y → 本(镜像) ABS_X
```

uinput 声明的 ABS 上限：ABS_X/ABS_MT_POSITION_X=800，
ABS_Y/ABS_MT_POSITION_Y=1280，ABS_MT_SLOT=9，ABS_MT_TRACKING_ID=65535；
`INPUT_PROP_DIRECT`。

### 5.3 后端 REST（Base `http://192.168.6.187:8765`）

| Method | Path | Body | 返回 |
|---|---|---|---|
| GET | `/api/health` | — | `{"status":"ok","revision":N}` |
| GET | `/api/state` | — | 完整 `Snapshot` |
| GET | `/api/telemetry` | — | telemetry 块 |
| GET | `/api/activity` | — | 活动列表（新→旧） |
| GET | `/api/music` | — | `NowPlaying` |
| POST | `/api/music/command` | `{"command":"play|pause|toggle|next|prev"}` | `NowPlaying` |
| POST | `/api/devices/{id}/toggle` | — | `{"device":DeviceState}` |
| PUT | `/api/devices/{id}/value` | `{"value":float,"turn_on_if_needed":bool}` | `{"device":DeviceState}` |
| POST | `/api/scenes/{id}/activate` | — | `{"scene":Scene}` |
| PUT | `/api/automations/{id}/enabled` | `{"enabled":bool}` | `{"automation":Automation}` |

`device_id` 为点分 ID（如 `living.main_light`）；`scene_id` ∈
`home|away|sleep|theater`。

### 5.4 后端 WebSocket（`ws://192.168.6.187:8765/api/ws`）

只读；连接即收 1 帧 hello 全量快照，之后每 mutation 1 帧。`kind` 判别：

```jsonc
{ "kind":"hello", "snapshot":Snapshot }
{ "kind":"device_update", "revision":42, "room_id":"living", "device":DeviceState }
{ "kind":"scene_activated", "revision":43, "scene_id":"home" }
{ "kind":"telemetry_update", "telemetry":Telemetry }        // 每 5 s
{ "kind":"automation_update", "revision":44, "automation":Automation }
{ "kind":"activity_append", "event":ActivityEvent }
{ "kind":"music_update", "nowPlaying":NowPlaying }
```

`revision` 单调递增，断线重连可比对 `/api/state.revision` 检测漂移。

**核心数据形状（节选）：** `DeviceState{id,name,type(light|ac|tv|curtain|
robot|humi|fan|water|speaker),on,value,min,max,unit,valueLabel}`；
`RoomTelemetry{roomId,temperature°C,humidity%,powerW,dailyKwh,pm25,co2ppm,
voc(0..500),updatedAt}`；`Weather{...,aqi,forecast[3]{label,condition,high,
low,pop}}`；`NowPlaying{title,artist,album,coverColor(0xAARRGGBB),playing,
positionS,durationS}`。

### 5.5 devices.yaml 真实设备接入（Pi5）

查找顺序（首个命中生效）：`$SMART_HOME_CONFIG` → `./devices.yaml` →
`/etc/smart-home-backend/devices.yaml`。可配 `mqtt` / `home_assistant` /
`devices` / `sensors` / `extra_rooms` / `extra_devices`。MQTT 协议：`z2m`
（`{"state":"ON","brightness":200}`）、`tasmota`（裸 `ON`/`OFF` 或整数
调光，`cmnd/…`+`stat/…`）、`ha-discovery`、`custom`。传感器 metric ∈
`temperature|humidity|power_w|daily_kwh|pm25|co2|voc`，支持 `scale*raw+offset`。

### 5.6 parameter.txt 分区表（512B 扇区）

`CMDLINE: mtdparts=rk29xxnand:...`，`MAGIC=0x5041524B`("PARK")，`TYPE=GPT`，
`uuid:rootfs=614e0000-0000-4b53-8000-1d28000054a9`。

| 名称 | 偏移 | 大小 | 说明 |
|---|---|---|---|
| uboot | 0x4000 | 0x2000 / 4MiB | U-Boot |
| misc | 0x6000 | 0x2000 | 启动模式标记 |
| boot | 0x8000 | 0x20000 / 64MiB | kernel+DTB+initramfs |
| recovery | 0x28000 | 0x20000 | **未编译，跳过** |
| **persist** | 0x48000 | 0x10000 / 32MiB | WiFi/BT MAC、PSN、RF 校准；**只读/绝不烧** |
| **nvdata1** | 0x58000 | 0x2000 | modem NV；**绝不烧** |
| **nvdata2** | 0x5a000 | 0x2000 | modem NV 备份；**绝不烧** |
| **backup** | 0x5c000 | 0x10000 | 厂家备份；**绝不烧** |
| rootfs | 0x6c000 | 0xc00000 / **6GiB** | Ubuntu ext4，UUID 见上 |
| oem | 0xc6c000 | 0x40000 | 跳过 |
| userdata | 0xcac000 | `-`(grow) | 首次开机自动扩到 eMMC 末尾 |

## 6. 数据流与工作流程

### 6.1 触摸事件链（现役 evdev 中继）

1. 手指触屏 → GT911 芯片经 I²C 上报（内核 `goodix-ts` 驱动扫描）。
2. 内核在 `/dev/input/event1` 产出 **横屏 1280×800** evdev 事件。
3. `gt911-poll.py`（中继）`EVIOCGRAB` 独占 event1，读 24 字节事件，按
   `SWAP_AXES/MIRROR_X/MIRROR_Y` 旋转为竖屏坐标。
4. 经 `/dev/uinput` 重新发布为 `gt911-poll-touch`（竖屏 800×1280）。
5. flutter-pi 只看到该竖屏设备，坐标与其 `-o landscape_left` 反变换匹配。

### 6.2 家居 UI 数据链

1. flutter-pi 启动 UI，`api.dart` 打开 `ws://192.168.6.187:8765/api/ws`。
2. 后端立即回 hello 全量快照；UI 渲染。
3. 用户点设备 → REST `POST /api/devices/{id}/toggle` → StateStore mutation
   → 写 JSON + 广播 `device_update` 帧 → 所有客户端实时更新。
4. 后端模拟器 5 s tick 推 `telemetry_update`；音乐 1 s ticker 推 `music_update`。
5. 若配了 `devices.yaml`，对应设备/指标的读写落到真实 MQTT/HA，物理设备联动。

### 6.3 交叉编译-部署链

```mermaid
flowchart LR
  ws["工作站 lib/*.dart"] -->|rsync| b413["build413 10.24.79.1:2424"]
  b413 -->|proxychains4 flutterpi_tool build --release --arch arm64| bundle["build/flutter-pi/aarch64-generic/"]
  bundle -->|rsync 拉回| cache[".deploy-cache"]
  cache -->|tar over ssh| board["qsm368 192.168.6.195 /opt/smart_home"]
  board -->|systemctl restart gt911-touch| relay["gt911-poll-touch uinput"]
  board -->|flutter-pi --release --drm-fd 3 -o landscape_left 3</dev/dri/card0| ui["800x1280 LVDS 横屏 UI"]
```

## 7. 关键技术与攻坚

1. **GT911 内核 IRQ 不触发**
   - 问题：`goodix-ts` probe 成功、event 节点建成，但触屏零事件。
   - 根因：TP_INT 信号极性与原理图标注不符；换 trigger flag / GPIO 上拉 /
     DTS interrupt-parent 均无效；原厂 Buildroot 也用类似用户态轮询绕过。
   - 解决：用户空间方案。500 Hz I²C 轮询（`gt911-fast`，单核 <2%）；后演进为
     让内核持有芯片、脚本仅做 evdev 旋转中继（更抗 suspend/resume 与热插拔）。

2. **手动 unbind Goodix-TS 泄漏 GPIO 42 卡死芯片**
   - 问题：早期尝试 unbind 内核驱动改由脚本直接 I²C，重新 bind 报 EBUSY，
     芯片进入只发 0x80 idle 心跳的 wedged 状态。
   - 根因：内核驱动在 unbind 时泄漏 GPIO 42（GT911 RESET 引脚），复位失效。
   - 解决：**绝不 unbind Goodix-TS**；改用 `EVIOCGRAB` 独占 event1 实现隔离
     （无需 unbind）。芯片卡死时唯一恢复是**重启板子**。deploy.sh 与
     smart-home.service 都写死了该红线注释。

3. **64 位内核 uinput 事件 16 vs 24 字节**
   - 问题：第一代 `struct.pack('<IIHHi',…)` emit 为 16 字节，uinput 写入被
     静默丢弃。
   - 根因：64 位 Linux 的 `struct input_event` 是 24 字节（`long sec,long
     usec` 各 8 字节）。旧 bug 被 pygame v8 经独立 FIFO 读触摸、从未真正消费
     uinput 而掩盖。
   - 解决：现役中继用 `EV_FMT="<qqHHi"` 且 `assert EV_SIZE==24`。

4. **触摸旋转 8 种组合的现场标定**
   - 问题：面板竖装 vs 芯片横屏，旋转/镜像组合易错。
   - 解决：抽出 `SWAP_AXES/MIRROR_X/MIRROR_Y` 三布尔常量；
     `touch-rotation-tuner.sh` 现场 sed 改 + 重启逐一试，QSM368ZP-WF 工作组合
     为 **True/True/False**。Makefile `tune-1..4` 覆盖 4 个 SWAP=True 组合。

5. **DSI1 多余 endpoint 令 display-subsystem bind 失败 → 黑屏**
   - 问题：`display-subsystem: failed to bind`，`dwhdmi … parent host bus
     failed`。
   - 根因：本板走 LVDS，但原版 DTS 在 `dsi1/ports/port@0` 挂了指向「虚构
     面板」的多余 `endpoint@N`，新内核 component framework 严格要求所有
     endpoint 完成 bind。
   - 解决：把多余 endpoint `status="disabled"`（保留 DSI1 controller 本身
     `okay` 给 LVDS bridge），并 disable `audiopwmout_diff`/`edp_panel`。
     **绝不能把整个 `&dsi1` controller disable**（会连带丢 LVDS 时钟/复位，
     黑得更彻底）。改动落在 `rk3568-qtl-evb-wf.dtsi`，进当前 `boot.img`。

6. **flutter-pi 抓错 DRM card 退回软件渲染**
   - 问题：黑屏，日志 `llvmpipe`。
   - 根因：flutter-pi 抓到 `/dev/dri/card1`（NPU）。
   - 解决：`--drm-fd 3 -o landscape_left … 3</dev/dri/card0`（不存在
     `--drm-device` 标志）。

7. **Mali GBM/EGL 库被 X11 变体覆盖**
   - 问题：`EGL_BAD_DISPLAY`。
   - 解决：把 `libEGL.so.1.1.0` 等换回 Mali GBM 变体
     （`libmali-bifrost-g52-g2p0-gbm.so`），GLESv2/gbm 同理。

8. **Mali G52 devfreq 爬频慢导致掉帧**
   - 根因：默认 `simple_ondemand` 太慢，GPU 停 200MHz 而 raster 要 800MHz。
   - 解决：`perf-governor.service` 开机把 CPU/GPU/NPU governor 钉 `performance`。

9. **RTL8821CS 需 cfg80211 先加载**
   - 问题：`8821cs.ko` insmod 报 `Unknown symbol`。
   - 解决：`/etc/modules-load.d/wifi.conf` 按序 `cfg80211` 再 `8821cs`。

10. **persist 只读挂载**
    - 根因：persist 存 WiFi/BT MAC、PSN、RF 校准，写入会致下次 WiFi 关联失败
      或 BT pairing key mismatch。
    - 解决：`/etc/fstab` `LABEL=persist /persist vfat ro,noatime,nofail 0 0`；
      烧录时该分区（连同 nvdata1/nvdata2/backup）**绝不勾**，否则不可逆。

11. **RKCIF 硬件 debayer 省 CPU**（board-services）
    - 问题：`bayer2rgb` 软件去马赛克 3264×2448 GRBG 吃满单核。
    - 解决：GStreamer 直接向 RKCIF 要 NV12，硬件片内转换，CPU 从 ~100% 降 ~5%。

12. **Flutter on Mali G52 整体性能不足（导致弃用）**
    - 根因：blur/drop-shadow fill-rate 昂贵、多层透明 overdraw、atomic commit
      无法稳定命中 64Hz vblank，实测 ~20fps。
    - 解决：全量重写 `smart-home-slint/`（Rust + Slint 1.16 + FemtoVG GLES2），
      静态子树 `cache-rendering-hint` 缓存到 GPU 纹理，实测 62.97fps。

（另 KNOWN_ISSUES 还记录：RGA librga 1.10.4 版本字段为空致 `scale_rkrga`
`invalid fence_fd:-1`，规避用软件 scale 接 hw 帧；内核 4.19 未编 tcp_bbr，
BBR 在 VPS 端开即可。）

## 8. 部署 / 运行 / 状态

### 8.1 烧录整机（新板）

1. 下 `images/` 全部小文件 + Release `qsm368zp-ubuntu-2026.04.10` 的
   `rootfs.img.zst`（`zstd -d` 解出 2.8GB），`sha256sum -c SHA256SUMS` 全 OK。
2. RKDevTool **v2.92**；BOOT 开关 **S1201→ON**，Type-C **J0302** 接 PC，
   上电进 LOADER；`下载镜像` 标签加载 parameter.txt。
3. **勾选表**：Loader/Parameter/uboot/misc/boot/rootfs 勾；**persist/nvdata1/
   nvdata2/backup 绝不勾**；recovery/oem/userdata 跳过（userdata 首启 grow）。
4. 执行→BOOT 拨回 OFF→重启进 Ubuntu，默认 `root/root`（首登即 `passwd`）。
5. 无 Windows 可用 SDK `upgrade_tool`（`ld/db/gpt/wl/rd`）走同样地址表。

首启自检：`uname -a`（4.19.232）、`systemctl status gt911-touch`（active）、
`lsmod|grep 8821cs`、`lsusb|grep Quectel`（2c7c:0901）、`df -h /userdata`、
`dmesg|grep display-subsystem`（bound）。

### 8.2 从 SDK 重建

编译服务器需 Ubuntu **22.04**（不能 24.04，SDK 内嵌 GCC 太老），≥200GB 盘、
≥16GB RAM，内置 BSP `rk3568_linux_r60_v1.3.2`。按序跑
`setup-ubuntu.sh`（debootstrap jammy 自 mirrors.aliyun.com/ubuntu-ports）
→ `build-uboot-kernel.sh`（`source build-quec.sh; makeuboot; makekernel`，
含 DSI1 patch）→ `install-quectel-components.sh`（塞闭源 firmware/dri/audio/
modules 4.19.232）→ `build-quectel-apps.sh`（`aarch64-linux-gnu-gcc -O2`
编 gt911-fast、`systemctl enable gt911-touch`）→ `pack-rootfs.sh`
（6GiB ext4，`mkfs.ext4 -U 614e0000-…54a9`，UUID 必须匹配 parameter.txt）。
约 30 分钟。

### 8.3 UI 部署 / 运行（现役基座上）

- `make run` = `bash tools/deploy.sh --run`：ssh 可达检查 → rsync lib/ 到
  build413 → `proxychains4 -q flutterpi_tool build --release --arch arm64
  --cpu generic` → 拉 bundle → tar-over-ssh 推 `/opt/smart_home` → 重启
  gt911-touch（等 `gt911-poll-touch` 出现）→ `flutter-pi --release
  --pixelformat RGB565 --drm-fd 3 -o landscape_left /opt/smart_home/
  3</dev/dri/card0`。
- 自启：`make service`（装 `smart-home.service`，`After=…gt911-touch.service`
  `Wants=gt911-touch.service`，日志 `/var/log/smart-home.log`）。
- 后端：`bash backend/deploy.sh [--bootstrap|--service]`，ssh 别名 `pi5`，
  装到 `/opt/smart-home-backend/`，状态 `/var/lib/smart-home-backend/state.json`，
  `journalctl -u smart-home-backend -f`。
- 触摸调音：`make tune-1..4` 或 `touch-rotation-tuner.sh`；改常量后
  `make sync` 推 `target-files/*` 并重启服务。

### 8.4 当前状态

- **Ubuntu 移植镜像**：完成（2026-04-10），Release `qsm368zp-ubuntu-2026.04.10`
  可用（`rootfs.img.zst` 204MiB 压缩，解出 2.80GiB）。
- **GT911 触摸方案**：现役中继版稳定，抗 suspend/resume 与热插拔。仅旧 UI 栈
  需要；Slint UI 下须停用（`Conflicts=gt911-touch.service`）。
- **Flutter UI + 后端**：**已弃用/归档**（2026-04-18），保留作设计参考与后端
  接口契约参考；继任 `smart-home-slint/` 复用同一 Pi5 FastAPI `/api/*`+`/api/ws`。
- Flutter 基线性能：idle 60.0fps / raster 14.8ms；四核 `yes` 满载时 40–58fps。
