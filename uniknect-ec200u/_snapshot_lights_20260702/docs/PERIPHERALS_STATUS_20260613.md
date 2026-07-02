# EC200U 头盔板 外设使用情况探测 — 2026-06-13

数据来源：部署代码静态分析 + `runtime_final_clean_boot.log` 开机日志 + COM45 实时 AT 探测（`at_probe_ec200u.py`）。
硬件 = NUCLEO-F413ZH（定制 MicroPython，跑 main.py）+ EC200U（标准 AT 固件 EC200UCNAAR03A15M08）。

## A. F413 载板外设（main.py 驱动）

| 外设 | 接口 / 引脚 | 代码开关 | 当前状态 |
|---|---|---|---|
| EC200U AT 链路 | USART6 / uart1，**PG9=RX, PG14=TX**（ZIO D0/D1） | C 层 AT client | ✅ 活跃（socket0 绑定 uart1） |
| I2C1 总线 | `machine.I2C(1)` @100kHz | — | ✅ scan=`['0x19','0x38','0x57']`（S502→MCU+断电后稳定；含外接 MAX30102） |
| ├ 温湿度 AH20-F(AHT20) | I2C1 @ **0x38**，**板载** | — | ✅ **24.9°C / 55.6%**，主程序初始化成功 |
| ├ 三轴 LIS2DH12TR(G-Sensor) | I2C1 @ **0x19**，**板载** | — | ✅ 静止 **Z≈9.8 m/s²(1g)**，主程序初始化成功 |
| └ 心率 MAX30102 | I2C1 @ **0x57** | `MAX30102_ENABLED=True` | ✅ **已外接**（scan 见 0x57，begin=True，IR/RED 出数）；代码按 0x57 初始化，即插即用 |
| LCD ST7735 | `machine.SPI(1)` @40MHz，DC=**F12**，CS=**D14** | — | ⚠️ 初始化静默失败也不报错；本台大概率未接 |
| 光敏 GL5528(R316) | `machine.ADC(Pin('C5'))` | — | ✅ **实测可读**（read_u16=23365 ≈1.18V），与 S502 无关 |
| 头灯 HEAD | **GPIO G7** 输出 | `LIGHT_CONTROL_ENABLED=True` | ✅ ready |
| 左转向灯条 | **WS2812 @ G8**，18 LED，`machine.bitstream` | — | ✅ ready |
| 右转向灯条 | WS2812，引脚 = `()` 空 | `RIGHT_DATA_PIN_NAMES=()` | ❌ 禁用（物理脚从未确认；**G9/G14 黑名单**） |
| 录音按钮 | **GPIO C13**，pull DOWN | — | ✅ “Press C13 once to record” |
| 音频录制/上传 | quectel 麦克风/编解码 → SD 卡 `SD:rec_*.wav` → HTTP :5000 | — | ✅ Audio init True，线程运行中 |
| 喇叭 / TTS | quectel audio | 喇叭音量 8 / TTS 80 | 已初始化 |
| BLE（经 EC200U） | `quectel.BLE` | `HELMET_BLE_ENABLED=True` | ✅ advertising `200helmet` |

> **已解决（2026-06-13）**：AH20-F 温湿度 + LIS2DH12 三轴是**板载**外设，之前 ENODEV 不是没接线，而是硬件开关 **S502「I2C 设备控制选择开关」**（板卡图例 #6）拨在了 **EC200U 模组侧**——它在 MCU(F413) ↔ EC200U 模组 间切换这条传感器 I2C 总线。
> 修复步骤：① 把 **S502 拨到 MCU 侧并卡到位**；② **整板断电重上电**（拨 S502 后若出现 `ETIMEDOUT(110)` 是从机把总线拉死了，`pyocd`/MCU 复位清不掉，必须断电）。完成后 `scan=['0x19','0x38']`、AHT20 读 24.9°C/55.6%、LIS2DH12 静止 Z≈9.8(1g)、主程序 aht/imu 初始化成功。
> MAX30102 心率是 helmet 件、此扩展板没有，ENODEV 正常。依据：官方 `QADP-EC200U-Arduino V1.0使用说明` 表1/表2 + `examples/application.py`。

## B. EC200U 模组外设/功能（COM45 实时 AT）

| 功能 | 实时状态 |
|---|---|
| 模组/固件 | Quectel EC200U，`EC200UCNAAR03A15M08` |
| SIM | READY；ICCID `898604151525D0728482`；IMSI `460043564221453`（中国移动） |
| 信号 | `CSQ: 29,99`（≈ -58 dBm，良好） |
| 网络 | **FDD-LTE 中国移动**（46000），Band 8，EARFCN 3590；CREG/CEREG = 0,1 已注册 |
| 数据/PDP | context1 active，IP `10.92.147.48`（context2 未用） |
| TCP socket | `socket0 → 114.66.31.212:9001`，绑定 uart1，活跃（1Hz 上行遥测） |
| GNSS | 已上电（`QGPS:1`，constellation cfg 5）；**现已定位** `24.56031,118.58365`（厦门），**12 星**，HDOP 3.0 |
| BLE | addr `fec69cb6049c`；advertising svc `0xFFE0` / telem `0xFFE1` / light `0xFFE2` |
| 模组温度 | `QTEMP: 29°C` |
| EC200U 自带 ADC | ADC0=676mV、ADC1=670mV（悬空/未接业务） |
| 低功耗 | `QSCLK:0`（睡眠禁用） |
| URC 路由 | `urcport = usbat` |
| USB 枚举口 | COM45 AT / COM43 Diag / COM44 MOS / COM42 NMEA / COM47-48 CP/AP Log |

## C. 结论速览

- **在用且正常**：EC200U LTE 数据 + TCP 上行、GNSS（已定位 12 星）、BLE 广播、头灯 G7、左灯条 G8、音频录制/上传链、SIM/网络。
- **使能但本台未接硬件**：I2C 三传感器（心率/加速度/温湿度）→ ENODEV；LCD（SPI1）疑未接。
- **明确禁用**：右转向灯条（缺物理脚，且 G9/G14 永久黑名单 = EC200U USART6 RX/TX）。
- **占用关键引脚**：PG9/PG14 = EC200U AT（不可作 GPIO）；G7 头灯；G8 左灯条；C5 LDR-ADC；C13 录音键；F12/D14 = LCD SPI 控制脚。

探测脚本：`at_probe_ec200u.py`（COM45 只读 AT，可复跑）。
