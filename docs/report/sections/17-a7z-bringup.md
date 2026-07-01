# A7Z bring-up / DP Alt / DTB / 部署工具箱 (AR_linux_a7z)

## 1. 概述

`AR_linux_a7z` 是骑行头盔 AR 平面（Cubie A7Z / Allwinner A733 主控板）的**板级 bring-up 与运维工具箱**。它本身不是运行在板上的业务程序，而是一整套跑在开发主机（Windows PowerShell + Python/paramiko）上、通过 **SSH / SFTP / 串口** 远程对 A7Z 板进行「上电—修复—部署—验证—抓图」闭环的脚本集合。它在整个融合系统里承担的角色是：

- **平台点亮（bring-up）**：让 A7Z 板从裸机跑起来，重点解决 **USB-C DP Alt Mode（外接 AR 眼镜/显示器）不亮** 这一核心硬件问题——通过在设备树（DTB）里打三处补丁修好 TypeC 显示通路。
- **恢复兜底（recovery）**：DP 补丁把内核搞挂时，通过 UART 串口进 U-Boot 手动引导 `.preDPpatch` 备份内核，把板子救回来。
- **构建环境搭建**：在板上装 Rust + Slint 工具链（`ar-hud-slint` / `smart-home-slint` 的原生构建依赖），并解决国内网络下 apt / cargo 的证书与镜像问题。
- **部署与验证**：把交叉编译好的 `ar-hud`、`smart-home`、`ar-ble-hub` 等二进制 SFTP 推到板上，重启 systemd 服务，`scrot` 截屏拉回本地做视觉验证；以及只读的性能/温度/GPU 探针。

所属平面：**AR 眼镜/HUD 平面的承载板（A7Z）**，是 `ar-hud-slint`、`smart-home-slint`、`ar-ble-hub`（手套/头盔 BLE 融合）等上层应用的运行宿主。上游数据源来自网关板（`qsm368zp` 192.168.3.200）与 3588 雷达；本目录只负责把这块 A7Z 板「点亮并喂饱」。

> 说明：目录内的 `install.ps1`（ClawGod Claude Code 补丁器）与 `tools/jdk21/`、`planetiler.jar`、`fujian-latest.osm.pbf` 等属于**离题夹带**（Claude Code 安装器 / 地图瓦片构建的第三方大文件），与 A7Z bring-up 无关，本章不展开。

## 2. 硬件与平台

从板上 `boot.log` / `boot.filtered.txt`（真实启动日志）与各脚本硬编码值可证实：

| 项目 | 值 / 说明 |
|---|---|
| 板卡 | Cubie A7Z（Radxa 系，DTB 名 `sun60i-a733-cubie-a7z`） |
| SoC | Allwinner **A733**，机器型号 `sun60iw2` |
| CPU | 8 核 big.LITTLE：CPU0–5 MIDR `0x412fd050`（Cortex-A55 小核）+ CPU6–7 MIDR `0x414fd0b1`（大核，A76 系）；GICv3 中断控制器 |
| 内存 | 8 GB（`Memory: 8100340K/8388608K available`），`coherent_pool=2M`，`cma-reserved 16384K` |
| GPU | Imagination IMG BXM（用户态 EGL/GBM/GLES 位于 `/usr/local/lib/libEGL.so.1 / libgbm.so.1 / libGLESv2.so.2`）；显示走 KMSDRM / linuxkms |
| 内核 | `5.15.147-16-a733`（aarch64，`aarch64-linux-gnu-gcc 10.2.1`，`#16 SMP PREEMPT Fri Mar 20 2026`） |
| 存储 | UFS（U-Boot 里叫 `sunxi_flash_ufs`），rootfs 在分区 `0:3`，`root=UUID=45eb64a9-07f4-4917-9fa7-d2dab57df70f` |
| 网络 MAC | `mac_addr=08:51:49:dc:08:7e`，`mac1_addr=08:51:49:dc:08:7f` |
| 板 IP / 账号 | **192.168.3.203**，`radxa` / `radxa`（无密码 sudo 走 `echo radxa \| sudo -S`） |
| 网关板 | `qsm368zp` **192.168.3.200**，`root` / `root`，后端 API 端口 **8765** |
| 串口控制台 | **COM29** @ **115200 8N1**（DTR/RTS 拉低防复位）；内核侧 `console=ttyAS0,115200n8`，`earlyprintk=sunxi-uart,0x2500000` |

### DP Alt / TypeC 相关关键节点（DTB 路径与地址）

