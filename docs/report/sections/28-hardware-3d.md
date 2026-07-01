# 3D 打印结构件 / 机械件 + Death Stranding 台灯

> 子系统 id: `hardware-3d`　仓库根: `E:/2026socgit`
> 覆盖目录: `3D_print_models/`、`a7z_ar/3D_print_models/`、`Death Stranding Table Lamp/`

---

## 1. 概述

本子系统是整个「智能骑行头盔 + AR 眼镜 + 手套 + 智能家居 + 4G 语音」融合平台中的**机械/结构件与独立氛围硬件**集合，由三块互不耦合的内容组成：

1. **通用 3D 打印件**（`3D_print_models/`）——与任何具体项目无关的打印模型（EDF 涵道风扇转子、宽弦风扇叶片、Gyroid 笔记本支架），纯 STL 几何，无固件。
2. **AR 眼镜机械件**（`a7z_ar/3D_print_models/`）——AR 眼镜的结构件：眼镜框架（3MF）、连接适配器 kit v1/v2（3MF）、以及整机装配体 STEP（Creo Parametric 导出）。这是 AR 眼镜光机/显示子系统的**物理承载层**，把 A7Z 侧的显示/AR-HUD 软件平面落到可佩戴实体上。
3. **Death Stranding 台灯**（`Death Stranding Table Lamp/`）——一个**独立**的桌面氛围灯硬件项目：Seeed XIAO ESP32-C6 + 5 条 WS2812 灯带，MicroPython 固件，BLE 常驻 + Wi-Fi/MQTT 双通道控制。README 明确说明它「不属于 A7Z / 网关子系统（MQTT 可接任意 broker）」，因此在系统中定位为**可选的智能家居 / 演示节点**，通过 MQTT 可接入任意 broker（生产用局域网 Mosquitto，公测用 `broker.hivemq.com`）。

所属平面：机械结构平面（3D 件）+ 边缘 IoT 设备平面（台灯）。在系统全景中，本子系统不承担实时数据链路，而是「载体 + 氛围/演示」角色；台灯的 BLE/MQTT JSON 协议与仓库其它子系统（手套、AR-HUB）共享同一套「JSON over 双通道」的工程习惯。

---

## 2. 硬件与平台

### 2.1 3D 打印件 / 机械件

| 文件 | 格式 | 关键参数（实测 BBox） | 说明 |
|------|------|------------------------|------|
| `3D_print_models/EDF_Rotor.stl` | 二进制 STL，15.4 MB | — | EDF 涵道风扇转子（通用件，与项目无关） |
| `3D_print_models/Wide_Chord_Fan_Blade.stl` | 二进制 STL，18.3 MB | — | 宽弦风扇叶片 |
| `3D_print_models/Gyroid_Laptop_Stand_Part.stl` | 二进制 STL，11.0 MB | — | Gyroid 结构笔记本支架 |
| `a7z_ar/3D_print_models/ar眼镜框架.3mf` | 3MF（unit=millimeter），单实体 1535 顶点 | X≈130.0 / Y≈40.0 / Z≈31.0 mm | AR 眼镜主框架，颜色 `#A0A0A0FF`（灰） |
| `a7z_ar/3D_print_models/连接适配器kit.3mf` | 3MF（millimeter），单实体 16 顶点 | X≈47.8 / Y≈2.4 / Z≈3.2 mm | 连接适配器 v1（薄条形，几乎是一根 47.8 mm 长扣条） |
| `a7z_ar/3D_print_models/连接适配器kit v2.3mf` | 3MF（millimeter），2 个实体 444 顶点 | X≈71.7 / Y≈22.4 / Z≈12.0 mm | 连接适配器 v2（体量更大、含 2 个对象，为 v1 的改进版） |
| `a7z_ar/3D_print_models/0506-bbglasses-all-asm_asm.stp` | STEP AP203（ISO-10303-21），40.4 MB | — | AR 眼镜整机装配体，Creo Parametric（PTC）2022 版导出，创建时间 `2026-01-21T22:34:07`，schema `CONFIG_CONTROL_DESIGN` |

> 说明：STL 为纯三角网格无单位元数据；3MF 显式 `unit="millimeter"`，本报告的 BBox 由脚本扫描 `3D/3dmodel.model` 顶点计算得出（顶点/对象数照抄文件）。STEP 头段字段（作者 Administrator、Creo 版本、时间戳、schema）均照抄自 `HEADER` 段。

