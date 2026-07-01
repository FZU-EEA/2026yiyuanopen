# 2026 移远科技 · 智能骑行头盔 + AR 眼镜融合系统 — 技术报告

> 一套以 **Radxa Cubie A7Z 为核心、BLE + WiFi 双通信平面** 的边缘 AI 骑行安全系统：光波导 AR HUD 抬头显示、FCM360W 双手手套手势协同、RK3588 全向激光雷达威胁环、RK3568 智能家居中控、EC800M 4G 蜂窝语音助手「小远」，设备间以 BLE/WiFi 互联，并按近场外设自动在**骑行**与**居家**两种模式间仲裁切换，端侧算力配合自建云服务（`114.66.31.212`）完成语音、雷达、遥测的端云闭环。

本目录是提交评审用的整套技术报告。**主报告见 [`00-总报告.md`](00-总报告.md)**，它内嵌全部 13 张架构/数据流图并交叉链接到 19 个子系统详章。

---

## 目录 (TOC)

### 主报告

| 文件 | 内容 |
|---|---|
| [`00-总报告.md`](00-总报告.md) | **技术总报告**：作品简介 · 系统总架构 · 硬件 BOM · 网络与协议 · 子系统概览 · 端到端数据流 · 运行时与部署 · 关键技术攻坚 · 项目演进 · 附录速查 |
| [`README.md`](README.md) | 本索引：一句话简介 + 目录 + 阅读顺序建议 |

### 子系统详章 (`sections/`)

| # | 详章 | 平台 | 一句话 |
|---|---|---|---|
| 10 | [骑行 HUD (ar-hud-slint · A7Z)](sections/10-ar-hud-slint.md) | A7Z | Rust+Slint 软光栅 1920×1080 V2 战术 HUD 终端 |
| 11 | [居家模式 UI (smart_home_slint_a7z · A7Z)](sections/11-smart-home-a7z.md) | A7Z | Flutter 全量移植的 Rust+Slint 全屋家居中控 UI |
| 12 | [BLE 中枢 (ar-ble-hub · A7Z 唯一 central)](sections/12-ar-ble-hub.md) | A7Z | 独占 hci0 的裸 L2CAP ATT 三路汇聚 + 手势注入 uinput |
| 13 | [模式仲裁 (ar-mode-switcher)](sections/13-ar-mode-switcher.md) | A7Z | 短窗 BLE 扫描判近场外设，骑行↔居家二选一拉起 |
| 14 | [设备网络与协议规范 (ar-network-spec)](sections/14-network-spec.md) | 全系统 | WiFi + BLE 四平面协议权威规范集 |
| 15 | [RK3588 全向雷达生产端 (VLP-16→RKNN→BLE)](sections/15-rk3588-radar.md) | RK3588 | 激光雷达点云跑 RKNN PointPillars 归约威胁行做 BLE 外设 |
| 16 | [手套校准工具 (glove_calib)](sections/16-glove-calib.md) | A7Z | 引导式采集三姿势写 calib.json 供 ar-ble-hub 热加载 |
| 17 | [A7Z bring-up / DP Alt / DTB / 部署工具箱](sections/17-a7z-bringup.md) | 开发主机 | fdtput 三处 DTB 补丁修 USB-C DP Alt + 救砖/部署闭环 |
| 18 | [OPTIC Android 配套 App](sections/18-android-app.md) | Android 15 | Kotlin/Compose 一体三角色：BLE 配网/遥控 + MQTT 家居 |
| 19 | [设计规范交付包 (骑行 V2 + 居家 OPTIC)](sections/19-design-specs.md) | 设计 | AR HUD V2 + 居家 OPTIC 严格约束 + superpowers 落地稿 |
| 20 | [FCM360W 智能手套固件 (QuecPython + C)](sections/20-gloves-fw.md) | FCM360W | 逐指判定下沉 C 固件，40B 二进制帧 BLE notify |
| 21 | [EC800M 4G 语音助手 (设备端+服务端)](sections/21-ec800m-voice.md) | EC800M+云 | OVKWS 本机唤醒 → WSS opus 流式 → 自建 xiaozhi 服务端 |
| 22 | [EC800M 定位 (基站/OpenCelliD/高德IP)](sections/22-ec800m-positioning.md) | EC800M+云 | 无 GNSS 靠基站 + OpenCelliD/高德 IP 出城市级坐标 |
| 23 | [EC800M 唤醒/VAD 调音台 + 外部 LLM API](sections/23-ec800m-kws-vad.md) | 云 | 8003 平面 VAD/KWS 在线调音台 + HMAC 鉴权外部 API |
| 24 | [头盔主机 (STM32 F413ZH + EC200U 4G)](sections/24-helmet-host.md) | F413 | 传感采集 → 1Hz CSV 4G 上云 + BLE 200helmet 遥测 |
| 25 | [RK3568 智能家居中控 · 当前](sections/25-smart-home-gateway.md) | RK3568 | 前后端分离：FastAPI 唯一真源 + Slint UI + AR 投影接口 |
| 26 | [RK3568 legacy UI + GT911 触摸 + Ubuntu 移植](sections/26-rk3568-legacy.md) | RK3568 | Buildroot→Ubuntu 移植 + GT911 用户空间触摸绕法（已弃 Flutter） |
| 27 | [归档: XRHUD Android + BSD 60GHz 雷达 + pygame/Chromium HUD](sections/27-archive.md) | 归档 | AR HUD 需求在四栈上的四次迭代归档 |
| 28 | [3D 打印结构件 / 机械件 + Death Stranding 台灯](sections/28-hardware-3d.md) | 硬件/固件 | AR 眼镜机械件 STEP/3MF + XIAO ESP32-C6 氛围台灯 |