| 器件 / 节点 | 地址 / phandle |
|---|---|
| TypeC PD 控制器 ET7304 | I²C 总线 `twi@7084000`，从地址 `0x4e`（内核里 `et7304 14-004e`） |
| Combo PHY / SerDes | `serdes@6c00000`（`sunxi-cadence-combophy`，Sub System v2.0.0） |
| PHY 切换器 | `phy_switcher@10`，phandle **0x235** |
| eDP 控制器 | `edp0@5720000`（`5740000.edp0`，绑 `5731000.tcon4`） |
| xHCI2 控制器 | `xhci2-controller@6a00000` |
| combo0-utmi PHY | phandle **0x96** |
| combo1-usb-phy | phandle **0x1ff** |
| DP Alt VDO（altmode@0） | `.../et7304@4e/connector/altmodes/altmode@0` 的 `vdo` = **789575（0x0c0c47）** |

## 3. 软件架构与关键模块

工具箱按功能分为几组，全部以 **paramiko SSH/SFTP** 或 **pyserial** 为传输层。

### 3.1 DTB / DP Alt 补丁（bring-up 核心）

- **`patch_dtb_bugs23.py`**：一次性把 Bug2（edp0 extcon）+ Bug3（xhci2 SS PHY）打进板上 DTB，同时写入 dpkg 内核 postinst 钩子 `/etc/kernel/postinst.d/zz-fix-typec-dp-vdo`（含 Bug1 VDO），然后 `systemd-run --on-active=2 systemctl reboot` 重启并在 4 分钟内重连采集诊断（`dmesg | grep switcher/mux/EDP/phy`、`extcon3/state`、`card0-DP-1/status`、EDID 字节数、`edp/attr/hotplug`）。补丁用 `fdtput`/`fdtget` 原地改二进制 DTB。
- **`tmp_dtb_diag.py`**：把板上 DTB 反编译成 DTS（`dtc -I dtb -O dts`），用 Python 括号配平提取 `edp0@5720000` / `phy_switcher@10` / `serdes@6c00000` / `xhci2-controller@6a00000` / `aliases` 节点，并 `fdtget` 查 VDO，用于确认 phandle 是否漂移。
- **`tools/check_dp.py`**：只读快查——`card0-DP-1/status`、extcon0/1 state、`dmesg | grep phy_switcher/et7304`、DP udev 规则、`dp-hotplug.sh`、`xrandr --query`。

### 3.2 UART / U-Boot 恢复（recovery 兜底）

- **`tools/uboot_recover.py`**：**一键救砖**。开 COM29（板供电给串口 dongle，故会掉线—重连循环），在 extlinux `Enter choice:` 发 Ctrl-C 打断 PXE 菜单进 U-Boot，检测到 `\n=> ` 提示后依次 `ext4load` 备份内核 `.preDPpatch` + DTB + initrd 到内存，`setenv bootargs`（含完整 root UUID / console / mac），最后 `booti` 引导。
- **`tools/uart_intercept.py`**：进 U-Boot 后先探环境（`version` / `printenv bootargs` / `ext4ls /boot/`），为手动引导规划。
- **`tools/uart_probe.py` / `uart_cmd.py` / `uart_send.py` / `uart_poke.py`**：底层串口原语（打开 COMx、拉低 DTR/RTS、发 CR、定时读，`latin-1` 打印）。
- **`tools/decode_log.py`**：把 PowerShell 重定向出来的 UTF-16LE 混编日志转 UTF-8，过滤 `hdmi detect` 噪声。

### 3.3 构建环境搭建（Rust / Slint）

- **`setup_rust_slint.py`**：SSH 装 rustup（stable/minimal）+ apt 构建依赖（`build-essential pkg-config cmake libfontconfig1-dev libfreetype6-dev libxkbcommon-dev libinput-dev libudev-dev libgbm-dev libdrm-dev libwayland-dev` 等），校验 IMG EGL/GBM/GLES，用一个最小 `warm` 包（Slint 1.8，features `backend-linuxkms-noseat,backend-winit,renderer-femtovg`）跑 `cargo fetch` 预热，14 分钟硬超时。
- **`fix_ssl_apt.py`**：修 `libarchive13` 404（`--fix-missing`）与 cargo `error:0A000126 unexpected EOF` SSL（更新 `ca-certificates`、设 `SSL_CERT_FILE`、切 sparse 协议）。
- **`fix2_libarchive_cargo_mirror.py`**：`libarchive13` 从 bullseye main 装（安全源 404），并写 `~/.cargo/config.toml` 换 **rsproxy.cn** sparse 镜像（失败回退清华 tuna），`[net] retry=5`、`[http] check-revoke=false`。

