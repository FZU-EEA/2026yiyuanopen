# a7z_ar — Radxa Cubie A7Z（AR 眼镜端）项目集

A7Z 板（192.168.3.203, radxa/radxa, Ubuntu 22.04 Jammy）上的 AR HMD 全部相关工程：
板侧运行的服务、协议规范、设计交付包、部署工具，以及已淘汰方案的归档。

网关侧（QSM368ZP, 192.168.3.200）的工程**不在**本目录：
`smart-home-backend/`、`smart-home-slint/`、`touch-driver/`、`ubuntu-port/` 仍在仓库根目录。

> AR 手套固件 `esp_gloves/`（FCM360W/QuecPython，实现 `ar-network-spec/21`、`22` 协议）放在**仓库根目录**，
> 不在本目录下（与其它 ESP32 固件子系统并列）。

## 运行时架构

```
ar-mode-switcher.service        BLE 扫描仲裁（200helmet vs qsm368_home）
   ├── ar-hud.service           骑行 HUD          ← ar-hud-slint/
   └── smart-home.service       智能家居 UI       ← smart_home_slint_a7z/
ar-ble-hub                      v2 方案：唯一 BLE central（hci0 总线主）
```

## 目录说明

| 目录 | 用途 | 状态 |
|------|------|------|
| `ar-mode-switcher/` | Rust daemon：BLE 扫描仲裁，按在场外设启动 ar-hud.service 或 smart-home.service；支持 `AR_FORCE_MODE=helmet\|home` 钉死模式 | 在用 |
| `ar-hud-slint/` | 骑行 HUD（Rust + Slint，X11/winit）：BLE 接头盔数据、mbtiles 矢量地图、雷达车道告警、Phase 9 网关联动 | 在用 |
| `smart_home_slint_a7z/` | A7Z 端智能家居 UI（Rust + Slint，X11/winit），连 qsm368zp 网关 FastAPI(:8765) | 在用 |
| `ar-ble-hub/` | A7Z 唯一 BLE central（v2 连接方案）：独占 hci0，扇出 helmet/gloves 数据 | 在用 |
| `ar-network-spec/` | A7Z AR 设备网络规范全集：BLE 连接方案、头盔/手套协议、WiFi 网关 API | 在用（规范源） |
| `AR riding design/` | 骑行 HUD V2 设计规范（Spec/Behavior/Components/Design Tokens），ar-hud-slint 的实现依据 | 在用（设计源） |
| `AR in home design/` | OPTIC Home OS AR 眼镜端 UI 设计交付包（设计系统 + 参考屏） | 在用（设计源） |
| `optic-android-app/` | OPTIC Android 配套 App：BLE 配网器 / HUD 遥控 / 智能家居控制（独立 git 仓库） | 在用 |
| `AR_linux_a7z/` | A7Z 部署与调试工具集：push/pull/deploy 脚本、mbtiles 生产线、压测/热测、U-Boot 恢复 | 在用（工具箱） |
| `docs/` | A7Z 集成文档：A7Z↔网关动态设备协议（Phase 10）、UI 重设计方案 ×2、2026-05-31 集成 changelog | 在用（文档） |
| `3D_print_models/` | AR 眼镜机械件：眼镜框架 3mf、连接适配器 kit (v1/v2)、整机装配体 STEP | 在用（硬件） |
| `_archive/` | 暂时不用的归档，见下 | 归档 |

## _archive/ — 暂时不用

| 目录 | 是什么 | 为何归档 |
|------|--------|----------|
| `AR_hud/` | Android 时代全家桶：XRHUD App + ESP32 发送端（HUD/）、BSD 60GHz 雷达固件与上位机（BSD/）、雷达 Android App（BsdApp/） | XRHUD 已被 A7Z 方案取代；BSD 雷达资料保留备查（头盔雷达扩展即源于此，见 ar-network-spec/20 §2.2.4） |
| `AR_hud_linux/` | Python/pygame 版 HUD（Android XRHUD 的 Linux 移植） | 已被 ar-hud-slint（Rust/Slint）整体取代 |
| `AR_hud_slint/` | 早期 Slint HUD，linuxkms 直渲染方案 | 已被 ar-hud-slint（X11/winit 方案）取代；linuxkms 与 lightdm 抢 DRM master（见 a7z-dp-hotplug-recovery） |
| `optic-home-hud/` | Chromium kiosk 床头主控面板（HTML） | 家居模式已改用 smart_home_slint_a7z 原生实现 |
| `_bsp/` | Radxa 上游 BSP 源码镜像（allwinner-bsp/device/kernel，约 754MB，只读参考） | 仅 DTB/内核补丁时查阅；勿提交其内容到项目仓库 |

## 常用入口

```powershell
# 同步源码到板子（Windows 主机侧）
& "D:/anaconda3/python.exe" E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_mode_switcher.py
& "D:/anaconda3/python.exe" E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_ar_slint.py
& "D:/anaconda3/python.exe" E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_smart_home_a7z.py
```

板上日志：`/var/log/ar-mode-switcher.log`、`/var/log/ar-hud.log`、`/var/log/smart_home.log`。