### 2.2 Death Stranding 台灯

| 项 | 值（照抄 `main.py` / `STATUS.md`） |
|---|---|
| MCU | Seeed XIAO ESP32-C6（Wi-Fi 6 2.4G + BLE 5） |
| LED | 5 条 WS2812，逐条颗数 `STRIP_LENS = (16, 16, 14, 16, 16)`（共 78 颗；文档口径为 5×16=80，实际固件中第 3 条为 14） |
| 数据引脚 | `PINS = (0, 1, 2, 21, 22)` = XIAO 丝印 D0/D1/D2/D3/D4；0=最左灯带 |
| 字节序 | `LED_ORDER = "GRB"`（`main.py` 现值；STATUS/README 历史文本写 RGB，见 §7 冲突） |
| 复位键 | BOOT 键 `Pin(9, PULL_UP)`，低有效；开机长按 5 s 清 Wi-Fi |
| RF 天线开关 | `Pin(3).value(0)` 使能 RF switch；`Pin(14).value(0)` 选板载陶瓷天线（1=外置 U.FL）——Seeed 官方修复，出复位后 RF switch 未定义会导致 Wi-Fi 弱/关联超时 |
| 供电 | 灯带独立 5V/3A；ESP32 走 USB；GND 共地 |
| 固件栈 | MicroPython v1.24.0-preview（ESP32C6 build, 2024-10-09）+ `umqtt.simple`（mip 安装） |
| MAC 后 6 位 | `FFFE14` → 设备名 `DSLamp-FFFE14` |

关键固件常量（`main.py` 顶部）：

```python
DEFAULT_BRIGHTNESS = 0.3
MQTT_BROKER = "192.168.3.193"     # WSL2 Mosquitto broker on the LAN
MQTT_PORT = 1883
MQTT_SOCK_TIMEOUT = 5             # s，给 MQTT connect/IO 设上界
WDT_TIMEOUT_MS = 20000            # 硬件看门狗窗口（自动重启）
DEFAULT_WIFI_SSID = "watermelon_2.4G"
DEFAULT_WIFI_PASSWORD = "watermelon"
WIFI_FILE = "wifi.json"
WIFI_TIMEOUT = 20                 # s
WIFI_RETRY  = 15                  # s
MQTT_RETRY  = 10                  # s
FRAME_MS    = 30                  # 渲染帧间隔 ~33 fps
```

烧录命令（`STATUS.md` 记录）：

```bash
python -m esptool --chip esp32c6 --port COM7 erase_flash
python -m esptool --chip esp32c6 --port COM7 --baud 460800 write_flash 0x0 ESP32_GENERIC_C6-*.bin
mpremote connect COM7 mip install umqtt.simple
```

---

## 3. 软件架构与关键模块（台灯 `code/`）

台灯固件为单文件 `main.py`（约 568 行），主循环协作式调度：BLE 常驻 IRQ、Wi-Fi 非阻塞状态机、MQTT 轮询、灯效渲染，全部在一个 `while True` 里靠 tick 时间片驱动，并由硬件 WDT 兜底。

- **LED 渲染层**（`_scale` / `fill_all` / `fill_strip` / `wheel` / `render`）
  - `_ORDER_MAP` 把 `LED_ORDER` 字符串映射为 `neopixel.NeoPixel.ORDER` 通道排列（RGB/GRB/BGR/GBR/BRG/RBG 六种）。
  - `wheel(pos, b)` 是 0–255 色轮；`render()` 逐条按各自 `effect` 渲染：`static` / `rainbow_cycle`（每帧 step+2）/ `rainbow_chase`（沿灯珠偏移，step+4）/ `breath`（三角波 `abs(step%200-100)/100`，step+3）/ `off`（填黑）。每条灯带各有独立 `_step` 相位。

- **逐条状态模型**
  - `lamp_strips = [_new_strip_state() for _ in range(NUM_STRIPS)]`，每条含 `power/color/brightness/effect/_step`；`color` 默认天蓝 `[135,206,235]`。
  - `lamp = {"wifi": False, "mqtt": False}` 为全局连通性状态。