### 3.4 部署 / 验证 / 探针

- **`deploy_and_check.py`**：等板上 `pip pygame-ce` 编完 → 验 `SDL_VIDEODRIVER=kmsdrm` → SFTP 推 `theme.py/hud_view.py/main.py` → `py_compile` → 重启 `ar-hud.service`；KMSDRM 不可用则退回 `smart-home.service`。
- **`tools/deploy_arhud.py` / `restart_arhud.py`**：推 `ar-hud`（`aarch64-unknown-linux-gnu/release`）二进制、重启、`scrot` 截屏拉回本地做 UI 迭代验证。
- **`tools/hud_remote.py` / `gw_remote.py`**：A7Z（203）/ 网关（200）的通用 `exec/sudo/put/get/shot` paramiko CLI 封装；`shot` 用 `scrot`→`maim`→`xwd|convert` 三级回退截屏。
- **`tools/probe_link.py`**：只读体检两块板（进程、监听端口、systemd、`ar-hud` 二进制时间戳、BLE 适配器、网关 8765 可达性）。
- **`tools/a7z_perf_probe.py`**：只读性能画像（活跃 unit、SoC/cpuinfo、governor、DRM/GPU、EGL renderer、loadavg、`thermal_zone*/temp`、每进程 CPU%/RSS、真实 `SLINT_BACKEND`），`--fps` 做可逆的 `SLINT_DEBUG_PERFORMANCE` drop-in 抓帧后自动还原。
- **`tools/_recover.py`** / **`_spike_run.py`** 等下划线前缀：一次性排障脚本（bike 全黑恢复 home 模式；头盔+手套双裸-L2CAP 并发 streaming spike，头盔 `F7:AD:3C:B5:1A:D5`）。
- 配置件：`tools/override.conf`（ar-hud systemd drop-in，锁 `SLINT_SCALE_FACTOR=1.0` 等，`ExecStart=/usr/local/bin/ar-hud --demo` + `ExecStartPost=ar-hud-fullscreen`）、`tools/ar-hud-fullscreen`（`wmctrl` 等窗口出现后置全屏置顶）。

## 4. 关键文件清单

| 路径 | 作用 |
|---|---|
| `patch_dtb_bugs23.py` | 打 Bug2/Bug3 DTB 补丁 + 装 postinst 钩子 + 重启采诊断 |
| `tmp_dtb_diag.py` | DTB→DTS 反编译，提取 DP/PHY/xhci 节点确认 phandle |
| `tools/check_dp.py` | DP-1 状态 / extcon / dmesg / xrandr 只读快查 |
| `tools/uboot_recover.py` | 串口进 U-Boot 手动引导 `.preDPpatch` 备份内核救砖 |
| `tools/uart_intercept.py` | Ctrl-C 打断 extlinux 菜单进 U-Boot 并探环境 |
| `tools/uart_probe.py` / `uart_cmd.py` / `uart_send.py` / `uart_poke.py` | 串口底层原语（DTR/RTS 拉低防复位） |
| `tools/decode_log.py` | UTF-16LE PowerShell 日志转 UTF-8 |
| `setup_rust_slint.py` | 板上装 Rust + Slint 构建依赖 + cargo fetch 预热 |
| `fix_ssl_apt.py` | 修 apt libarchive13 404 + cargo SSL EOF |
| `fix2_libarchive_cargo_mirror.py` | libarchive13 走 bullseye + 换 rsproxy.cn cargo 镜像 |
| `deploy_and_check.py` | 验 KMSDRM + 部署 ar-hud（py 版）+ 服务回退 |
| `tools/deploy_arhud.py` / `restart_arhud.py` | 推 ar-hud 二进制、重启、截屏 |
| `tools/hud_remote.py` / `gw_remote.py` | 203/200 板通用 SSH/SFTP/截屏 CLI |
| `tools/probe_link.py` | 两块板只读体检 + 8765 链路可达性 |
| `tools/a7z_perf_probe.py` | 只读性能/温度/GPU 探针 + 可逆 FPS 抓取 |
| `tools/override.conf` / `tools/ar-hud-fullscreen` | ar-hud systemd drop-in + 全屏置顶脚本 |
| `tools/boot.log` / `boot.filtered.txt` | 真实启动日志（硬件/DP 诊断证据源） |

## 5. 协议与数据格式

### 5.1 三处 DTB 补丁（字段级）