### 架构与数据流图 (`diagrams/`)

| 图 | 用途 |
|---|---|
| [系统总架构图](diagrams/system-architecture.md) | A7Z 为核心的双通信平面顶层架构 |
| [BLE 设备网络拓扑](diagrams/ble-network-topology.md) | A7Z 唯一 central 的三路链路 + membership beacon |
| [骑行模式端到端数据流](diagrams/riding-dataflow.md) | 头盔/雷达/手套三链汇入 AR HUD |
| [RK3588 全向雷达处理管线](diagrams/radar-pipeline.md) | VLP-16 → 解码 → 体素化 → RKNN → 跟踪 → BLE |
| [EC800M 4G 语音助手管线](diagrams/voice-pipeline.md) | 唤醒 → WSS opus → ASR/LLM/TTS 时序 |
| [手套手势识别与控制管线](diagrams/glove-gesture-pipeline.md) | 手套采集判定 → 解算 → uinput → UI |
| [模式仲裁状态机 (骑行↔居家)](diagrams/mode-switch-fsm.md) | Scanning/Bike/Home 迟滞状态机 |
| [A7Z systemd 服务拓扑与启动依赖](diagrams/a7z-services.md) | hci0 与 X11 两处独占资源的服务编排 |
| [硬件分层 / BOM 总览](diagrams/hardware-bom.md) | 六层平台硬件与板间数据流 |
| [部署与网络地址拓扑](diagrams/deployment-topology.md) | LAN/公网/蜂窝三域地址与推送脚本 |
| [智能家居网关数据流](diagrams/smart-home-dataflow.md) | StateStore 唯一真源多端一致控制 |
| [头盔主机传感与上云管线](diagrams/helmet-host-pipeline.md) | I2C/ADC/GNSS 采集 → 4G 上云 + 灯效 |
| [项目演进里程碑时间线](diagrams/evolution-timeline.md) | 七阶段技术演进 |

---

## 阅读顺序建议

**评审 / 首次通读（自顶向下）**

1. 先读本 `README.md` 建立全局索引。
2. 精读 [`00-总报告.md`](00-总报告.md) —— 它是自包含的：从「作品简介」到「系统总架构」「硬件 BOM」「网络与协议」，再到「子系统概览总表」「端到端六图数据流」「运行时与部署」「关键技术攻坚」「项目演进」，最后「附录速查表」。**只读总报告即可掌握整个系统。**
3. 对任何感兴趣的子系统，从总报告「五、子系统概览」表格里的链接跳到对应 `sections/*.md` 详章深入。

**按角色 / 关注点（专题切入）**

- **看整体架构与数据流**：[系统总架构图](diagrams/system-architecture.md) → [BLE 拓扑](diagrams/ble-network-topology.md) → [骑行数据流](diagrams/riding-dataflow.md)。
- **AR 显示 / HUD**：`sections/10`（骑行 HUD）→ `sections/17`（DP Alt 点亮/救砖）→ `sections/19`（设计规范）。
- **BLE 与手势协同**：`sections/12`（BLE 中枢）→ `sections/20`（手套固件）→ `sections/16`（校准）→ `sections/13`（模式仲裁）。
- **雷达感知**：[雷达管线图](diagrams/radar-pipeline.md) → `sections/15`（RK3588 生产端）。
- **智能家居**：`sections/25`（当前网关）→ `sections/11`（A7Z 居家 UI）→ `sections/18`（Android App）→ `sections/26`（legacy 移植基座）。
- **4G 语音助手**：`sections/21`（主链路）→ `sections/23`（唤醒/VAD 调音台）→ `sections/22`（定位）。
- **头盔硬件与上云**：`sections/24`（头盔主机）→ [头盔上云管线](diagrams/helmet-host-pipeline.md) → `sections/28`（结构件）。
- **想快速定位地址/端口/UUID**：直接跳 [`00-总报告.md` 第十节「附录」](00-总报告.md#十附录) 的速查表。

**演进脉络（想了解「为什么长成这样」）**

先看 [项目演进里程碑时间线](diagrams/evolution-timeline.md) 与 `sections/27`（归档四次迭代），再回看当前实现，能理解从 Android/pygame 原型 → A7Z Slint 重构 → 裸 L2CAP 统一蓝牙栈的取舍。
