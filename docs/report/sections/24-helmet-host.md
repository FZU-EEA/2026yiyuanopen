# 头盔主机 (STM32 F413ZH + EC200U 4G, QuecPython)

> 子系统 ID: `helmet-host`
> 仓库路径: `E:/2026socgit/uniknect-ec200u/f413-200u-bringup-20260613`
> 归档时点: 2026-06-13(bring-up 调试完成态)

## 1. 概述

头盔主机是整个智能骑行头盔的**板载采集与通信核心**，由一块 **NUCLEO-F413ZH(STM32F413ZHT6)** 底板运行**定制 MicroPython** 固件，垂直堆叠一块 **UniKnect Gen1-PRO 扩展板**(板载 EC200U 4G 模组 + 光敏/温湿度/G-Sensor)构成。它同时扮演三个角色:

1. **传感器采集节点** —— 读取 IMU(三轴加速度)、温湿度、光敏(LDR)、心率(MAX30102) 与 GNSS 定位。
2. **4G 上行网关** —— 通过 EC200U 的 LTE 数据 + TCP，把每秒一帧的融合遥测(加速度/光照/经纬度/海拔/速度/HDOP/卫星数/温湿度/心率)上报到云服务器 `114.66.31.212:9001`，并接收下行的电话拨打 / TTS / 灯控命令。
3. **BLE 网关 & 灯效控制器** —— 以设备名 `200helmet` 广播一个自定义 GATT 服务(遥测 + 灯控)，与 AR 眼镜/A7Z 主机/手机侧对接；同时驱动 WS2812 转向灯条与 PWM 头灯。

在整个"头盔 + AR 眼镜 + 手套 + 智能家居 + 4G 语音"融合系统里，本子系统位于**头盔本体的感知与接入平面**: 向上(云)走 4G，向侧(AR 眼镜/手机)走 BLE，向下(外设)走 GPIO/I2C/SPI/ADC。其与 EC200U 的关键约束(BLE/AT/GNSS/TCP 共用同一条固件 AT 通路)是本子系统所有工程折衷的根源。

本子系统**不是** QuecPython 官方发行版，而是 **NUCLEO-F413ZH 上的定制 MicroPython**(固件 `6d22ae7506`，2026-04-02)+ EC200U **标准 AT 固件** `EC200UCNAAR03A15M08`(非 QPY)。MicroPython 通过 `quectel` 扩展模块(`quectel.Network / GNSS / BLE / Audio / Voice / File`)间接驱动 EC200U，底层全部走 AT。

## 2. 硬件与平台

### 2.1 主控 / 平台

| 项目 | 参数 |
|---|---|
| 底板 | NUCLEO-F413ZH(MB1137) |
| MCU | STM32F413ZHT6，ARM Cortex-M4 @100MHz，1.5MB Flash / 320KB RAM |
| 固件 | 定制 MicroPython `6d22ae7506`(2026-04-02)，含 `quectel` 扩展模块 |
| 扩展板 | UniKnect Gen1-PRO，经 Arduino UNO 接口垂直堆叠(J301~J304) |
| 4G 模组 | Quectel EC200U，标准 AT 固件 `EC200UCNAAR03A15M08` |
| 调试口 | F413 控制台/REPL = COM40(STLink VCP，重插会变 COM49)；EC200U USB AT = COM45；复位走 pyocd(STLink，与 COM 无关) |

> ⚠️ MicroPython 里的引脚名 = **STM32 端口名**(`'G9'`=`'PG9'`=PG9；`'D14'`=PD14，**不是** Arduino 数字脚 D14)。machine 手册明确 **SPI/I2C 不能自定义引脚，只能用默认脚**。

### 2.2 引脚表(代码 + AT 实测核验)