- **Wi-Fi 非阻塞状态机**（`wifi_tick` / `load_wifi` / `save_wifi` / `clear_wifi` / `wifi_drop`）
  - 三态 `_WIFI_IDLE / _WIFI_CONNECTING / _WIFI_CONNECTED`；IDLE 态按 `WIFI_RETRY` 节流重试，CONNECTING 态超 `WIFI_TIMEOUT` 判超时回 IDLE。
  - `wlan.config(pm=0)` 关 Wi-Fi 省电（省电模式 + BLE 共用 2.4G 会导致关联不稳）。
  - `load_wifi()` 先读 `wifi.json`，读不到回落到编译内置的 `DEFAULT_WIFI_SSID/PASSWORD`，保证刷完固件即能联网。

- **命令处理**（`handle_cmd` / `_apply_strip_cmd` / `state_payload` / `push_state`）
  - `handle_cmd` 把维护字段（`wifi`/`clear_wifi`/`reboot`）压入 `pending` 全局队列（不即时执行，交主循环 `process_pending`）；控制字段按可选 `strip` 索引定向到单条或全部灯带。
  - `state_payload()` 输出顶层汇总（向后兼容）+ `strips[]` 逐条数组；`push_state()` 同时写 BLE STATE characteristic（`gatts_write` + `gatts_notify`）与 MQTT retain publish。

- **BLE GATT**（`adv_payload` / `scan_resp` / `ble_irq` / `setup_ble`）
  - IRQ 常量 `_IRQ_CONNECT=1 / _IRQ_DISCONNECT=2 / _IRQ_WRITE=3 / _IRQ_MTU=21`。
  - CMD char flags = `WRITE|WRITE_NR`；STATE char flags = `READ|NOTIFY`。断连后 `gap_advertise(100_000,…)` 自动重播。CMD 缓冲 512 B、STATE 缓冲 256 B，MTU 尝试 247。

- **MQTT**（`_tcp_reachable` / `setup_mqtt`）
  - `_tcp_reachable()` 先用自建 socket + `settimeout` 做有界 TCP 探测，规避 stock `umqtt.simple` 的 connect 在不可达 broker 上阻塞 ~25 s（超过 WDT 窗口会变成重启循环）。
  - `set_last_will` 注册 LWT：意外断线时 broker 自动 retain `{"online":false,"name":DEVICE_NAME}` 到 state topic。

- **主循环 & 看门狗**（`main` / `process_pending` / `boot_button_held`）
  - WDT **最先武装**（BLE/网络之前），任何下游卡死都在 `WDT_TIMEOUT_MS` 内自动重启并释放串口；ESP32 上 WDT 一旦武装不可停，故每条路径要么快要么喂狗。
  - 每轮：`wdt.feed()` → `process_pending()` → `wifi_tick()` → 需要时 `setup_mqtt()`（喂满 WDT 预算）→ `mqtt.check_msg()` → 按 `FRAME_MS` 调 `render()` → `sleep_ms(5)` + `gc.collect()`。

**运维/测试脚本**：

- `mqtt_test.py`（PC 侧，`paho-mqtt`）：`watch` 只订阅 state；默认模式先判在线再发一串命令并等 state 回声。注意其 `BROKER` 硬编码为 `broker.hivemq.com`，与固件当前的局域网 broker 不一致。
- `deploy_watch.py`：用 `mpremote`（`D:\anaconda3\Scripts\mpremote.exe`）短超时反复 `cp main.py`，抢老固件 WDT 每 ~30 s 重启后的 REPL 窗口；识别端口靠描述串 `USB 串行设备` / `USB Serial Device`。
- `lamp_rescue.py`：纯 `pyserial` 裸 REPL 救援器（不依赖 mpremote）。要求先拔插（`wait_clean_replug`，端口消失≥2 s 才认新枚举），从 CDC 重枚举瞬间狂发 Ctrl-C 抢 REPL，进 raw REPL 后先把 WDT 改成 120 s，再分块（4×256 B/exec）写入 `main.py`、校验大小、硬复位。`live` 参数跳过拔插直接抓现有端口。
- `serial_reboot.py`：发 `Ctrl-C Ctrl-C Ctrl-D` 软复位并读 N 秒日志。
- `serial_sniff.py`：只读串口 N 秒，不打断（非侵入嗅探）。
- `rainbow.py` / `skyblue.py`：早期无 BLE/MQTT 的裸灯效脚本（备份）。
- `code.ino`：**原始 nRF52840 Arduino 工程**（Adafruit NeoPixel + Bluefruit BLEUart，A5 压感触发彩虹，5×19 颗 GRB 灯带），与 ESP32-C6 无关，仅历史参考。