postinst 钩子 `zz-fix-typec-dp-vdo` 用 `fdtput` 幂等改三处：

```
Bug1 (VDO):   /soc@3000000/twi@7084000/et7304@4e/connector/altmodes/altmode@0 : vdo = 789575 (0x0c0c47)
Bug2 (extcon):/soc@3000000/edp0@5720000                                       : extcon = <0x235>  (phy_switcher@10)
Bug3 (phys):  /soc@3000000/xhci2-controller@6a00000                           : phys = <0x96 0x1ff> (combo0-utmi + combo1-usb-phy)
```

> 钩子内注明：phandle `0x235` / `0x1ff` 为硬编码，DT 大版本升级后可能漂移，需 `dtc -I dtb -O dts $DTB | grep -B2 'phandle'` 复核。DTB 路径 `/usr/lib/linux-image-<VER>/allwinner/sun60i-a733-cubie-a7z.dtb`。

### 5.2 U-Boot 手动引导命令序列（`uboot_recover.py`）

```
ext4load sunxi_flash_ufs 0:3 0x40080000 /boot/vmlinuz-5.15.147-16-a733.preDPpatch
ext4load sunxi_flash_ufs 0:3 0x4FA00000 /usr/lib/linux-image-5.15.147-16-a733/allwinner/sun60i-a733-cubie-a7z.dtb
ext4load sunxi_flash_ufs 0:3 0x4FF00000 /boot/initrd.img-5.15.147-16-a733
setenv bootargs root=UUID=45eb64a9-07f4-4917-9fa7-d2dab57df70f console=ttyAS0,115200n8 earlyprintk=sunxi-uart,0x2500000 rootwait clk_ignore_unused mac_addr=08:51:49:dc:08:7e mac1_addr=08:51:49:dc:08:7f loglevel=7 rw earlycon consoleblank=0 coherent_pool=2M irqchip.gicv3_pseudo_nmi=0 ... kasan=off
booti 0x40080000 0x4FF00000:${filesize} 0x4FA00000
```

内存布局：内核 `0x40080000`，DTB `0x4FA00000`，initrd `0x4FF00000`。

### 5.3 cargo 镜像配置（`~/.cargo/config.toml`）

```toml
[source.crates-io]
replace-with = "rsproxy-sparse"
[source.rsproxy-sparse]
registry = "sparse+https://rsproxy.cn/index/"
[net]
retry = 5
git-fetch-with-cli = false
[http]
check-revoke = false
```

### 5.4 串口参数

`COM29 @ 115200 8N1`，打开后 `s.dtr=False; s.rts=False`（拉低，避免板复位）；扫串口菜单靠字符串 `"Enter choice"` 判定，进 shell 靠 `"\n=> "` / `"sunxi#"` / `"a7z#"`。

## 6. 数据流与工作流程

典型「点亮一块新 A7Z 板并让 AR 眼镜亮」的顺序：

```mermaid
flowchart TD
  A["新板上电 / 串口 COM29"] --> B["setup_rust_slint.py 装 Rust+Slint"]
  B --> C["fix_ssl_apt / fix2 修 apt+cargo 镜像"]
  C --> D["交叉编译 ar-hud (aarch64)"]
  D --> E["deploy_arhud.py SFTP 推二进制 + 重启服务"]
  E --> F["patch_dtb_bugs23.py 打 3 处 DTB 补丁 + postinst 钩子"]
  F --> G["systemd-run 延时重启"]
  G --> H{"DP Alt 点亮?"}
  H -->|"是"| I["check_dp.py 验 DP-1 connected + EDID"]
  H -->|"否/内核挂"| J["uboot_recover.py 串口引导 .preDPpatch 救砖"]
  J --> F
  I --> K["a7z_perf_probe.py 只读性能/温度画像"]
  E --> L["hud_remote.py shot 截屏拉回本地视觉验证"]
```

DP 补丁的验证链：`patch_dtb_bugs23.py` 重启后逐项确认 `edp0 extcon=0x235`、`xhci2 phys='96 1ff'`、`altmode@0 vdo=789575`，并读 `card0-DP-1/status` 与 EDID 字节数判断眼镜是否真被枚举。

## 7. 关键技术与攻坚

