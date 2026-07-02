# UniKnect F413 + EC200U 调试归档（2026-06-13）

硬件 = **NUCLEO-F413ZH（STM32F413ZHT6，跑定制 MicroPython）+ UniKnect Gen1-PRO 扩展板（板载 EC200U 4G + 光敏/温湿度/G-Sensor）**，Arduino UNO 接口垂直堆叠。
原始工作目录 `E:\2026socchina\200U_in_test`（含全部 runtime_*.log 证据，未归档以保持精简）。

## 目录

| 目录 | 内容 |
|---|---|
| `device-code/` | **设备侧最终方案代码**（已修复，板上即此版）：`main.py` `helmet_ble.py` `ws2812_light.py` `boot.py` `heartRate.py` `MAX30105.py` `audio_record_uploader.py` |
| `tools/` | **可执行工具**：PC 端 BLE（C# WinRT，.cs+.exe）+ 设备部署/探测脚本（Python） |
| `reports/` | 方案与排障报告（5 份 + 原始 issue 摘要） |
| `pinout/` | NUCLEO-F413ZH 官方引脚图（CN7-CN12）+ UM1974 手册 + 索引 |

## 核心结论 / 方案（详见 reports/）

1. **「BLE 广播杀死 AT/TCP」是假象** —— 真凶是 `ws2812_light.py` 把右转向灯配到 **G9 = USART6_RX**，`Pin("G9",OUT)` 切断 F413 收 EC200U 回复 → 全部 AT 100% 超时。已修：黑名单 `G9/PG9/G14/PG14`，右灯条留空。修复后 4G TCP(196/196)+GNSS+BLE 广播并行零失败。→ `FIX_REPORT`
2. **PC ↔ 200U BLE 双向数据已打通** → `BLE_PC_TEST_REPORT`：
   - 本机 Realtek 适配器 BLE 扫描会卡死 → **WinRT Radio off/on 切一下电源即恢复**（无需管理员）。
   - EC200U **广播地址 ≠ `AT+QBTLEADDR?`，且每次 BLE start 变**（随机静态地址）→ 必须**按名 `200helmet` 扫描**再连，不能硬编码。
   - 写灯控 0xFFE2（PC→200U）**100% 可靠**；`quectel.BLE.notify` 正确签名 = **`notify(short_uuid, byte_len, raw_string)`**（探测得；hex→-5，char_id→-6，缺 len→"value is empty"）；但实时 NOTIFY 经 Realtek CCCD 订阅**不稳定**，要可靠实时遥测用手机 nRF Connect。
3. **板载 I2C 传感器 ENODEV 真因 = `S502` 开关切在模组侧** → 拨到 **`ARDU`(MCU) 侧 + 整板断电重上电**（pyocd 复位清不掉卡死的 I2C 从机）。地址：温湿度 AHT20=**0x38**、三轴 LIS2DH12=**0x19**、心率 MAX30102（外接）=**0x57**；光敏 GL5528 走 ADC **PC5**。→ `PERIPHERALS_STATUS`
4. **引脚对照**：F413 功能↔引脚总表见 `reports/PIN_MAP_F413_20260613.md`；连接器实物图见 `pinout/`（CN10 在 `CN7_CN10_Zio_right.png` 下半）。
5. **当前灯条/传感器定位**：实物只有**一条 WS2812 灯条，在 G8（=左灯，代码已配）**；MAX30102 外接在 I2C 0x57。头灯 G7、右灯条均未接。两者用现固件即插即用。

## 工具速查（tools/）

> COM 口：F413 控制台/REPL = **COM40**（重插 USB 后变过 **COM49**，会变；脚本里 `PORT` 写死，换口需改）。EC200U USB AT = **COM45**（仅模组 USB 插上时）。复位用 pyocd（走 STLink，与 COM 无关）。

设备侧（Python，需 pyserial + pyocd；pyocd cwd 用 quecpython-dev-skill 目录）：
- `deploy_f413.py <code_dir> [files...]` — 抢 boot.py 窗口 raw-REPL base64 部署到 /flash + 大小校验
- `run_test.py <秒> <日志>` — 复位 + 带时间戳抓 COM 日志
- `passive_read.py <秒>` — 不复位被动抓 COM
- `probe_sensors.py` — 抢 REPL 扫 I2C + 读 LDR/AHT20/LIS2DH12/MAX30102
- `find_ws2812.py` — WS2812 数据脚定位（逐脚/分组闪烁，肉眼判定）
- `probe_ble_notify.py` — REPL introspect `quectel.BLE`（探出 notify 取 3 参）
- `at_probe_ec200u.py` — COM45 只读 AT 探 EC200U（SIM/网络/GNSS/BLE/温度…）

PC 侧（C# WinRT BLE，.exe 可直接跑；源码 .cs 同名）：
- `blescan.exe [秒]` — 广播扫描
- `blecon.exe <addr>` — 直连只读（addr=当前广播地址，不是 QBTLEADDR）
- `blefull.exe <addr> [灯帧]` — 直连 + 读遥测 0xFFE1 + 写灯控 0xFFE2
- `blenotify.exe [扫秒] [听秒]` — **按名扫描**+连接+订阅 CCCD+收 NOTIFY+写灯控
- `ble_enum.exe [秒]` — DeviceWatcher 关联端点枚举
- 编译：`csc v4.0.30319` + `Windows.winmd`(UnionMetadata 10.0.26100.0) + `.NETFramework\v4.8\Facades`

## 永久硬约束

**G9/PG9/G14/PG14 = EC200U AT(USART6 RX/TX) 永不可做 GPIO**（CN10 pin16/pin14 = D0/D1）。