---

## 4. 关键文件清单

| 路径 | 作用 |
|------|------|
| `3D_print_models/README.md` | 通用 3D 件索引；注明 AR 眼镜机械件已移至 `a7z_ar/3D_print_models/` |
| `3D_print_models/EDF_Rotor.stl` | EDF 涵道风扇转子（通用） |
| `3D_print_models/Wide_Chord_Fan_Blade.stl` | 宽弦风扇叶片（通用） |
| `3D_print_models/Gyroid_Laptop_Stand_Part.stl` | Gyroid 笔记本支架（通用） |
| `a7z_ar/3D_print_models/ar眼镜框架.3mf` | AR 眼镜主框架（可打印，mm） |
| `a7z_ar/3D_print_models/连接适配器kit.3mf` | AR 眼镜连接适配器 v1 |
| `a7z_ar/3D_print_models/连接适配器kit v2.3mf` | AR 眼镜连接适配器 v2（改进，含 2 对象） |
| `a7z_ar/3D_print_models/0506-bbglasses-all-asm_asm.stp` | AR 眼镜整机装配体 STEP（Creo 导出） |
| `Death Stranding Table Lamp/README.md` | 台灯总览（硬件、双通道协议） |
| `Death Stranding Table Lamp/PROTOCOL.md` | 台灯 BLE/MQTT 完整协议规范 |
| `Death Stranding Table Lamp/code/main.py` | 台灯生产固件（MicroPython） |
| `Death Stranding Table Lamp/code/provisioner.html` | 单文件 Web Bluetooth 控制/配网页 |
| `Death Stranding Table Lamp/code/STATUS.md` | 项目状态、设备身份、未解决问题、历史决策 |
| `Death Stranding Table Lamp/code/README.md` | 部署/使用/故障排查 |
| `Death Stranding Table Lamp/code/mqtt_test.py` | PC 侧 MQTT 端到端测试（paho） |
| `Death Stranding Table Lamp/code/deploy_watch.py` | mpremote 抢窗口部署器 |
| `Death Stranding Table Lamp/code/lamp_rescue.py` | 纯 pyserial 裸 REPL 救援上传器 |
| `Death Stranding Table Lamp/code/serial_reboot.py` | 串口软复位 + 读日志 |
| `Death Stranding Table Lamp/code/serial_sniff.py` | 非侵入串口嗅探 |
| `Death Stranding Table Lamp/code/rainbow.py` / `skyblue.py` | 早期裸灯效脚本（备份） |
| `Death Stranding Table Lamp/code/code.ino` | 原始 nRF52840 Arduino 工程（历史参考） |

---

## 5. 协议与数据格式（台灯）

### 5.1 设备身份

- BLE 名 / MQTT clientId = `DSLamp-{SUFFIX}`，`SUFFIX` = MCU `unique_id` 后 6 位十六进制大写（本机 `FFFE14`）。
- MQTT 命令 topic `lamp/{SUFFIX}/cmd`（设备 subscribe）；状态 topic `lamp/{SUFFIX}/state`（设备 publish，retain，qos 0）。

### 5.2 BLE GATT

| 属性 | UUID / flags |
|---|---|
| Service | `4f4f4d43-4c41-4d50-0001-000000000000` |
| Char CMD | `4f4f4d43-4c41-4d50-0001-000000000001`（write / write-no-response） |
| Char STATE | `4f4f4d43-4c41-4d50-0001-000000000002`（read + notify） |

> Service UUID 前缀 `4f4f4d43 4c41 4d50` 是 ASCII `OOMC LA MP`（"OMC LAMP"）。广播含 flags(0x06 LE general disc) + 完整本地名(0x09)；scan response 携带完整 128-bit Service UUID(0x07)。BLE 始终广播，Wi-Fi 连接不打断 BLE。

### 5.3 命令 JSON（BLE write CMD / MQTT publish cmd 共用）

```jsonc
{
  "strip":      0,                 // 可选 0..4；省略=全部 5 条；越界则控制字段被忽略
  "power":      true,              // bool
  "color":      [255, 100, 100],   // [R,G,B] 每通道 0-255
  "brightness": 0.5,               // 0.0-1.0，float
  "effect":     "static"           // static|rainbow_cycle|rainbow_chase|breath|off
}
{ "wifi": { "ssid": "MyWiFi_2.4G", "password": "..." } }  // 存 Flash，断 MQTT，非阻塞重连
{ "clear_wifi": true }             // 擦凭证，退纯 BLE
{ "reboot": true }                 // 软复位
```

