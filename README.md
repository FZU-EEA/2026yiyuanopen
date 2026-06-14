# 2026 移远科技 · 智能骑行头盔 + AR 眼镜融合系统

> 融合**边缘 AI 安全骑行头盔**、**光波导 AR 眼镜 HUD**、**穿戴手套协同**与**智能家居中控**的一体化嵌入式系统；
> 各设备通过 BLE 设备网络互联，眼镜在「骑行模式 / 居家模式」间自动切换。

## 作品简介

本作品基于 **STM32 NUCLEO-F413ZH** 与移远 **UniKnect Gen1-PRO** 平台，采用 QuecPython 开发，构建融合边缘 AI、多模态感知与增强现实显示的智能骑行头盔系统。系统通过自研 SHB-Bus 模块化总线实现 IMU 导航、心率监测、激光雷达等多源传感器即插即用。

前置边缘 AI 模组搭载轻量化目标检测模型，实现碰撞预警与行车记录，事故触发时自动锁定关键片段经 4G 上传云端留存证据。光波导 HUD 将骑行数据、导航与 AI 预警以增强现实方式投射至视野，实现目不离路的安全交互。

通过 BLE 自研 SHP 协议与 FCM360 智能手套构建穿戴协同生态，支持 AI 手势控制、双设备碰撞联合确认及 SOS 紧急求助。算法层采用端云协同架构，边缘端 TinyML 实现三级碰撞识别与实时风险评分，云端基于骑行大数据持续优化预警策略，手势识别延迟低于 150ms。

---

## 系统组成与代码映射

> 上方简介为参赛作品整体方案；下表是仓库内已落地的实现及其对应硬件与目录（部分能力如激光雷达、SHB-Bus 命名、TinyML 三级识别属方案规划，代码持续迭代中）。

| 模块 | 简介中的角色 | 硬件平台 | 代码目录 |
|------|--------------|----------|----------|
| **骑行头盔主机** | 头盔主控 · 多模态感知 · 4G 上云 | NUCLEO-F413ZH (STM32F413, 定制 MicroPython) + UniKnect Gen1-PRO (板载 EC200U 4G / 光敏 / 温湿度 / G-Sensor) | [`uniknect-ec200u/f413-200u-bringup-20260613/`](uniknect-ec200u/f413-200u-bringup-20260613/ARCHIVE_README.md) |
| **AR 眼镜 · 光波导 HUD** | 增强现实显示端（骑行模式） | Radxa Cubie A7Z (aarch64) | [`a7z_ar/ar-hud-slint/`](a7z_ar/ar-hud-slint/) |
| **AR 眼镜 · 居家界面** | 家居模式 UI | Radxa Cubie A7Z | [`a7z_ar/smart_home_slint_a7z/`](a7z_ar/smart_home_slint_a7z/) |
| **模式仲裁 / BLE 中枢** | 骑行↔居家自动切换、唯一 BLE central | A7Z | [`a7z_ar/ar-mode-switcher/`](a7z_ar/ar-mode-switcher/) · [`ar-ble-hub/`](a7z_ar/ar-ble-hub/) |
| **智能手套** | SHP 手势控制 · 双设备确认 · SOS | FCM360W (QuecPython)（旧版 XIAO ESP32-S3） | [`esp_gloves/`](esp_gloves/) |
| **设备网络协议** | BLE 连接方案 + 头盔/手套/网关协议 | — | [`a7z_ar/ar-network-spec/`](a7z_ar/ar-network-spec/) |
| **智能家居中控** | 居家场景联动后端 + 本机 UI | QSM368ZP-WF (RK3568) | [`smart-home-backend/`](smart-home-backend/) · [`smart-home-slint/`](smart-home-slint/) |
| **60GHz BSD 盲区雷达** | 后向盲区预警（早期独立件） | ESP32-S3 + MS60-3015 | [`a7z_ar/_archive/AR_hud/BSD/`](a7z_ar/_archive/AR_hud/) |
| **4G 语音助手** | 端云语音交互（独立件） | EC800M-CNLE | [`800M/`](800M/) |
| **Android 配套 App** | 配网 / HUD 遥控 / 家居控制 | Android 15 | [`a7z_ar/optic-android-app/`](a7z_ar/optic-android-app/) |

A7Z（AR 眼镜端）的板侧服务、协议/设计规范、手套固件与部署工具集中在 [`a7z_ar/`](./a7z_ar/README.md)（含 `_archive/` 归档）；网关侧（QSM368ZP）项目留在仓库根目录。

> **说明**：下方第 1–5 节为各子系统的初代实现（Android / pygame 时代）详细记录，写于 2026-06 重组之前，保留作历史参考；当前主线实现以上表目录为准。

---

## 1. XR HUD 导航眼镜

**目录**: `a7z_ar/_archive/AR_hud/HUD/XRHUD`

基于 AR 眼镜的骑行/驾驶 HUD 系统，ESP32 通过 BLE 向 Android App 发送导航数据，App 在摄像头预览上叠加透明 HUD 信息层。

### 架构

