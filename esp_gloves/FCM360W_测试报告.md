# Quectel FCM360W 模组测试报告

> 测试日期：2026-03-27
> 测试人员：Neko
> 串口工具：pyserial + raw REPL
> 连接方式：CH342 双口 USB 转串口（COM88/COM89）

---

## 1. 设备基本信息

| 项目 | 值 |
|------|----|
| 模组型号 | FCM360W |
| 芯片方案 | Eswin ECR6600F |
| 制造商 | Quectel |
| 固件版本 (OCPU) | FCM360WAAR02A01M04_OCPU_QPY |
| 固件版本 (CLI) | FCM360WAAR11A02_CC.bin |
| SDK 版本 | ECR6600F_v2.1.64_yiyuan |
| QuecPython 版本 | v1.12 (2024-06-05) |
| Release | 1.13.0 |
| 序列号 | P1N25AA0Y00192508 |
| STA MAC | 00:9c:17:26:50:d0 |
| AP MAC | 00:9c:17:26:50:d1 |
| BLE MAC | 00:9c:17:26:48:59 |

---

## 2. 串口说明

| 端口 | 角色 | 波特率 | 说明 |
|------|------|--------|------|
| COM88 (Port A) | CLI 控制台 | 115200 | standalone 模式，支持 WiFi/BLE/系统命令 |
| COM89 (Port B) | QuecPython REPL | 115200 | 需 Ctrl+A 进入 raw REPL，每次 USB 枚举仅可交互一次 |

**已知限制**：COM89 的 raw REPL 在首次连接交互后不再响应输入，需物理拔插 USB 重新枚举才能恢复。Thonny 可正常使用（内部也走 raw REPL）。

---

## 3. 支持的 QuecPython 包（共 40+）

### 3.1 核心系统
| 模块 | 说明 |
|------|------|
| `machine` | 硬件控制（Pin, I2C, SPI, UART, Timer, RTC, WDT, ExtInt） |
| `misc` | ADC, PWM, Power 管理 |
| `uos` | 文件系统操作 |
| `usys` / `sys` | 系统信息 |
| `gc` | 垃圾回收 |
| `micropython` | MicroPython 内部 |
| `_thread` | 多线程支持 |
| `builtins` | 内建函数 |

### 3.2 网络通信
| 模块 | 说明 |
|------|------|
| `network` | WiFi 网络（STA/AP/STA+AP 模式） |
| `ble` | 蓝牙低功耗（GATT Server/Client, iBeacon, 扫描） |
| `usocket` | Socket 编程 |
| `request` | HTTP 请求 |
| `umqtt` | MQTT 客户端 |

### 3.3 数据处理
| 模块 | 说明 |
|------|------|
| `ujson` | JSON 解析 |
| `ubinascii` | 二进制/ASCII 转换 |
| `uhashlib` | 哈希算法 |
| `ure` | 正则表达式 |
| `ustruct` | 结构体打包/解包 |
| `ucollections` | 集合类型 |
| `uarray` | 数组 |
| `uerrno` | 错误码 |
| `uio` | IO 流 |

### 3.4 工具与OTA
| 模块 | 说明 |
|------|------|
| `utime` / `time` | 时间函数 |
| `urandom` | 随机数 |
| `osTimer` | 系统定时器 |
| `log` | 日志系统 |
| `pm` | 电源管理 |
| `fota` | 固件OTA升级 |
| `app_fota` | 应用OTA升级 |
| `backup_restore` | 备份恢复 |
| `checkNet` | 网络检测 |
| `checksum` / `file_crc32` | 校验 |
| `ymodem` | Ymodem 文件传输 |
| `SecureData` | 安全数据存储 |
| `modem` | 设备信息查询 |
| `ql_fs` | 文件系统扩展 |
| `queue` | 队列 |
| `utils` | 工具函数 |
| `sys_bus` | 系统总线 |

---

## 4. 引脚功能详情

### 4.1 machine 硬件接口总览

