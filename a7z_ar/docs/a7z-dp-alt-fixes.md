# Radxa Cubie A7Z · USB-C DP Alt(AR 眼镜)修复总档

> Allwinner A733 / sun60i-a733 · 板 `radxa@192.168.3.203` (pw radxa) · kernel `5.15.147-21-a733`
> AR 眼镜 = USB-C DP Alt 显示器(ARZOPA / RayNeo Air 1s / TCL "Smart Glasses",总线供电无电池,USB idVendor `1bbb`=TCL)。
> 本文把散落的多份修复记忆合并为一份可直接照做的 recipe。整理日期 2026-07-09。

---

## 0. 铁律(先看,违反会把板子搞死)

1. **绝不动内核**:不改/不替换/不重编 vmlinuz,不在 `/boot/` 留 `.preDPpatch` 之类备份。kernel 与 BSP 模块/DTB 紧耦合,`LOCALVERSION` 错一位就 brick(2026-05 砖过一次,UART 救了几小时)。DP/显示问题一律先查 cmdline / extlinux / TCPC / driver / 用户态 X-lightdm,**不要回去碰 vmlinuz**。真要动先问用户。
2. **绝不 unbind/rebind et7304(tcpci) TCPC**。`echo 14-004e > /sys/bus/i2c/drivers/et7304/unbind` 想做"软 soft-replug"重触发 AUX —— **会内核死锁**:执行瞬间 SSH 失联,`ping=UP 但 ssh=no`(TCPC remove 取 typec/PD 锁死锁,不自恢复)。et7304 是 USB-C 供电源 TCPC(power_role=source),风险极高。**唯一恢复=物理断电重启(用户操作)**。对无人值守/睡觉中的板子,绝不做可能 hang 内核的实验。
3. **也别 rebind edp0 / serdes / phy_switcher**:re-probe 报 `edp's combo-phy not setting`,反而把 DP 弄成 disconnected,更糟。
4. **软件手段对"AUX 超时"全部无效**(实测):xrandr off/auto、`echo off/detect > card0-DP-1/status`、lightdm 冷重启、edp0/serdes/phy_switcher unbind/rebind、typec `port0.0/active`(只读)。**别再试这些**。AUX 超时的真解见 §5。

---

## 1. 症状与两个必须分清的独立问题

- **插入(开机后再插)→ 亮一下又黑** = **mux flip-back**。被动 USB-C→DP 线只在 EnterMode 第一个 Status VDM 给 `HPD=1`,之后 Attention 不带 → driver ~3s 把 mux 切回 USB → 黑。**真凶=`sunxi_dp_sticky` kprobe 掉了**(见 §3)。
- **带眼镜冷启动 → 全黑** = **AUX 时序竞态**。dmesg 实锤 `[EDP_ERR] edp wait aux reply timeout` 刷屏 + `fail to read edp dpcd`。edp0 在 ~0.9s 就 bind 抢读 DPCD,但 typec 3.7s 才进 STATE_DP_C、combophy/SBU 才就绪 → 早读必超时 → 不训链路 → 黑。真解见 §5。

软件每层都"认"信号在出(xrandr 报 connected 1920x1080、`/sys/class/drm/card0-DP-1/status`=connected、`xset -q` Monitor On),但物理屏不亮。**诊断铁律:真插拔时 `udevadm monitor -s drm` 一片空,只有 extcon 动** → DRM 收不到 hotplug uevent(DTB 无 hotplug-gpios,`hotplug gpio for phy mux not config yet`)。

---

## 2. DTB 三处 fdtput 补丁(厂 dtb 写死,必须改)

文件:`/usr/lib/linux-image-$(uname -r)/allwinner/sun60i-a733-cubie-a7z.dtb`

1. **`vdo` 节点** = `0xffffffff`(无效)→ 改 `0x000C0C47`(pin assign C+D+E+F + SVID 0xff01)。
2. **`edp0`(5740000.edp0)的 `extcon`** 指向 `serdes` → 改指 `10.phy_switcher`(phandle `0x235`)。
3. **`xhci2` 的 `phys`** 指向错误 ComboPHY lane → 改 `0x96` + `0x1ff`。

持久化:`/etc/kernel/postinst.d/zz-fix-typec-dp-vdo` 包一层 fdtput,kernel 升级重刷 DTB 后自动再补。
补充:cmdline `video=DP-1:1920x1080@60e`(`e`=force-on,别删)。`.preDPpatch` 厂 BSP 内核里 ext4 非 built-in,`booti` 三件套 `booti $kernel $ramdisk:${filesize} $fdt` 必须凑齐。