- `wifi`/`clear_wifi`/`reboot` 始终全局，忽略 `strip`。
- 设 `effect` 非 `off` 且目标灯带 `power=false` 时，固件自动开灯（`_apply_strip_cmd`）。

### 5.4 状态 JSON（BLE STATE read/notify + MQTT retain publish）

```jsonc
{
  "online": true, "name": "DSLamp-FFFE14",
  "power": true,                   // 顶层汇总=5 条 power 的逻辑或
  "color": [135,206,235], "brightness": 0.3, "effect": "static", // 顶层=灯带0
  "wifi": true, "mqtt": true,
  "strips": [ {"power":true,"color":[255,0,0],"brightness":0.3,"effect":"static"}, ... ] // 长度恒为 5
}
```

- LWT：MQTT 意外断线 → broker retain `{"online":false,"name":"DSLamp-FFFE14"}` 到 state topic。
- 推送时机：开/关、灯效/颜色/亮度变更、Wi-Fi/MQTT 上下线、BLE 中央连接、收到命令后。

### 5.5 CLI（PC 侧测试）

```bash
python mqtt_test.py watch      # 只订阅 state（含 retained）
python mqtt_test.py            # 发一串命令并等 state 回声
```

---

## 6. 数据流与工作流程（台灯）

```mermaid
flowchart TD
  phone["手机/网页 (Web Bluetooth)"] -->|"BLE write CMD (JSON)"| irq["ble_irq _IRQ_WRITE"]
  broker["MQTT broker"] -->|"publish lamp/SUF/cmd"| poll["mqtt.check_msg"]
  irq --> handle["handle_cmd()"]
  poll --> handle
  handle -->|"维护字段"| pend["pending 队列"]
  handle -->|"控制字段(可选 strip)"| apply["_apply_strip_cmd → lamp_strips[]"]
  pend --> mainloop["主循环 process_pending()"]
  mainloop --> wifi["wifi_tick 非阻塞状态机"]
  mainloop --> mqttc["setup_mqtt / check_msg"]
  apply --> render["render() 按 FRAME_MS 逐条渲染"]
  render --> leds["5x WS2812 (D0..D4)"]
  apply --> push["push_state()"]
  wifi --> push
  mqttc --> push
  push -->|"gatts_write + notify"| phone
  push -->|"retain publish lamp/SUF/state"| broker
  wdt["machine.WDT 20s 兜底"] -.->|"卡死自动重启"| mainloop
```

典型配网流程（`PROTOCOL.md §7`）：手机扫到 `DSLamp-FFFE14` → BLE connect + discover → read STATE → write `{wifi:{ssid,pwd}}` → 固件存 Flash 连 Wi-Fi → notify `{wifi:true}` → 连 MQTT → notify `{mqtt:true}` → 之后可走 MQTT 远程下发 `{color:...}`，state 回声确认。

---

## 7. 关键技术与攻坚

1. **老固件一开机就把串口 REPL 憋死，上电即抢不进板** → 根因：旧 `main.py` 在启动数秒内阻塞在 MQTT connect（stock `umqtt.simple` 无 socket_timeout，不可达 broker 阻塞 ~25 s），REPL 变聋，WDT 每 ~30 s 又把它重启成死循环。→ 解决：(a) 固件侧 `_tcp_reachable()` 先做有界 TCP 探测，只对已应答主机才跑阻塞 connect；`MQTTClient(..., socket_timeout=5)`（旧库无此参数则 `TypeError` 回退）。(b) WDT 在 BLE/网络之前**最先武装**（20 s），任何卡死自动重启释放串口。(c) 运维侧 `lamp_rescue.py` 用 pyserial 亲自持有端口，从 CDC 重枚举瞬间狂发 Ctrl-C 抢在 Wi-Fi/MQTT 憋死前的头几百 ms 落进 REPL，进 raw REPL 先把 WDT 改 120 s 再分块写盘。

2. **ESP32-C6 出复位后 RF switch 未定义 → Wi-Fi 弱/关联超时** → 根因：XIAO ESP32-C6 的 RF 天线开关复位态不确定。→ 解决：`Pin(3).value(0)` 使能 RF switch、`Pin(14).value(0)` 选板载陶瓷天线（Seeed 官方修复）。

