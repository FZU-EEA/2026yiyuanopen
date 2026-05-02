# 已知问题与决策记录

本镜像不是"原厂 BSP 完美运行 Ubuntu"——以下问题踩过坑、有规避方案、不是 stopper。新板烧好后也会遇到同样情况，提前知会。

---

## 1. GT911 触摸：内核 IRQ 不触发，依赖用户空间轮询

**症状**：内核 `goodix-ts` 驱动 probe 成功，`/dev/input/event*` 创建成功，但触屏无任何事件输出。

**根因**：
- TP_INT 信号极性与板子原理图标注不一致；
- 原厂 Buildroot 也存在同样问题，他们用了类似的用户态轮询方案；
- 我们换 IRQ trigger flag、改 GPIO 上拉、调整 DTS interrupt-parent，全部无效。

**规避**：
- 使用 `gt911-fast`（src-pkg 内 C 源码）：500 Hz 直接 I²C 轮询触摸控制器，再通过 `uinput` 注入到 `/dev/input/event*`；
- 坐标变换：**swap X/Y + mirror X**（GT911 横屏输出 → 竖屏显示）；
- systemd 单元：`gt911-touch.service`（rootfs 内已就绪，`enabled`）。

**性能影响**：500 Hz 轮询 ≈ 单核占用 < 2%，可接受。如要省电，把轮询频率改到 200 Hz。

**何时可以"修复"到内核级**：拿到 RK3568 的 GPIO 中断硬件手册 + 完整原理图核查，并自己改一版 DTS。目前 ROI 不够。

---

## 2. DSI1 多余 endpoint 让 display-subsystem 无法 bind

**症状**：原版 DTS 同时声明 DSI0 + DSI1 两路 MIPI DSI，启动时 `display-subsystem` bind 失败：

```
[    2.345678] display-subsystem display-subsystem: failed to bind
[    2.345789] dwhdmi-rockchip ff560000.hdmi: parent host bus failed
```

**根因**：本板实际显示走 LVDS（1280×800）；DSI1 controller 自身要保留 `okay` 给 LVDS bridge 用，但原版 DTS 在 `dsi1/ports/port@0` 里挂了若干指向"虚构面板"的 `endpoint@N`，新版内核的 component framework 严格要求所有 endpoint 都能完成 bind，于是 display-subsystem 整个 bind 失败。

**修复**（实际打进当前 `boot.img` 的 patch，可用 `fdtdump` 验证 — DSI1 controller `status = "okay"`，多出来的 endpoint 是 `disabled`）：

```dts
/* SDK 内：kernel/arch/arm64/boot/dts/rockchip/rk3568-qtl-evb-wf.dtsi */
&dsi1 {
    /* controller 本身保持 okay，LVDS bridge 仍然用 */
    status = "okay";

    ports {
        port@0 {
            /* 把指向虚构 panel 的多余 endpoint 关掉，保留实际接 LVDS 的那条 */
            endpoint@0 { status = "disabled"; };
            /* endpoint@1 / endpoint@2 视实际硬件保留 */
        };
    };
};

/* 同时关掉这两个外设：板子没接 */
&audiopwmout_diff { status = "disabled"; };
&edp_panel        { status = "disabled"; };
```

> ⚠️ **不要把 `&dsi1` 整个 controller 设为 disabled** —— 看似简单，但会让 LVDS panel 也丢掉时钟/复位，黑屏更严重。当前 `boot.img` 里 DSI1 controller 是 `okay`。

如要重建，见 [`BUILD_FROM_SDK.md`](BUILD_FROM_SDK.md) 第 3 步。

---

## 3. persist 分区只读挂载

**为什么**：persist 存了 WiFi MAC、BT MAC、PSN（产品序列号）、RF 校准数据。**写入会引起下一次 WiFi 关联失败或 BT pairing key mismatch**。

**做法**：`/etc/fstab` 中：

```
LABEL=persist  /persist  vfat  ro,noatime,nofail  0 0
```

如果业务需要写入 persist（极少见），改 `rw` 后**务必先备份原始 persist.img**。

---

## 4. recovery 分区未烧录

不影响正常使用。后果：

- 长按 PWRKEY+按键不能进 recovery 模式（板子上其实也没有这个组合键）；
- 无法走 OTA 升级路径（OTA 用的是 recovery 分区跑 `update_engine`）。

如果要支持 OTA：
1. 用 SDK 的 `makerecovery` 编出 `recovery.img`；
2. 烧到 recovery 分区；
3. 系统侧装 `recovery-tools`（移远 SDK 自带）。

---

## 5. RTL8821CS WiFi 模块需要 `cfg80211` 在前

**症状**：`8821cs.ko` insert 失败 `Unknown symbol`。

**修复**：`/etc/modules-load.d/wifi.conf`

```
cfg80211
8821cs
```

启动顺序受 udev 影响，如果 8821cs 比 cfg80211 先加载会丢符号。systemd-modules-load.service 会按文件顺序加载。

WiFi 驱动模块独立分发的 `8821cs.ko` 也放在 `images/`，是 **rootfs 内已有的同一份的副本**，仅供你单独替换/调试时使用。

---

## 6. EC200U / EC200A LTE 模块（Mini-PCIe）

板子的 Mini-PCIe 口（J0701）走的是 **USB 2.0** 信号，不是 PCIe。EC200U/EC200A 模块通过这个口枚举为 `/dev/ttyUSB0..3`：

| 端口 | 默认用途 |
|---|---|
| ttyUSB0 | DM/调试 |
| ttyUSB1 | GPS NMEA |
| ttyUSB2 | AT 命令（115200 8N1） |
| ttyUSB3 | PPP/RNDIS 数据 |

ModemManager 已装并 enable，可直接走 NetworkManager 配 `gsm` 连接。

如果模块不上电：检查 J0701 旁边的 D0705（电源）和 D0706（网络）指示灯。

---

## 7. RGA 硬件加速器版本不匹配（如跑视频转码）

**与 ubuntu 移植无直接关系**，但部署 smart_home_slint / 视频应用时会撞：

- librga 1.10.4 vs kernel RGA driver 版本字段为空；
- 表现：`scale_rkrga` filter 报 `invalid fence_fd: -1`；
- 规避：ffmpeg pipeline 用软件 `scale=W:H` 接 hw frame，硬件解码（h264_rkmpp）保留即可，性能仍然好（CPU 从 123% 降到 20.6%）。

---

## 8. BBR 不可用

板子内核 4.19 BSP 没编 `tcp_bbr.ko`，`sysctl net.ipv4.tcp_congestion_control=bbr` 会报 module not found。

如果要改善对外（VPS 等）下载速度，**在 VPS 端开 BBR** 即可，板子端用默认 cubic 不影响接收。

---

## 决策日志

| 日期 | 决策 | 替代方案 | 选择原因 |
|---|---|---|---|
| 2026-04-09 | 跳过完整 buildroot 编译，只编译 uboot+kernel | 全量编译 SDK | 全编要 4 h，移远组件二进制即可复用 |
| 2026-04-09 | DSI1 在 DTS 中 `status=disabled` | 删除整个 dsi1 节点 | overlay 改动最小，便于回滚 |
| 2026-04-09 | GT911 用 user-space 500 Hz 轮询 | 继续 debug 内核 IRQ | 已耗时一天无果，业务先跑起来 |
| 2026-04-10 | persist 只读挂载 | 重写校准代码 | 风险/收益不成比例 |
| 2026-04-10 | recovery 分区不烧 | 编 recovery.img | 当前无 OTA 需求 |