```
ESP32-S3 (BLE Server)  ──BLE──>  Android App (HUD Overlay)
  main.py                          MainActivity.kt
  导航模拟数据                       HudView.kt (Canvas 800x480)
  心率/速度/转向灯                    BleManager.kt
```

### 功能

- 后置摄像头实时预览 + HUD 透明叠加，模拟 XR 眼镜透视效果
- 导航信息: 目的地、剩余时间/距离、当前位置、下一转向方向及距离
- 心率监测显示 (带心跳动画)、实时速度
- 左右转向灯侧边光条 (黄色渐变 + 扫光动画)
- 沉浸式全屏模式
- ESP32 端内置完整导航模拟路线 (福大科教园 → 围头湾 → 塘东村 循环)

### BLE 数据协议

```
HR:72;SPD:35;DEST:公司;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n
```

---

## 2. BSD 盲区检测系统

**目录**: `a7z_ar/_archive/AR_hud/BSD/` (固件 + 上位机) + `a7z_ar/_archive/AR_hud/BsdApp/` (Android App)

基于 MS60-3015 60GHz 毫米波雷达模组 (AT6010 SoC) 的汽车盲区检测系统。ESP32-S3 解析雷达 HCI 协议后通过 BLE 和串口同时上报目标信息。

### 架构

```
60GHz 雷达 (UART 921600) ──> ESP32-S3 (解析+桥接) ──BLE──> Android BsdApp
                                  │                          RadarScreen (Compose)
                                  └──USB串口──> PC 上位机      雷达扇形视图
                                                bsd_monitor.py (tkinter)
```

### 固件组件

| 文件 | 功能 |
|------|------|
| `bsd_ble.py` | 完整版: AT6010 HCI 解析 + BLE NUS 服务 + 目标缓存 + WS2812 指示灯 |
| `bsd_bridge.py` | 桥接版: HCI 解析后文本格式输出到 USB 串口 |
| `bsd_radar.py` | 简化版: 3015 模组主动上报模式 UART 驱动 (115200 baud) |
| `bsd_uart.py` | UART 底层驱动 |
| `bsd_test.py` | 测试工具 |

### 上位机

| 文件 | 功能 |
|------|------|
| `bsd_monitor.py` | PC 端 tkinter 图形化雷达监控 (扇形视图、目标追踪、区域报警) |
| `bsd_monitor_linux.py` | Linux 适配版 |
| `bsd_gui.py` | GUI 工具 |
| `bsd_com_monitor.py` | 串口监控工具 |

### Android App (BsdApp)

Jetpack Compose 构建的 BSD 监控 App，暗色主题适配头盔 HUD 场景:

- BLE 扫描连接 → 雷达数据实时显示
- `RadarCanvas`: 自定义 Compose Canvas 雷达扇形视图
- 目标距离/角度/速度实时标注
- 区域划分 (左盲区/中心/右盲区) 报警

### AT6010 HCI 帧格式

```
5A | LEN | TYPE(0x07) | payload | CHECK
BSD payload: u16 obj_num + u16 reserved + [s8 range, s8 angle, s8 velo, u8 id] × N
```

---

## 3. ESP32 智能手套

**目录**: `esp_gloves/`

基于 XIAO ESP32-S3 的可穿戴智能手套，集成 MPU6050 惯性传感器、压敏电阻、WS2812 灯条和振动马达。

### 硬件连接

| 外设 | GPIO |
|------|------|
| WS2812 灯条 (10 LED) | GPIO44 (D7) |
| MPU6050 (I2C) | SDA=GPIO5, SCL=GPIO6 |
| 压敏电阻 | GPIO2 (D1) |
| 振动马达 | GPIO1 (D0) |

### 三模式灯效

| 优先级 | 模式 | 触发条件 | 灯效 |
|--------|------|----------|------|
| 高 | 冲击检测 | 加速度 > 2.0g | 全红闪烁 + 马达震动 3 秒 |
| 中 | 按压模式 | 压敏电阻触发 | 黄色逐步扩展 |
| 低 | 待机 (Yaw) | 陀螺仪 Z 轴积分 | 绿色居中 → 天蓝扩展 |

### BLE 通信

- `ble_server.py`: BLE Server，五色波浪动效 + BLE Notify 发送 LED 数据
- `ble_client.py`: BLE Client 接收端

---

## 4. RK3568 智能家居中控

**目录**: `smart-home-ui/` + `touch-driver/` + `ubuntu-port/`

将移远 QSM368ZP-WF (RK3568) 开发板从 Buildroot 移植到 Ubuntu 22.04 LTS，并开发小米风格智能家居中控 UI。

### 硬件规格

- **SoC**: RK3568 四核 A55 @ 2.0GHz, Mali G52 GPU, 1 TOPS NPU
- **显示**: LVDS 800x1280 (竖屏，软件旋转为 1280x800 横屏)
- **触摸**: GT911 (I2C), 用户空间 C 轮询方案 (500Hz)
- **无线**: RTL8821CS (WiFi/BT), EC200A (LTE)

### UI 功能