| 接口 | 实例数 | 说明 |
|------|--------|------|
| **GPIO Pin** | GPIO0~GPIO19 (20个) | 数字输入/输出，支持上拉/下拉/浮空，支持 blink |
| **ExtInt** | GPIO0 起 | 外部中断，支持上升沿/下降沿/双沿触发，带计数器 |
| **I2C** | I2C0 (1路) | 标准/快速/增强快速模式 |
| **SPI** | SPI0 (1路) | 支持读/写/读写同步 |
| **UART** | UART0, UART2, REPL_UART (3路) | 异步串口，支持回调 |
| **Timer** | Timer0~Timer3 (4路) | 单次/周期模式 |
| **RTC** | 1路 | 实时时钟，支持闹钟和回调 |
| **WDT** | 1路 | 看门狗定时器 |
| **ADC** | ADC0, ADC1, ADC2 (3路) | 模数转换 |
| **PWM** | PWM0~PWM5 (6路) | 脉宽调制，精度从亚微秒到毫秒级 |

### 4.2 GPIO 引脚状态（上电默认）

| GPIO | 方向 | 电平 | 状态说明 |
|------|------|------|----------|
| **GPIO0** | -2 | -2 | 特殊引脚（可能为系统保留） |
| GPIO1 | -1 | -1 | 已复用（UART/SPI/I2C 等外设） |
| GPIO2 | -1 | -1 | 已复用 |
| GPIO3 | -1 | -1 | 已复用 |
| GPIO4 | -1 | -1 | 已复用 |
| GPIO5 | -1 | -1 | 已复用 |
| **GPIO6** | OUT | LOW | 可用，默认输出低 |
| **GPIO7** | OUT | LOW | 可用，默认输出低 |
| **GPIO8** | OUT | LOW | 可用，默认输出低 |
| **GPIO9** | OUT | LOW | 可用，默认输出低 |
| **GPIO10** | OUT | LOW | 可用，默认输出低 |
| GPIO11 | -1 | -1 | 已复用 |
| **GPIO12** | OUT | LOW | 可用，默认输出低 |
| **GPIO13** | OUT | LOW | 可用，默认输出低 |
| **GPIO14** | OUT | LOW | 可用，默认输出低 |
| **GPIO15** | OUT | LOW | 可用，默认输出低 |
| **GPIO16** | OUT | LOW | 可用，默认输出低 |
| GPIO17 | -1 | -1 | 已复用 |
| GPIO18 | -1 | -1 | 已复用 |
| **GPIO19** | OUT | LOW | 可用，默认输出低 |

**可直接使用的 GPIO**: 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 19（共 **11 个**）
**已被外设复用的 GPIO**: 1, 2, 3, 4, 5, 11, 17, 18（共 **8 个**）
**特殊引脚**: GPIO0

### 4.3 Pin API 说明

```python
from machine import Pin

# 初始化为输出
led = Pin(6, Pin.OUT, Pin.PULL_DISABLE, 0)

# 读写
led.on()          # 输出高
led.off()         # 输出低
led.write(1)      # 输出高
val = led.read()  # 读取电平

# 方向控制
led.set_dir(Pin.IN)   # 设为输入
led.set_dir(Pin.OUT)  # 设为输出
d = led.get_dir()     # 获取方向 (0=IN, 1=OUT)

# LED 闪烁
led.blink(Pin.BLINK_ON)   # 开始闪烁
led.blink(Pin.BLINK_OFF)  # 停止闪烁
```

---

## 5. 网络能力

### 5.1 WiFi
| 模式 | 常量 | 说明 |
|------|------|------|
| STA | `network.STA_MODE` | 站点模式，连接路由器 |
| AP | `network.AP_MODE` | 热点模式 |
| STA+AP | `network.AP_STA_MODE` | 混合模式 |

CLI 命令（COM88）: `sta`, `softap`, `ql_wifi_sta`, `ql_wifi_scan`, `ql_wifi_stop`, `wifistate`, `ifconfig`, `ping`, `iperf`

### 5.2 BLE
| 功能 | 说明 |
|------|------|
| GATT Server | 创建服务/特征/描述符，发送 Notification/Indication |
| GATT Client | 发现服务，读写特征值 |
| 广播 | 自定义广播数据/扫描响应数据 |
| 扫描 | 扫描周围 BLE 设备，支持过滤 |
| iBeacon | 读写 iBeacon 配置和数据 |
| MTU | 支持 MTU 交换 |

### 5.3 应用层协议
- **HTTP**: `request` 模块 + CLI `ql_httpserver`
- **MQTT**: `umqtt` 模块
- **Socket**: `usocket` 模块（TCP/UDP）
- **SNTP**: CLI `sntp` 命令（时间同步）