---

## 3. `sunxi_dp_sticky` kprobe(治"亮一下又黑"的 mux flip-back)

**驱动缺陷**:`drivers/usb/typec/mux/sunxi-phy-switcher.c::sunxi_phy_mux_set()` 把 `hpd_status` 死绑 partner Status VDM 的 `DP_STATUS_HPD_STATE`。
**修法(不重内核)**:kprobe 模块预 hook `sunxi_phy_mux_set`,在 `state->mode==TYPEC_DP_STATE_C/D/E/F` 时 sticky 置 `status |= DP_STATUS_HPD_STATE`,只有 USB/SAFE 才清。

- 源码:仓库 `a7z_ar/_archive/_bsp/sunxi_dp_sticky/`(`sunxi_dp_sticky.c` + Makefile)。**注意被 `_bsp/.gitignore` 忽略、没进 git、易丢——值得单独提交保存。** 源码补丁另存 `_bsp/patches/0001-sunxi-phy-switcher-keep-DP-mode-sticky.patch`。
- 板上自带 gcc/make + `linux-headers-5.15.147-21-a733`(及 -16),`CONFIG_KPROBES=y`,符号 `sunxi_phy_mux_set` 存在。
- 编译+载入:`scp .c+Makefile` → `make` → `sudo insmod sunxi_dp_sticky.ko`。验证 dmesg:`hooked sunxi_phy_mux_set` + 插拔时 `forced DP_STATUS_HPD_STATE (count=N) mode=4`。
- **持久化**:`install -m644 sunxi_dp_sticky.ko /lib/modules/$(uname -r)/extra/` → `sudo depmod -a` → `echo sunxi_dp_sticky > /etc/modules-load.d/sunxi_dp_sticky.conf`。开机自载已验证(`lsmod | grep sticky` refcnt 出现;dmesg 开机 ~4s `hooked sunxi_phy_mux_set`)。
- 结果:插入场景解决(亮且保持)。

---

## 4. 热插拔 / 冷启动 relight(extcon → systemd-run → xrandr)

DRM 收不到 hotplug uevent,所以**监 extcon**(`10.phy_switcher` 的 `STATE=DP=1` 在物理插入必发),用 udev → **systemd-run**(必须,udev 直接 RUN 会被裁断跑不完)跑 xrandr off/auto cycle。

hook 脚本 `/usr/local/bin/dp-hotplug.sh`(干净单段):
```bash
#!/bin/bash
exec >> /tmp/dp-hotplug.log 2>&1
echo "$(date) event"; sleep 1
[ "$(cat /sys/class/drm/card0-DP-1/status 2>/dev/null)" = connected ] || exit 0
export DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0
xrandr --output DP-1 --off; sleep 2; xrandr --output DP-1 --auto
xset dpms force on
echo "  cycled"
```
udev 规则 `/etc/udev/rules.d/95-dp-hotplug.rules`(注意 systemd-run + 只 DP=1,避免 bounce 重复):
```
SUBSYSTEM=="extcon", ENV{NAME}=="10.phy_switcher", ENV{STATE}=="DP=1", RUN+="/bin/systemd-run --no-block --unit=dp-hotplug /usr/local/bin/dp-hotplug.sh"
```
`sudo udevadm control --reload-rules`。

**冷启动兜底**:`ar-hud.service.d/relight.conf` 加
`ExecStartPost=-/usr/bin/systemd-run --no-block --unit=dp-relight /usr/local/bin/dp-hotplug.sh`
(X 就绪后自动 relight;dp-hotplug.log 出 `cycled`、dpms Off→On)。

三件套分工:**插拔靠 udev · 冷启动靠 ExecStartPost · mux 不回切靠 kprobe**。全持久化。

---

## 5. AUX 超时(硬骨头)——重启即清零(2026-07-08 实证)

现象:软件侧一切正确(kprobe 已载、udev/relight 都跑了、mux 在 STATE_DP_C、et7304 CC1 Rd),但 dmesg 仍 `edp wait aux reply timeout` / `trilinear_aux_read AUX_TIMEOUT` / `fail to read edp dpcd` → 屏黑。物理拔插 + udev cycle **也救不回**(AUX 是硬件握手,software modeset 清不掉)。