| 外设 / 功能 | MicroPython 写法 | F413 端口 | 排针 | 状态 |
|---|---|---|---|---|
| EC200U AT 接收 | C 层 USART6 | **PG9** | D0 / CN10-16 / J301-1 | 占用·**禁作 GPIO** |
| EC200U AT 发送 | C 层 USART6 | **PG14** | D1 / CN10-14 / J301-2 | 占用·**禁作 GPIO** |
| 光敏 LDR (GL5528/R316) | `machine.ADC(machine.Pin('C5'))` | **PC5** | J303-1 (ADC) | ✅ 在用(read_u16≈23365) |
| 录音按钮 | `machine.Pin('C13', IN, PULL_DOWN)` | **PC13** | NUCLEO 用户键 B1 | ✅ 在用 |
| LCD ST7735 SCK/MISO/MOSI | `machine.SPI(1) @40MHz` | PA5/PA6/PA7 | Arduino D13/D12/D11 | LCD(常静默失败) |
| LCD CS | `cs_pin='D14'` | **PD14** | Arduino D10 | LCD |
| LCD DC | `dc_pin='F12'` | **PF12** | Arduino D8 | LCD |
| 头灯 HEAD(旧废脚) | `Pin('G7', OUT)` | **PG7** | CN11 Morpho | 现为废脚(真头灯移到 PF6) |
| **头灯 HEAD(现役)** | `pyb.Timer(10).channel(1, PWM, PF6)` | **PF6** | CN11 pin9，**TIM10_CH1** | ✅ 硬件 PWM 波浪流光 |
| 左转向灯条 | WS2812 @ `'G8'` | **PG8**，18 LED | CN11 Morpho | ✅ ready |
| 右转向灯条 | `RIGHT_DATA_PIN_NAMES=()` | 空(物理脚未定) | CN10 某空闲脚 | ❌ 禁用 |
| 温湿度 AHT20(AH20-F) | `machine.I2C(1)` @100kHz | SDA=**PB9**/SCL=**PB8** | J302-9/10，板载 | ✅ 0x38，需 S502→ARDU |
| 三轴 LIS2DH12TR | `machine.I2C(1)` | 同上 I2C1；INT→J301-8 | 板载 | ✅ 0x19，需 S502→ARDU |
| 心率 MAX30102 | `machine.I2C(1)` | 同上 I2C1 | 外接 | ✅ 0x57(helmet 件外接) |

### 2.3 EC200U 模组控制脚(经 Arduino 排针，C 层/模组驱动)

| 信号 | 排针 | 作用(QADP §4.5) |
|---|---|---|
| DC_EN | J301-5 | 高=关模组供电；低=模组 3.8V 供电 |
| PWRKEY | J301-7 | 拉高≥2s 开机；开机态拉高≥3s 关机 |
| RESET | J302-3 | 高电平有效，拉高≥100ms 复位模组 |
| S_INT | J301-8 | 三轴 LIS2DH12TR 的 INT 中断输出 |

### 2.4 关键硬件开关 S502(I2C 总线归属)