3. **BLE 广播与 Wi-Fi 共用 2.4G，默认省电模式下关联不稳** → 解决：`wlan.config(pm=0)` 关 Wi-Fi 省电。

4. **阻塞式 Wi-Fi 连接卡顿 12 s 拖垮 BLE 渲染** → 解决：Wi-Fi 从阻塞改为非阻塞三态状态机（`wifi_tick`），失败/超时不影响 BLE 与灯效帧。

5. **WS2812 字节序踩坑** → STATUS/README 记录曾出现颜色错乱，一度把 ORDER 从 GRB 改 RGB 并做 RED/GREEN/BLUE/WHITE 视觉验证。**注意冲突**：文档文本称实测为 RGB，但当前生产 `main.py` 里 `LED_ORDER = "GRB"`（标准 WS2812B 序）——两处口径不一致，以固件为准需现场复核。

6. **HTML 控制颜色错乱（未解决）** → 现象：网页点「红」预设 `#ff6464`(255,100,100) 灯却显示「白到天蓝」，而同值经 `mpremote exec` 直设正确。已排除字节序/供电/ORDER 未生效。怀疑 BLE write 是否真到 `handle_cmd`（Wi-Fi 同时活跃时 BLE 不稳 / USB CDC 中断抓不到 cmd 日志 / HTML `writeValue` 被静默丢弃）。诊断起点：看 HTML 状态卡回显颜色数字判断命令是否到达。

7. **公共 MQTT broker 不安全** → `broker.hivemq.com` 任何人可订阅/控制；决策为临时测试用，长期换 HiveMQ Cloud 鉴权 broker（改 `MQTT_BROKER/PORT` 并给 `MQTTClient` 加 `user=/password=`）。当前生产固件已改指向局域网 WSL2 Mosquitto `192.168.3.193:1883`。

8. **逐条灯带精确颗数** → `STRIP_LENS = (16,16,14,16,16)`：第 3 条实际 14 颗而非 16，`rainbow_cycle` 顶层汇总口径（"80 灯"）与逐条实际（78）有出入，逐条渲染以各自 `len(s)` 为准，无渲染越界问题。

---

## 8. 部署 / 运行 / 状态

### 台灯部署（`code/README.md`）

```bash
mpremote connect COM7 mip install umqtt.simple   # 仅首次
mpremote connect COM7 cp main.py :main.py
mpremote connect COM7 reset
```

串口应见：

```
=== DSLamp-FFFE14 ===
MQTT cmd  : lamp/FFFE14/cmd
MQTT state: lamp/FFFE14/state
BLE advertising: DSLamp-FFFE14
```

手机配网：Android Chrome / iOS Bluefy 打开 `provisioner.html` → 「蓝牙连接灯」选 `DSLamp-FFFE14` → 填 2.4G SSID + 密码 →「保存并连接」→ 状态卡显示 Wi-Fi ON / MQTT ON。恢复出厂：开机长按 BOOT(GPIO9) 5 s，或发 `{"clear_wifi":true}`。

抢窗口/救援部署（老固件憋死时）：`python deploy_watch.py [COM7]` 或 `python lamp_rescue.py [超时s] [live]`。

### 完成情况（`STATUS.md`，最后更新 2026-05-03）

| 项 | 状态 |
|---|---|
| MicroPython 烧录（v1.24-preview） | ✅ |
| WS2812 驱动 + 5 条全亮 | ✅ |
| 彩虹/呼吸/纯色灯效 | ✅ |
| BLE 常驻广播 `DSLamp-FFFE14` | ✅ |
| 单文件网页配网 + 控制 | ✅ |
| Wi-Fi 非阻塞状态机 | ✅ |
| Wi-Fi 实际接入（曾连 `watermelon_2.4G` → 192.168.3.174） | ✅ |
| MQTT 端到端 | ⚠️ 未完全联调（broker 从公测 hivemq 迁到局域网 Mosquitto） |
| HTML 控制颜色显示 | ❌ 未解决（见 §7.6） |

### 3D 件状态

STL/3MF/STEP 为纯静态资产，无构建/运行链路：STL 直接切片打印；3MF（mm 单位）可直接进切片器；STEP 装配体供 Creo/CAD 复用与二次设计。AR 眼镜机械件已从通用目录迁移到 `a7z_ar/3D_print_models/`，与 A7Z AR 显示子系统对应。
