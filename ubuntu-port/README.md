# QSM368ZP-WF Ubuntu 22.04 移植

把移远 **QSM368ZP-WF（RK3568）** 全功能 ARM 平台从原厂 Buildroot 切换为 **Ubuntu 22.04 (jammy)**。本仓库存放完整刷机镜像、辅助补丁、构建/恢复脚本和故障笔记，**目标是让任意一块同型号空板按指引一次性烧好**。

> 移植完成日期：**2026-04-10**
> 测试板号：QSM368ZP-WF v2.1（120×100×22.25 mm，12V/5A）
> 内核：Linux 4.19.232（厂商 BSP）
> 根文件系统：Ubuntu 22.04.4 LTS arm64

---

## 0. 我只想刷机（懒人路线）

新板，Windows 一台，Type-C 数据线一根：

1. 下载本仓库的 [`images/`](images/) 全部小文件 + Release `qsm368zp-ubuntu-2026.04.10` 里的 `rootfs.img.zst`
2. `zstd -d rootfs.img.zst -o rootfs.img` 解压（解出 2.8 GB）
3. 装 **RKDevTool v2.92**（原厂工具包）
4. 板子 **BOOT 开关 S1201 拨 ON** → Type-C OTG (J0302) 接电脑 → 上电进 LOADER 模式
5. RKDevTool → `下载镜像` 标签 → 加载 `parameter.txt` → **按 [`docs/RESTORE_GUIDE.md`](docs/RESTORE_GUIDE.md) §C.1 的勾选表逐项核对** → 执行
6. 完成后 BOOT 拨回 OFF，重启即进 Ubuntu。默认账号 **`root`**，密码 **`root`**（首次登录立刻 `passwd` 改掉）

> ⚠️ **必读警告 — 烧录时下面 4 个分区绝对不要勾选**：
>
> - **persist** — WiFi MAC、BT MAC、PSN、RF 校准；擦了 WiFi 直接挂掉，要联系厂家要原版 persist.img 才能修
> - **nvdata1 / nvdata2** — modem NV 数据，擦了 LTE 受损
> - **backup** — 厂家备份分区
>
> RKDevTool 默认会全部勾上，**必须手动取消这 4 行的勾**。

详细步骤、勾选表、调试串口位置见 **[`docs/RESTORE_GUIDE.md`](docs/RESTORE_GUIDE.md)**。

---

## 1. 仓库布局

```
ubuntu-port/                 ← 子目录在 stongry/2026yiyuan 仓库内
├── README.md                 ← 当前文件（总入口）
├── images/                   ← 可直接烧录的小文件（≤30 MB）
│   ├── parameter.txt         ← RKDevTool 分区表（PARTITION_LAYOUT 解读）
│   ├── rk356x_spl_loader_v1.16.112.bin   ← MaskROM 引导
│   ├── uboot.img             ← U-Boot
│   ├── boot.img              ← Kernel + DTB + initramfs（含定制 DTS）
│   ├── misc.img              ← misc 分区
│   └── 8821cs.ko             ← Realtek WiFi 驱动模块（rootfs 内已包含，此处保留备用）
├── packages/                 ← 集成阶段拉的辅助补丁（可重建 rootfs 用）
│   ├── bt-pkg.tar.gz
│   ├── fix-pkg.tar.gz
│   ├── fix-pkg2.tar.gz
│   ├── hostap-pkg.tar.gz
│   └── src-pkg.tar.gz        ← 自定义工具源码（gt911-fast 等）
├── scripts/                  ← 在编译服务器上跑的一键脚本
│   ├── setup-ubuntu.sh
│   ├── build-uboot-kernel.sh
│   ├── pack-rootfs.sh
│   ├── install-quectel-components.sh
│   └── build-quectel-apps.sh
└── docs/
    ├── RESTORE_GUIDE.md      ← 烧录步骤详解
    ├── PARTITION_LAYOUT.md   ← parameter.txt 字段逐行解读
    ├── KNOWN_ISSUES.md       ← GT911 IRQ、DSI1、persist 等坑
    └── BUILD_FROM_SDK.md     ← 从原厂 SDK 重建到本仓库的完整流程
```

> `rootfs.img`（2.80 GB）超过 GitHub 单文件 100 MB 普通限制，放在
> [Release `qsm368zp-ubuntu-2026.04.10`](../../releases) 中，zstd 压缩后约 1.0–1.4 GB 单文件。

---

## 2. 关键决策（为什么不直接用原厂 Buildroot）

| 项 | 原厂 Buildroot | 本移植 Ubuntu |
|----|---------------|--------------|
| rootfs | 自构建，apt 不可用 | jammy `apt install` 全部生态 |
| Python | 仅 cross 出来的版本 | 系统 `python3.10` + `pip` |
| GPU | Mali G52 用户态需要手装 | rootfs 已含 Mali userspace |
| 触摸 | GT911 内核驱动 IRQ 不上报 | 用户空间 500 Hz 轮询 + uinput（**已知问题 1**） |
| 显示 | DSI1 多余 endpoint 让 display-subsystem bind 失败 | DTS overlay 关掉虚构 endpoint（**已知问题 2**） |

完整决策表见 [`docs/KNOWN_ISSUES.md`](docs/KNOWN_ISSUES.md)。

---

## 3. 硬件摘要

- **SoC**：Rockchip RK3568，4×Cortex-A55 @ 2.0 GHz
- **GPU**：Mali G52
- **NPU**：1 TOPS（RKNN）
- **存储**：32 GB eMMC + 2 GB LPDDR4X
- **无线**：WiFi 5 (RTL8821CS) + BT 4.2
- **显示**：HDMI 2.0 / LVDS 1280×800 / MIPI DSI 1920×1080
- **网络**：千兆以太网 (YT8531C PHY)
- **扩展**：Mini-PCIe (USB2，可插 EC200U/EC200A LTE) + (U)SIM
- **摄像头**：2× MIPI CSI

完整型号资料见上游仓库 <https://github.com/quectel-smart/QSM368ZP-WF>。

---

## 4. 校验

**Release `qsm368zp-ubuntu-2026.04.10`** 的 `SHA256SUMS`：

```
a58feb6f8fa6b66585efe52a465c6087dd3e12c5705721f6f732f741422e4493  boot.img
353a0f38d54b4d9a56e3d27e1cb84b72a1ce29d9ff0699ed67e9e0d62463ca45  misc.img
f38b351970aae5b793c9680850803a889da9c5e4d664d7a578b1b5081cd7761f  rootfs.img
f45be8fdb50129cb124a248cad2cd2f709d46de3ec43b9f0cb533bed9db0f9ca  uboot.img
d94f24b0efa3f6d35c1e3c5399c6b013780a158a53c37d8f68c7ef796d0b7fbc  rk356x_spl_loader_v1.16.112.bin
cb323078f4b07f30631e7adc1841c1577423c5d30b107afce4ac40c601a019f5  parameter.txt
58824c6b73b55127cf11d1f9bc27d710640746c3f9d15e6a9346eaf4eb5258bc  8821cs.ko
```

`rootfs.img.zst` 的 sha256 在 release 页面单独标注（每次重压都会变化）。

---

## 5. 许可

- 本仓库的脚本、文档、DTS patch、自定义工具源码：**MIT**
- `rootfs.img` 内含的 Ubuntu 软件包：原 GPL/MIT/Apache 等许可，详见 `/usr/share/doc/*/copyright`
- 厂商 BSP（uboot/kernel）：随移远授权，二次分发请遵循 SDK 协议
- 闭源固件（WiFi/BT/Mali userspace）：原厂分发协议