**真解 = 整机重启(眼镜插着),不是 lightdm 重启也不是拔插。**(重启≠lightdm 冷重启:reboot 会 power-cycle DP 控制器/phy。)
- 2026-07-08 实证:板已开机 3 天 8 小时、AUX 刷屏;`sudo reboot` 后干净冷启动 → **dmesg 零 AUX 错误**,只有 `sunxi_dp_sticky: hooked sunxi_phy_mux_set`(4.16s)→ 切到骑行模式起 ar-hud → ExecStartPost relight `cycled` → 面板点亮。**"冷启动干净时 AUX timeout=0"** 成立。
- 之前误判为"AUX DPCD 硬骨头永不可解",实为:早期看到的 AUX 刷屏多半是 unbind/rebind 实验污染的瞬态;把 recipe(kprobe+udev systemd-run+ExecStartPost)配齐后,干净冷启动 AUX=0。
- 剩余潜在硬案(仍标注,少见):若配齐 recipe 冷启动后仍 AUX 超时,才是 DTB 缺 AUX 上下拉 pin 的时序竞态(`get aux_p/aux_n pull external up/down pin ... failed`)——只走**重启即生效、不 hang** 的安全路(DTB fdtput 补 aux pull pin),绝不用运行时 rebind/unbind。

**恢复顺序(DP 掉了照做):**
1. 诊断:`xrandr`(DP-1 connected?)、extcon(`10.phy_switcher` DP=1?)、`dmesg | grep -iE 'edp|aux|dpcd'`。
2. 软件恢复:`dp-hotplug.sh`(或拔插触发 udev)。亮了就完事。
3. 仍 AUX 超时/黑:`sudo reboot`(眼镜插着)→ 起 ar-hud(切骑行 / `systemctl start ar-hud`)让 ExecStartPost relight 跑 → 点亮。

---

## 6. ar-hud 部署模式(重要,别改错)

用 Slint **winit/X11 backend** 跑在 lightdm 之上,**不要**用 linuxkms-noseat 直接抓 DRM master。原因:linuxkms 模式 Slint modeset 一次就锁住,热插拔后 panel 永不 re-wake(ARZOPA / 眼镜都不亮,验证过)。换 X+winit 后两者正常,且 udev/xrandr relight 直接生效。
`/etc/systemd/system/ar-hud.service`:`After=lightdm.service Requires=lightdm.service`,`Environment=DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 SLINT_BACKEND=winit`。

---

## 7. 杂项无害告警(不要被吓到)

- `usb usb2-port1: Cannot enable. Maybe the USB cable is bad?` — A7Z USB2 phy 偶发,跟 DP 无关。
- `hid-generic 0003:1BBB:AF50.xxxx: device has no listeners, quitting` — 眼镜 HID 控制口没 userspace 监听,kernel 释放;不影响显示。
- `get aux_p/aux_n pull external up/down pin for phy mux failed, may be useless!` — DTB 没配 AUX 上下拉 pin,字面意思。
- `hotplug gpio for phy mux not config yet` — DRM 收不到 hotplug 的根因,已用 extcon udev 绕过。

---

## 8. A7Z bring-up 杂记(容易踩的坑)

- BOOT0 默认 `bootdelay=0`,U-Boot autoboot 立刻触发,无 `=>` 拦截窗口。进 U-Boot shell 唯一路径:等 extlinux pxe 菜单 `Enter choice:`,按 **Ctrl-C** 中止 → fallback 失败回 `=>`。
- USB-serial 转接被板子 USB 供电,每次断电 COM 口消失,脚本要容忍 `SerialException` 重开。
- HDMI 经 USB-C DP Alt 出,无独立 HDMI 口。cmdline `console=tty1` 在 `console=ttyAS0` 后 → `/dev/console` 指 tty1 而非 UART,rescue/single shell 输出会丢到 DP 屏;手动 `booti` 时 bootargs 去掉 `console=tty1`。
- 跨会话改内核锁 `LOCALVERSION`(见铁律 §0.1),错一字 → `/lib/modules/$(uname -r)/` 对不上 → AIC8800 WiFi 载不了 → SSH 没 → 砖。

---

### 来源记忆(本档合并自)
`cubie-a7z-dp-alt` · `a7z-dp-hotplug-recovery` · `a7z-dp-sticky-kprobe-rebuild` · `a7z-no-kernel-swap` · `a7z-no-et7304-unbind` + 2026-07-08 会话"重启清 AUX"实证。
