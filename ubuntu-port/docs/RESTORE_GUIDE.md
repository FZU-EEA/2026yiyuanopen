# 烧录恢复指南

把本仓库镜像烧到一块**全新或已损坏**的 QSM368ZP-WF 板子。

---

## A. 准备

### A.1 工具

- 一台 **Windows** PC（Linux 也能用 `upgrade_tool`，见末尾 §E）
- **RKDevTool v2.92**（[原厂下载页](https://developer.quectel.com/doc/files/QSM368ZP/tool.zip)，776 MB；解压后 `RKDevTool_Release_v2.92/RKDevTool.exe`）
- USB Type-A → Micro-USB 数据线一根
- 12V/5A 直流电源

### A.2 文件

从本仓库下载（**全部下到一个目录**）：

```
images/parameter.txt
images/rk356x_spl_loader_v1.16.112.bin
images/uboot.img
images/boot.img
images/misc.img
```

从 GitHub Release **`qsm368zp-ubuntu-2026.04.10`** 下载：

```
rootfs.img.zst
SHA256SUMS
```

### A.3 校验

```bash
sha256sum -c SHA256SUMS
```

应输出全部 `OK`。任何 `FAILED` 的文件**必须**重新下载。

### A.4 解压 rootfs

```bash
zstd -d rootfs.img.zst -o rootfs.img
```

解出约 **2.8 GB**。Windows 可装 [zstd 官方 Windows 版](https://github.com/facebook/zstd/releases) 或用 7-Zip ≥ 21.07。

---

## B. 进入 LOADER 模式

1. **断电**（拔 12V）
2. 找到板子上的 **BOOT 开关 S1201**，拨到 **ON**（朝标记字面方向）
3. **Type-C OTG 口 J0302** 接 PC（不是普通 USB-A 口！）
4. **接通 12V 电源**
5. PC 设备管理器应出现 **"Rockusb Device" / "RK3568 LOADER"**

> 看不到设备？驱动没装。在 RKDevTool 目录下找 `Driver_Assistant_v5.x`，跑 `DriverInstall.exe` → "驱动安装"。

---

## C. RKDevTool 烧录

1. 打开 `RKDevTool.exe`
2. 切到 **`升级固件`** 标签（不是默认 `下载镜像`）
3. 点 **`固件`** 按钮 → 选择 **`parameter.txt`**——这一步会自动填充分区列表

   > 这里有个反直觉的点：`升级固件` 标签需要 RK 自己的 update.img，不是 parameter.txt。如果 RKDevTool 报 "无效固件"，**改用 `下载镜像` 标签**继续：

### C.1 走 `下载镜像` 标签（推荐）

> **🚨 写在前面：以下 4 个分区绝对不要勾选烧录！**
>
> | 分区 | 内容 | 一旦烧掉的后果 |
> |---|---|---|
> | **persist** | WiFi MAC、BT MAC、PSN 序列号、RF 校准 | 板子永久没 MAC，hostapd / WiFi 直接挂掉，要联系厂家要原版 `persist.img` 才能修 |
> | **nvdata1** | modem NV 数据 / 运营商 PLMN | LTE 模块功能受损 |
> | **nvdata2** | nvdata1 备份 | 同上备份失效 |
> | **backup** | 厂家 / 现场备份 | 失去回滚能力 |
>
> RKDevTool 加载 `parameter.txt` 后默认会列出全部分区——**仔细把上述 4 行的勾选取消**再点执行。新板子第一次烧最容易出事的就是这一步。

| 行号 | 是否勾选 | 地址 | 文件 |
|---|---|---|---|
| 1 | ☑ Loader     | -          | `rk356x_spl_loader_v1.16.112.bin` |
| 2 | ☑ Parameter  | 0x00000000 | `parameter.txt` |
| 3 | ☑ uboot      | 0x00004000 | `uboot.img` |
| 4 | ☑ misc       | 0x00006000 | `misc.img` |
| 5 | ☑ boot       | 0x00008000 | `boot.img` |
| 6 | ☐ recovery   | 0x00028000 | 跳过（recovery.img 未编译） |
| 7 | ☐ **persist** | 0x00048000 | **绝不勾**（保留厂家 MAC/校准） |
| 8 | ☐ **nvdata1** | 0x00058000 | **绝不勾**（保留 modem NV） |
| 9 | ☐ **nvdata2** | 0x0005a000 | **绝不勾**（保留 modem NV 备份） |
| 10 | ☐ **backup**  | 0x0005c000 | **绝不勾**（保留厂家备份） |
| 11 | ☑ rootfs     | 0x0006c000 | `rootfs.img` |
| 12 | ☐ oem        | 0x00c6c000 | 跳过 |
| 13 | ☐ userdata   | 0x00cac000 | 跳过（首次开机自动 grow） |

> 偏移就是 `parameter.txt` 里 `mtdparts=` 第二段 `@0x...`。如果 RKDevTool 列出来的分区跟这张表对不上，**先停下确认 parameter.txt 是不是本仓库的版本**，不要瞎烧。

4. 点 **`执行`**。日志窗口大致这样：

```
正在测试设备开始
测试设备成功
正在校验芯片开始...
校验芯片成功
正在准备 IDB 开始...
正在下载 IDB 开始
下载 IDB 成功
正在下载固件开始
下载 Parameter 成功
下载 uboot 成功
下载 misc  成功
下载 boot  成功
下载 rootfs 成功     ← 大文件 2.8 GB，这一步约 60–120 s
正在重启设备开始
重启设备成功
```

### C.2 收尾

5. **拔 12V** → BOOT 开关 S1201 拨回 **OFF** → 重新上电
6. 接 HDMI 显示器或调试串口（具体串口位置见下方 §B.5）→ 几秒钟看到 systemd boot
7. WiFi/以太网拿到 IP 后，`ssh root@<board-ip>`，**默认密码 `root`**（沿用板上现状，建议首次登录立刻 `passwd` 改掉）

### C.3 调试串口位置（首次烧录强烈建议接）

调试 console 走 **UART2**，引出在板载 J1201 测试点上。**具体 pin 位置（TX/RX/GND）需查原理图**：

```
SDK 包内：Linux/Document/Hardware/QSM368ZP-WF_SCH_V2.1_20230803.pdf
```

参数：**TTL 3.3V，115200 8N1**。

> 该 pin 位移远没在 README 里给完整表，必须看原理图（`Linux/Document/Hardware/QSM368ZP-WF_SCH_V2.1_20230803.pdf`）。无串口也能烧，只是黑屏时排错费劲。手头有现役板的话可以 `dmesg | grep ttyS` 看哪一路是 console。

---

## D. 首次开机自检

```bash
ssh root@<board-ip>
# 默认密码：root  （沿用板上现状；登录后请立刻 `passwd` 改掉）

# 1. 内核版本
uname -a
# Linux qsm368zp 4.19.232 ...

# 2. 触摸轮询服务
systemctl status gt911-touch.service
# Active: active (running)

# 3. WiFi 模块
lsmod | grep 8821cs
# 8821cs   2199552  0

# 4. LTE 模块（如有）
lsusb | grep Quectel
# Bus 002 Device 003: ID 2c7c:0901 Quectel Wireless ...
mmcli -L

# 5. userdata 自动扩容
df -h /userdata
# /dev/mmcblk2p11 ... 25G ...   ← 全部剩余空间

# 6. 显示子系统
dmesg | grep display-subsystem
# display-subsystem display-subsystem: bound ... (ok)
```

---

## E. Linux 烧录（可选，无 Windows 时）

用 SDK 自带的 `upgrade_tool`（在 `tool.zip/Linux_Upgrade_Tool/`）：

```bash
sudo ./upgrade_tool ld                                          # 列设备
sudo ./upgrade_tool db rk356x_spl_loader_v1.16.112.bin          # 装 loader
sudo ./upgrade_tool gpt parameter.txt                           # 写 GPT
sudo ./upgrade_tool wl 0x00004000 uboot.img                     # uboot
sudo ./upgrade_tool wl 0x00006000 misc.img                      # misc
sudo ./upgrade_tool wl 0x00008000 boot.img                      # boot
# 注意：persist (0x00048000) / nvdata1 (0x00058000) / nvdata2 (0x0005a000)
#      / backup (0x0005c000) 这 4 个分区故意不写，保留厂家原数据
sudo ./upgrade_tool wl 0x0006c000 rootfs.img                    # rootfs
sudo ./upgrade_tool rd                                          # 重启板子
```

需要板子先进 LOADER 模式（同 §B）。

---

## F. 排错速查

| 现象 | 原因 | 处置 |
|---|---|---|
| LOADER 模式接 PC 不识别 | 驱动没装 | 跑 `DriverInstall.exe` |
| `下载 rootfs 失败` | USB 线质量差 | 换数据线，或换 USB 2.0 口 |
| 烧完后黑屏 | DSI 多余 endpoint 没 disable / 用错 boot.img | 确认用的是本仓库的 `boot.img`（含 DSI1 endpoint patch，详见 KNOWN_ISSUES §2） |
| 触屏无反应 | gt911-touch 服务挂 | `systemctl status gt911-touch` 看日志 |
| **WiFi 找不到 / hostapd 起不来** | **persist 分区被勾烧擦了** | 联系厂家要原版 `persist.img` 重烧；这是不可逆的，先备份 |
| LTE 模块无 ttyUSB | 模块没插好 / 电源 LED 不亮 | 检查 D0705 电源指示 |
| LTE 能识别但运营商不通 | nvdata1/nvdata2 被勾烧擦了 | 联系厂家恢复 modem NV |

更多见 [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md)。