---

## 6. 文件系统

| 路径 | 类型 | 大小 | 内容 |
|------|------|------|------|
| `/usr/` | 目录 | - | 用户文件存储区 |
| `/usr/system_config.json` | 文件 | 15 bytes | `{"replFlag": 0}` |
| `/bak/` | 目录 | - | 备份目录（空） |

---

## 7. OTA 升级能力

| 模块 | 方法 | 说明 |
|------|------|------|
| `fota` | write, flush, verify | 底层固件写入与校验 |
| `fota` | httpDownload | HTTP 方式下载固件 |
| `app_fota` | AppFotaPkgMount | 应用固件包挂载 |
| `app_fota` | app_fota_download | 应用固件下载 |
| `app_fota` | app_fota_updater | 应用固件更新 |
| `backup_restore` | bak_update, bak_file | 备份与恢复 |
| `ymodem` | - | Ymodem 协议文件传输 |

---

## 8. CLI 命令汇总（COM88 端口）

| 类别 | 命令 | 说明 |
|------|------|------|
| **WiFi STA** | `sta`, `ql_wifi_sta`, `ql_wifi_scan`, `ql_wifi_stop`, `wifistate` | 站点模式控制 |
| **WiFi AP** | `softap` | 热点模式 |
| **网络工具** | `ifconfig`, `ping`, `iperf`, `sntp`, `telnet` | 网络配置与测试 |
| **HTTP** | `ql_httpserver` | HTTP 服务器 |
| **BLE** | `ble`, `ble_switch_mode`, `bch`, `hci`, `rx_dump`, `b2w_ch` | 蓝牙控制 |
| **抓包** | `sniffer_start`, `sniffer_stop`, `recv_mgmt_start/stop` | WiFi 抓包 |
| **系统** | `reboot`, `log`, `log_prefix`, `wdt`, `assert` | 系统管理 |
| **内存** | `read`, `write` | 32位内存读写 |
| **eFuse** | `efuse` | eFuse 读写 |
| **NV存储** | `anvg/anvs/anvd` | AMT NV 读写删 |
| **NV存储** | `cnvg/cnvs/cnvd` | 客户 NV 读写删 |
| **NV存储** | `dnvg/dnvs/dnvd` | 开发 NV 读写删 |
| **产测** | `adc`, `mac`, `btmac`, `sn`, `scan` | 工厂测试 |
| **配置** | `set_mac`, `set_sn`, `set_project_id` | 设备信息写入 |
| **查询** | `get_version`, `get_mac`, `get_sn`, `get_project_id`, `get_version_type` | 设备信息读取 |
| **电源** | `ql_set_sleep_mode` | 睡眠模式 |
| **WPA** | `wpa`, `wpb` | WPA 命令行 |
| **回显** | `echoclose`, `echoread` | 串口回显控制 |
| **SC** | `sc_test` | SmartConfig 测试 |
| **其他** | `show`, `help`, `part`, `send_action`, `wifi_check_mac` | 辅助命令 |

---

## 9. 备份文件清单

```
E:\2026socchina\fcm360\
├── FCM360W_测试报告.md          ← 本报告
├── device_info.md               ← 设备详细信息（结构化）
└── fs\
    └── usr\
        └── system_config.json   ← 设备文件系统备份
```

**注意**：固件二进制（flash 内容）无法通过 QuecPython REPL 导出。如需完整固件备份，请使用：
- **QPYcom** (Quectel 官方工具) 的固件读取功能
- **ESWIN** 芯片烧录工具直接读取 flash

---

## 10. 测试结论

1. **FCM360W 是一款 WiFi+BLE 双模通信模组**，基于 Eswin ECR6600F 芯片，运行 QuecPython v1.12
2. **支持 11 个可用 GPIO**（6-10, 12-16, 19），具备 I2C/SPI/UART/ADC/PWM 等丰富外设
3. **WiFi 支持 STA/AP/STA+AP 三种模式**，BLE 支持完整的 GATT Server/Client 和 iBeacon
4. **应用层支持 HTTP/MQTT/Socket**，适合 IoT 场景
5. **COM89 存在 raw REPL 单次交互限制**，每次 USB 插拔后仅可进行一次 raw REPL 会话，属于固件 bug
6. **文件系统仅包含一个配置文件**，设备出厂状态干净