- **问题：USB-C DP Alt Mode（外接 AR 眼镜/显示器）不亮。**
  - 根因（三处 DTB 缺陷）：
    1. **Bug1 VDO 错**：`altmode@0` 的 `vdo` 未声明正确的 DP 能力位，PD 协商不进 DP 模式（目标 `0x0c0c47`）。
    2. **Bug2 edp0 缺 extcon**：`edp0@5720000` 没把 extcon 指向 `phy_switcher@10`（0x235），DP 插拔事件到不了 eDP 控制器。启动日志印证 `[drm] edp's combo-phy not setting, maybe not used!`。
    3. **Bug3 xhci2 SS PHY 缺失**：`xhci2-controller` 的 `phys` 未含 `combo1-usb-phy`（0x1ff），SuperSpeed/DP 复用的 PHY 没挂上。
  - 解决：`fdtput` 原地改这三处，并落成 dpkg **postinst 钩子** `zz-fix-typec-dp-vdo`，每次内核升级自动幂等重打（钩子里对每处先 `fdtget` 比对当前值再改），避免升级把补丁冲掉。

- **问题：补丁把内核引导挂了，SSH/显示全没。**
  - 根因：DP 补丁改动 PHY/USB 拓扑后新内核起不来。
  - 解决：保留 `.preDPpatch` 备份内核；`uboot_recover.py` 用串口在 extlinux 菜单发 Ctrl-C 进 U-Boot，手动 `ext4load` + `booti` 引导备份内核救回，再重打补丁。串口 dongle 由板供电，掉电即断，脚本用**开-读-异常重连**循环容忍反复断线。

- **问题：hotplug 引脚缺失，DP 热插拔「useless」。**
  - 证据：`get hotplug pin for phy mux failed, hotplug may be useless!`；`et7304 ... CC1: 0 - Open, CC2: 0 - Open`；`et7304 ... fail to register tcpci port, -517`（`-517=EPROBE_DEFER`，延迟探测后 `et7304_probe successful`）。这解释了为何需要外置 `dp-hotplug.sh` + udev 规则辅助热插拔（`check_dp.py` 会去查）。

- **问题：国内网络下板上装工具链失败。**
  - 根因：`libarchive13` 从 debian-security 拉 404 导致 cmake 半装；`index.crates.io` TLS `error:0A000126 unexpected EOF`。
  - 解决：`libarchive13` 改从 bullseye main 装 + `dpkg --configure cmake` 补齐；cargo 换 **rsproxy.cn** sparse 镜像 + `check-revoke=false` + `retry=5`，回退清华 tuna。

- **问题：ar-hud 显示缩放错乱 / 不全屏。**
  - 解决：`override.conf` drop-in 硬锁 `SLINT_SCALE_FACTOR=1.0` 等一系列缩放变量，`ExecStartPost` 跑 `ar-hud-fullscreen` 用 `wmctrl` 等窗口出现后 `add,fullscreen`+`add,above`。

- **问题：pygame 版 ar-hud 需确认能走直渲。**
  - 解决：`deploy_and_check.py` 先 `SDL_VIDEODRIVER=kmsdrm` 探测 KMSDRM 是否可用，可用才重启 ar-hud，否则回退 smart-home。

## 8. 部署 / 运行 / 状态

- **执行位置**：全部脚本在**开发主机**（Windows）运行，通过 SSH/SFTP/串口远程操作板子；不在板上常驻。
- **目标板**：A7Z `192.168.3.203`（radxa/radxa），网关 `192.168.3.200`（root/root，API `:8765`），串口 `COM29@115200`。
- **板上产物**：`/usr/local/bin/ar-hud`（systemd `ar-hud.service`，drop-in `override.conf`），`smart-home.service`、`ar-glove.service`、`ar-ble-hub`；DTB 补丁钩子 `/etc/kernel/postinst.d/zz-fix-typec-dp-vdo`；备份内核 `/boot/vmlinuz-5.15.147-16-a733.preDPpatch`。
- **状态（据脚本与日志）**：三处 DTB 补丁 + postinst 钩子已成型并有重启后 `extcon=0x235 / phys='96 1ff' / vdo=789575` 的 live 校验；U-Boot 串口救砖流程可用；Rust/Slint 工具链与 cargo 镜像修复完成；ar-hud/smart-home 部署-截屏迭代闭环成熟（`screenshots/` 下大量分阶段截图为证）。冷启动 DP hotplug 引脚缺失仍需外置 `dp-hotplug.sh` 辅助（与项目记忆中「冷启动 AUX 超时、开机后拔插一次」一致）。
- **安全红线（与记忆一致）**：严禁 unbind/rebind et7304 TCPC（会内核死锁），DP 修复只走「改 DTB + 重启即生效」的安全路径；不重建/替换 A7Z 内核，只重刷。