- 小米风格暗色主题，圆角卡片设备控制
- 左侧边栏: 时钟/天气、房间切换、场景快捷键
- 设备卡片: 开关动画、状态显示、进度条
- 详情弹窗: 滑块调节亮度/温度/开度/音量
- 场景模式: 回家/离家/睡眠/观影一键联动
- 四个房间: 客厅、卧室、厨房、书房

### 触摸驱动方案

由于 GT911 内核驱动 IRQ 不触发 (INT 引脚极性不匹配)，采用用户空间方案:

```
gt911-fast.c (500Hz I2C 轮询) → FIFO → gt911-poll.py (uinput 注入) → pygame
```

### 编译

```bash
# 触摸驱动 (aarch64)
gcc -O2 -o gt911-fast gt911-fast.c

# 快速旋转库
gcc -O3 -shared -fPIC -o libfastrotate.so fast_rotate.c
```

### 部署

```bash
# 触摸服务
sudo cp gt911-fast /usr/local/bin/
sudo cp gt911-poll.py /usr/local/bin/
sudo cp gt911-touch.service /etc/systemd/system/
sudo systemctl enable gt911-touch

# 蓝牙服务
sudo cp rtk-bt.service /etc/systemd/system/
sudo systemctl enable rtk-bt

# UI
sudo cp smart-home-ui.py /usr/local/bin/
sudo cp libfastrotate.so /usr/lib/aarch64-linux-gnu/
```

---

## 5. 3D 打印模型

| 文件 | 位置 | 说明 |
|------|------|------|
| `ar眼镜框架.3mf` | `a7z_ar/3D_print_models/` | AR 眼镜结构框架 |
| `连接适配器kit.3mf` / `v2.3mf` | `a7z_ar/3D_print_models/` | 连接适配器套件 (含 v2 迭代) |
| `0506-bbglasses-all-asm_asm.stp` | `a7z_ar/3D_print_models/` | 眼镜完整装配体 (STEP) |
| `EDF_Rotor.stl` | `3D_print_models/` | EDF 涵道风扇转子 |
| `Wide_Chord_Fan_Blade.stl` | `3D_print_models/` | 宽弦风扇叶片 |
| `Gyroid_Laptop_Stand_Part.stl` | `3D_print_models/` | Gyroid 结构笔记本支架 |

---

## 目录结构

```
.
├── a7z_ar/_archive/AR_hud/HUD/XRHUD/                  # XR HUD Android App + ESP32 固件
│   ├── app/src/main/java/      #   Kotlin: MainActivity, HudView, BleManager, HudData
│   ├── esp32_hud_sender/       #   ESP32 MicroPython BLE 数据发送
│   └── tools/                  #   地图瓦片下载工具
├── a7z_ar/_archive/AR_hud/BSD/                        # 60GHz BSD 盲区检测
│   ├── bsd_ble.py              #   ESP32 BLE + 雷达解析
│   ├── bsd_bridge.py           #   ESP32 串口桥接
│   ├── bsd_radar.py            #   雷达 UART 驱动
│   ├── bsd_monitor.py          #   PC 图形化监控
│   └── MS60-3015S80M4-BSD/     #   雷达模组资料/工具/文档
├── a7z_ar/_archive/AR_hud/BsdApp/                     # BSD Android App (Jetpack Compose)
│   └── app/src/main/java/      #   Kotlin: RadarScreen, BleManager, RadarCanvas
├── esp_gloves/                 # ESP32 智能手套
│   ├── glove_main.py           #   三模式主程序 (冲击/按压/Yaw)
│   ├── ble_server.py           #   BLE Server + 波浪动效
│   ├── ble_client.py           #   BLE Client
│   └── mpu_led.py              #   MPU6050 + LED 驱动
├── smart-home-ui/              # 智能家居中控 UI
│   ├── smart-home-ui.py        #   主程序 (pygame + KMSDRM)
│   ├── fast_rotate.c           #   C 快速旋转库
│   └── touch-draw-*.py         #   触摸画板测试
├── touch-driver/               # GT911 触摸驱动
│   ├── gt911-fast.c            #   C 高速 I2C 轮询 (500Hz)
│   ├── gt911-poll.py           #   Python uinput 注入
│   └── gt911-touch.service     #   systemd 服务
├── ubuntu-port/                # Ubuntu 22.04 移植配置
│   └── rtk-bt.service          #   RTL8821CS 蓝牙初始化
├── a7z_ar/                     # A7Z（AR 眼镜端）项目集，见 a7z_ar/README.md
├── 3D_print_models/            # 3D 打印模型（非 AR 眼镜部分）
└── README.md
```

---

## 技术栈

- **MCU 固件**: MicroPython (ESP32-S3), C (RK3568 用户空间驱动)
- **Android**: Kotlin, Jetpack Compose, Android Camera API, BLE GATT
- **PC 上位机**: Python, tkinter, pyserial
- **嵌入式 Linux**: pygame + KMSDRM, systemd, I2C, uinput
- **通信协议**: BLE (GATT / NUS), UART (AT6010 HCI, 115200/921600)
- **传感器**: 60GHz 毫米波雷达 (MS60-3015), MPU6050, GT911 电容触摸
- **3D 建模**: SolidWorks, 3MF

---

## 许可证

本项目为学校课程/竞赛项目，仅供学习参考。