板载 AHT20 + LIS2DH12 的 I2C 总线由 **S502「I2C 设备控制选择开关」**(板卡图例 #6)切换:
- 拨到 **`ARDU` 侧** → 接到 MCU(F413)，`machine.I2C(1)` 才扫得到 `0x38/0x19`。
- 拨到模组侧 → 接到 EC200U，F413 扫描全空(ENODEV)。
- 拨切后若 `ETIMEDOUT(110)`: **整板断电重上电**(MCU/pyocd 复位清不掉卡死的从机)。

### 2.5 EC200U 运行态(COM45 AT 实测)

- SIM: READY，ICCID `898604151525D0728482`，IMSI `460043564221453`(中国移动)
- 信号: `CSQ: 29,99`(≈ -58 dBm)，FDD-LTE 中国移动(46000)，Band 8，EARFCN 3590
- PDP: context1 active，IP `10.92.147.48`(或 `10.42.42.4`/`10.92.147.48` 视会话)
- TCP: socket0 → `114.66.31.212:9001`，绑定 uart1
- GNSS: `QGPS:1`，constellation cfg 5，实测定位 `24.56031,118.58365`(厦门)，12 星，HDOP 3.0
- BLE: addr `fec69cb6049c`(AT 身份地址)；广播 svc `0xFFE0`/telem `0xFFE1`/light `0xFFE2`
- 模组温度 `QTEMP: 29°C`；低功耗 `QSCLK:0`(睡眠禁用)；`urcport = usbat`
- USB 枚举: COM45 AT / COM43 Diag / COM44 MOS / COM42 NMEA / COM47-48 CP/AP Log

## 3. 软件架构与关键模块

固件采用**多线程 + 主循环轮询**结构，根线程 `boot.py` 睡 8s 后 `pyb.main('main.py')`。`main.py` 起 2 个子线程(上传、音频)，主线程负责灯效与 BLE 延迟启动。全局用一把 `at_lock` + 冷却时间戳把所有走 EC200U AT 的操作(BLE/GNSS/TCP)串行化。

### 3.1 boot.py
根引导。`time.sleep(8)` 后 `pyb.main('main.py')`。这 8s sleep 是部署工具**抢 REPL 的窗口**(见 §8)。

### 3.2 main.py(核心编排，1475 行)
- **全局配置常量**(第 9-51 行): 服务器 `114.66.31.212:9001`、`REPORT_HZ=1`、`GPS_QUERY_INTERVAL_MS=10000`、`NETWORK_START_DELAY_MS=15000`、`HELMET_BLE_BOOT_DELAY_MS=30000`、各类 AT 冷却(`AT_COOLDOWN_MS=350`/`AT_SLOW_COOLDOWN_MS=1000`/`AT_BLE_START_COOLDOWN_MS=5000`)、MAX30102 参数等。
- **AT 串行化闸门**(`_at_ready/_at_try_begin/_at_end/_at_wait_ready`): 非阻塞抢锁 + 冷却时间戳，所有 BLE/GNSS/TCP 操作前必须 `_at_try_begin(owner)`，完成后 `_at_end(cooldown)`。
- **I2C 健康管理**: `_record_i2c_success/_record_i2c_failure`、失败计数(`heart`/`imu`/`aht`，阈值 3/5/5)、`i2c_unhealthy_until_ms` 冷却、`recover_i2c_sensors()` 重建总线(最小间隔 30s)。
- **Helmet-BLE 生命周期编排**: 因 BLE 与 audio/TCP/I2C 抢 AT，实现了成套"为某原因停 BLE + 延时重启"状态机(`_stop_helmet_ble_for_audio/_for_tcp/_for_i2c`、`maybe_restart_helmet_ble_after_audio/_after_tcp/_*`、`maybe_start_helmet_ble_boot`)。注意 `HELMET_BLE_I2C_GUARD_ENABLED=False`(I2C 守卫默认关)；audio 守卫始终生效。
- **传感器读取** `read_sensors()`: LDR `read_u16()>>4 & 0xFFF`(12bit)；IMU/AHT 每 2s；心率每 2s。
- **心率算法** `read_heart_sensor()`: FIFO 取 IR，`MAX30102_FINGER_IR_THRESHOLD=50000` 判手指在位，`check_for_beat(ir)` 检拍，`60/(delta/1000)` 算 BPM(20<bpm<255 有效)，10 拍滑动平均，`HEART_BPM_HOLD_MS=10000` 无拍清零。
- **LCD** `lcd_static()/update_lcd()`: ST7735 160×128 静态标签 + 动态字段(经纬度/BPM/温湿度/LDR/XYZ/速度/卫星/NET 状态)。
- **上传线程** `upload_loop()`: GNSS 启动 → 每秒组一帧 15 字段 CSV → TCP 发送 + 轮询下行 → 断线 5s 重连。GNSS 与 BLE 广播**并行**(修复后)。
- **下行处理** `_handle_downlink()`: `PING/PONG`、`CFG:PHONE:`、`CALL:`/`CALL:HANGUP`/`CALL:ANSWER`、`TTS:`；均回 `ACK:topic:ok/fail`。语音走 `quectel.Voice`，TTS 走 `quectel.Audio`。
- **诊断模式** `run_diag_mode()`: `normal/no_ble/ble_at_probe/ble_gnss_probe/ble_tcp_probe/ble_step_probe`，用于隔离 BLE↔AT 冲突根因。

### 3.3 helmet_ble.py(BLE GATT 桥，597 行)
- 设备名 `200helmet`；服务 `0xFFE0`；遥测特征 `0xFFE1`(READ|NOTIFY)；灯控特征 `0xFFE2`(READ|WRITE)；CCCD `0x2902`。
- `start(step_limit, probe)`: 12 步启动(init→dataformat→pairing→start_name→addr→service→telem_char→telem_value→light_char→light_value→cccd→advertise)，每步可诊断停点。
- `_configure_pairing()`: 尝试 `AT+QBTLESMPCFG="config",2,13,123456,260`(best-effort，多数固件不暴露)。
- `send()`: 组遥测帧 `200,1,BPM,SPD,SAT,GPS,201` → `set_character_value`(READ 回退) + `notify(TELEM_UUID, len, frame)`。NOTIFY 失败不锁死、每 tick 重试。
- 灯控接收 `_ble_cb → _handle_light_value → _parse_light_command`: 解析 `210,H,L,R,211`(或 8 段 PC 兼容格式)，入队 `poll_light_command()` 供 main 消费。
- `_maybe_decode_hex_text()`: 容忍 hex 编码 / 引号 / 分隔符的灯控值。

### 3.4 ws2812_light.py(转向灯条 + 废头灯脚)
- 左灯条 = 1 条 18 LED WS2812 @ **G8**，黄色彗星"流光向外循环"(亮头 + 渐暗拖尾)。
- 参数: `STRIP_LED_COUNT=18`、`YELLOW_RGB=(255,160,0)`、`BRIGHTNESS=48`、`WS2812B_TIMING_NS=(400,850,800,450)`、`FLOW_TAIL_LEN=6`、`FLOW_SWEEP_MS=1500`。
- 驱动优先 `neopixel`，回落 `machine.bitstream`(GRB 顺序)。
- **黑名单** `FORBIDDEN_PIN_NAMES=("G9","PG9","G14","PG14")`，`_make_pin` 拒绝这些 EC200U USART6 脚(防回归)。右灯条 `RIGHT_DATA_PIN_NAMES=()` 禁用。

### 3.5 head_light.py(PF6 硬件 PWM 头灯)
- 头灯移到 **PF6 = TIM10_CH1**，`pyb.Timer(10, freq=1000)` **硬件 PWM** 生成载波(零频闪)。
- 波浪流光: `RISE_MS=300` 快升 / `FALL_MS=2000` 慢落，`MIN_DUTY=0`~`MAX_DUTY=100`；轻量线程每 `ENV_UPDATE_MS=20`(50Hz) 只写占空比寄存器 + `sleep_ms` 让出 CPU。
- 硬件 PWM 失败自动回落 PF6 软件 PWM 线程(`_sw_loop`，忙等载波)。`set_ambient()` 保留空操作。

### 3.6 audio_record_uploader.py(按键录音 + HTTP 上传)
- 按 **C13** 一次 → 录 `RECORD_SECONDS=5`s 到 `SD:rec_XX.wav` → HTTP `POST` 到 `http://114.66.31.212:5000/upload`(`X-Filename` 头)→ 环形保留 10 个(`rec_00~09`)。
- 上传 `UPLOAD_CHUNK=512`B + `UPLOAD_CHUNK_DELAY_MS=100`(降 EC200U TCP/AT 突发压力)，`Connection: close`，`Content-Type: audio/wav`。
- 支持 http/https，TLS 走 `ussl`/`tls`(默认 `TLS_VERIFY_SERVER_CERT=False`)。录音期间通过 `busy_cb` 通知 main **停 BLE** 并**关闭 TCP socket**独占 AT。

### 3.7 MAX30105.py / heartRate.py
- `MAX30105.py`: MAX30102 I2C 驱动(0x57)，`setup(power_level=0x1F, sample_average=4, led_mode=2, sample_rate=100, pulse_width=411, adc_range=4096)`。
- `heartRate.py`: SparkFun PBA 算法 MicroPython 移植，保留 C 风格 int16/int32 回绕(DC 估计 + 12 抽头低通 FIR + 过零检拍，振幅 20~1000 判有效拍)。

## 4. 关键文件清单

| 路径(相对仓库根) | 作用 |
|---|---|
| `uniknect-ec200u/f413-200u-bringup-20260613/ARCHIVE_README.md` | 归档总说明 + 核心结论 + 永久硬约束 |
| `.../device-code/boot.py` | 根引导，8s sleep 后跑 main.py |
| `.../device-code/main.py` | 核心编排: 传感器/GNSS/TCP/下行/BLE 编排/灯效/诊断模式 |
| `.../device-code/helmet_ble.py` | BLE GATT 桥(遥测 0xFFE1 + 灯控 0xFFE2) |
| `.../device-code/ws2812_light.py` | 左转向灯条 18 LED 流光 + G9/G14 黑名单 |
| `.../device-code/head_light.py` | PF6=TIM10_CH1 硬件 PWM 波浪流光头灯 |
| `.../device-code/audio_record_uploader.py` | C13 按键录 5s → HTTP :5000 上传 |
| `.../device-code/MAX30105.py` | MAX30102 心率传感器 I2C 驱动 |
| `.../device-code/heartRate.py` | SparkFun PBA 心率检拍算法(MicroPython 移植) |
| `.../tools/deploy_f413.py` | COM40 raw-REPL base64 分块部署 + 大小校验 |
| `.../tools/run_test.py` / `passive_read.py` | 复位/被动抓 COM40 日志 |
| `.../tools/at_probe_ec200u.py` | COM45 只读 AT 探 EC200U 状态 |
| `.../tools/probe_sensors.py` / `find_ws2812.py` / `probe_ble_notify.py` | I2C 扫描 / WS2812 定位 / BLE introspect |
| `.../tools/blescan/blecon/blefull/blenotify/ble_enum(.cs/.exe)` | PC 端 C# WinRT BLE 工具集 |
| `.../reports/FIX_REPORT_20260613.md` | "BLE 杀死 AT"真凶(G9=USART6_RX)修复报告 |
| `.../reports/BLE_PC_TEST_REPORT_20260613.md` | PC↔200U BLE 双向通路验证 + NOTIFY 排障 |
| `.../reports/PERIPHERALS_STATUS_20260613.md` | 外设使用情况总表(F413 侧 + EC200U 侧) |
| `.../reports/PIN_MAP_F413_20260613.md` | F413 功能↔引脚总表 |
| `.../reports/TEST_REPORT_20260613.md` | normal vs no_ble A/B 复现报告 |
| `.../reports/ble-at-current-issue-summary-20260613.md` | BLE/AT 冲突原因排名 + 诊断顺序 |
| `.../pinout/*.png` + `UM1974_*.pdf` | NUCLEO-F413ZH 官方引脚图 + 手册 + CN10 对照 |

## 5. 协议与数据格式

### 5.1 4G TCP 上行遥测(设备 → 云 `114.66.31.212:9001`)
连接后先发 `CMD:LISTEN\n`(声明为可收下行)。之后每秒一帧、换行分隔的 **15 字段 CSV**:

```
ax,ay,az,ldr,latitude,longitude,altitude,speed_kmh,hdop,satellites,fix_mode,utc_time,temp,humi,heart_bpm
```

无定位时经纬度等填 0，`fix_mode` 填 `--`，`utc_time` 填 `000000`。示例:
```
0.01,-0.02,9.79,2340,24.56031,118.58365,45,0,3.0,12,3D,073015,24.9,55.6,78
```

### 5.2 4G TCP 下行命令(云 → 设备，换行分隔)

| 命令 | 语义 | 回执 |
|---|---|---|
| `PING` | 心跳 | `PONG\n` |
| `CFG:PHONE:<号码>` | 设置回拨号码(校验纯数字/+) | `ACK:CFG_PHONE:ok,saved` |
| `CALL:<号码>` / `CALL:` | 拨打(带号码则先存)，走 `quectel.Voice.dial` | `ACK:CALL:ok,...` |
| `CALL:HANGUP` | 挂断(`Voice.hangup`) | `ACK:CALL:ok,hangup_...` |
| `CALL:ANSWER` | 接听(`Voice.answer`) | `ACK:CALL:ok,answer_...` |
| `TTS:<文本>` | 语音播报(`quectel.Audio` tts，音量 80/喇叭 8) | `ACK:TTS:ok,...` |

下行 socket 用非阻塞 `settimeout(0)` 轮询，绝不阻塞上传循环。

### 5.3 BLE GATT(设备名 `200helmet`)

| 项目 | 值 |
|---|---|
| 服务 UUID | `0xFFE0` |
| 遥测特征 | `0xFFE1`(READ | NOTIFY) |
| 灯控特征 | `0xFFE2`(READ | WRITE) |
| CCCD | `0x2902` |
| 配对 PIN | `123456`(best-effort，多数固件不生效) |

**遥测帧**(设备 → central，READ 值 + NOTIFY): `200,1,BPM,SPD,SAT,GPS,201`
- `200`=帧头, `1`=版本, `BPM`=心率, `SPD`=速度(km/h 四舍五入), `SAT`=卫星数, `GPS`=定位有效(sat≥4 且经纬≠0 则 1), `201`=帧尾。开机帧 `200,1,201`。

**灯控帧**(central → 设备，写 `0xFFE2`): `210,HEAD,LEFT,RIGHT,211`
- `210`=帧头, `HEAD/LEFT/RIGHT`∈{0,1} 头灯/左灯/右灯, `211`=帧尾。空帧 `210,0,0,0,211`(13 字节)。
- 兼容 8 段 PC 工具格式 `210,001,021,SEQ,HEAD,LEFT,RIGHT,211`。

> 已验证坑: EC200U **广播地址 ≠ `AT+QBTLEADDR?`**(`fec69cb6049c`)，每次 BLE start 换随机静态地址(实测见过 `C29CA3800710/E3CDF12B2367/...` 一长串)，PC 侧必须**按名 `200helmet` 扫描**再连，不能硬编码。

### 5.4 HTTP 音频上传(设备 → `http://114.66.31.212:5000/upload`)
`POST /upload HTTP/1.1`，头含 `Host / Connection: close / Content-Type: audio/wav / X-Filename: rec_XX.wav / Content-Length`，body 为裸 WAV 字节流(512B/块，块间 100ms)。返回 200 视为成功。

## 6. 数据流与工作流程

启动序列: 上电 → C 层网络初始化(~10s) → `boot.py` sleep 8s(t≈10~18s 为 REPL 抢占窗口)→ `main.py` → `init_sensors()`(ADC/I2C/LCD/头灯)→ 起上传线程(15s 后连网)→ 起音频线程 → 主线程 30s 后延迟启动 BLE + 灯效。

```mermaid
flowchart TD
  boot["boot.py 睡 8s"] --> main["main.py 初始化"]
  main --> sensors["init_sensors 采集平面"]
  sensors --> ldr["LDR ADC(PC5)"]
  sensors --> i2c["I2C1 100kHz: AHT20 0x38 / LIS2DH12 0x19 / MAX30102 0x57"]
  sensors --> lcd["ST7735 LCD(SPI1)"]
  main --> up["upload_loop 上传线程"]
  main --> au["audio_loop 录音线程"]
  main --> lp["主循环: BLE 延启 + 灯效"]

  up --> gnss["GNSS get_location(10s)"]
  up --> frame["组 15 字段 CSV 帧(1Hz)"]
  frame --> tcp["TCP 上行 114.66.31.212:9001"]
  tcp --> down["轮询下行: PING/CALL/TTS/CFG"]
  down --> voice["quectel.Voice / Audio TTS"]

  lp --> ble["helmet_ble 广播 200helmet"]
  ble --> telem["遥测 0xFFE1 帧 200,1,BPM,SPD,SAT,GPS,201"]
  ble --> light["灯控 0xFFE2 收 210,H,L,R,211"]
  light --> ws["ws2812_light 左灯条 G8 流光"]
  lp --> head["head_light PF6 硬件 PWM 波浪"]

  au --> rec["按 C13 录 5s WAV → SD"]
  rec --> http["HTTP :5000 /upload 上传"]
  au -. busy_cb .-> ble
```

关键并发约束: `at_lock` 把 BLE/GNSS/TCP 串行化；录音 `busy` 时停 BLE + 关 TCP 独占 AT，录完延时 10s 重启 BLE；I2C 失败进 5s 冷却。

## 7. 关键技术与攻坚

### 7.1 "BLE 广播杀死 AT/TCP" 是假象 —— 真凶 G9=USART6_RX
- **问题**: BLE 广播一开，EC200U 的 `QISEND/QIOPEN/QGPSLOC/ATI/CREG` 100% 超时(39 连超时不恢复)，与 BLE 启动完美时间相关。曾被列为"BLE↔LTE 共存冲突"第 1 嫌疑。
- **根因**: `ws2812_light.py` 把右转向灯条数据脚配到 **G9(PG9)**，而 PG9 正是 EC200U AT 链路的 **USART6_RX**。`Pin("G9",OUT)` 执行瞬间 F413 永远收不到模块回复(发送仍正常)，整条 uart1 接收路径失效。它只在 BLE 启动成功后被调(`Helmet BLE ready → init_light_control()`)，造成长期误导。
- **证据链**: ①失败态从 COM45 查 socket 仍 connected(排除模块)；②ble_at_probe 下 ATI/CREG 同样全超时(整条 RX 死)；③极简脚本只跑 BLE 12 步不跑灯效 → ATI/CREG 毫秒级正常；④pin-kill 单变量: G7/G8 输出 AT 正常，**G9 输出 AT 立即全灭，G9 恢复 `Pin.ALT alt=8`(USART6_RX) AT 立即复活**。
- **解决**: 右灯条脚置空 `()`；新增 `FORBIDDEN_PIN_NAMES=("G9","PG9","G14","PG14")` 黑名单;删除 `advertising_gnss_gate` 让 GNSS 与广播并行；`connect_tcp_with_ble_gate` 不再"停 BLE 再连 TCP"。修复后 **QISEND 196/196=100%，AT 超时 0，GNSS 并行 27 次拿到 23 次真实定位，4G TCP+BLE+GNSS 零失败共存**。

### 7.2 PC↔200U BLE 双向数据打通 + 适配器坑
- **问题**: 本机 Realtek 蓝牙 bleak/WinRT 扫 0 设备，直连 NULL。
- **根因/解决**: Realtek 适配器 BLE 扫描会卡死 → 用 WinRT `Windows.Devices.Radios.Radio` 把蓝牙 **off→on 切一次电源(无需管理员)**，再扫一次到 32 个设备(含两个 `200helmet`)。灯控写 `0xFFE2`(PC→200U)**100% 可靠**(COM40 实时打印 `light cmd seq=n head=..`)。

### 7.3 实时遥测 NOTIFY 的签名与非确定性
- **问题**: 连接后 READ `0xFFE1` 只回开机帧 `200,1,201`(EC200U GATT server 连接后 `set_character_value` 不刷新已连 central 的 READ)；要实时必须 NOTIFY。
- **根因**: 首版 NOTIFY 返回 -5，定位为**竞态 + 一次失败永久关 notify** 的 bug(板子在 PC 写 CCCD 前就发)。签名探测(REPL introspect)确认 **`quectel.BLE.notify(short_uuid, byte_len, raw_string)`** 取 3 参(hex→-5，char_id→-6，缺 len→"value is empty")。
- **解决**: `NOTIFY_ATTEMPT_ENABLED=True` + 失败不锁、每 tick 重试。签名发现轮询里**真把实时帧推到 PC**(一条连接内 3 次成功)，但经 Realtek 适配器 CCCD 订阅**非确定性**(WinRT 报 Success 而外设侧 CCCD 常未真使能)。结论: 要可靠 200U→PC 实时遥测**换手机 nRF Connect 或正常 dongle**，板端代码已是正确实现。

### 7.4 板载 I2C 传感器 ENODEV 真因 = S502 切在模组侧
- **问题**: 温湿度/三轴 I2C 扫描全空。
- **根因/解决**: 硬件开关 **S502** 把这条传感器 I2C 总线切到了 EC200U 模组侧。拨到 **ARDU(MCU) 侧 + 整板断电重上电**(pyocd 复位清不掉卡死从机) → `scan=['0x19','0x38','0x57']`，AHT20 读 24.9°C/55.6%，LIS2DH12 静止 Z≈9.8(1g)。

### 7.5 头灯从 PC12 迁到 PF6 消除频闪
- **问题**: 头灯原在 PC12，PC12 无 `TIMx_CHy` 只能软件 PWM，低亮必闪。
- **解决**: 移到 **PF6=TIM10_CH1**，`pyb.Timer(10)` 硬件 PWM 载波(全程不进 Python，零频闪，MIN_DUTY 可 0)，包络由 50Hz 轻量线程更新；硬件失败自动回落 PF6 软件 PWM。

### 7.6 EC200U AT 通路的防御性限速
- BLE/GNSS/TCP 共用同一固件 AT client，Python 级调度无法完全隔离 C 层 AT。故采用 `REPORT_HZ=1`、`GPS_QUERY_INTERVAL_MS=10000`、`NETWORK_START_DELAY_MS=15000`、`HELMET_BLE_BOOT_DELAY_MS=30000`、AT 冷却 350ms/1000ms/5000ms 的保守节流 + `at_lock` 串行化。这是对 AT 超时级联的防御，而非随意设值(根因消除后可按需上调)。

## 8. 部署 / 运行 / 状态

### 8.1 部署(deploy_f413.py)
- 走 **COM40** raw-REPL。关键约束: 必须在 `boot.py` 的 8s sleep 窗口内(复位后第 **10~18s**)连发 `Ctrl+C` 抢 REPL，否则 main.py 的 `_thread` 日志刷屏会污染 raw-REPL 解析。
- 流程: `pyocd commander -t cortex_m -M under-reset -c reset` 复位 → 25s 内狂发 `\x03` 直到出现 `boot.py`+`KeyboardInterrupt` → 静默 2s 确认 → 进 raw REPL(`\x01`)→ base64 **768B/块**写 `/flash` → `uos.stat` 逐文件大小校验。
- 用法: `deploy_f413.py <code_dir> [files...]`；`F413_PORT=COMxx` 覆盖端口(重插 USB 后 COM 会变)。

### 8.2 运行态(2026-06-13 验证)
- **在用且正常**: EC200U LTE 数据 + TCP 上行(1Hz)、GNSS(已定位 12 星)、BLE 广播 `200helmet`、头灯 PF6 波浪、左灯条 G8 流光、音频录制/上传链、SIM/网络。
- **使能但本台未接**: 视测试台，LCD(SPI1)疑未接(初始化静默失败)。
- **明确禁用**: 右转向灯条(缺物理脚，G9/G14 永久黑名单)。
- 板上当前运行 = 修复版(DIAG_MODE="normal")，头灯常驻流光、advertising 中。

### 8.3 永久硬约束
**G9/PG9/G14/PG14 = EC200U AT(USART6 RX/TX) 永不可做 GPIO**(CN10 pin16/pin14 = D0/D1)。任何灯条/GPIO 扩展必须避开，并选 CN10 其它空闲脚(D2~D7、A6~A8、TIM 扩展脚等)。

### 8.4 调试端口速查
| 口 | 用途 |
|---|---|
| COM40 | F413 控制台/REPL(重插变 COM49) |
| COM45 | EC200U USB AT |
| COM43/44/42/47-48 | Diag / MOS / NMEA / CP-AP Log |
| pyocd | 复位(STLink，与 COM 无关) |
