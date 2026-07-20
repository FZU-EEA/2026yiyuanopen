# A7Z USB-C DP-Alt (AR 眼镜) 全链路诊断 — 问题→证据→方案总表

> 板 `radxa@192.168.3.203`, Allwinner A733 (sun60i-a733), kernel 5.15.147-21-a733。
> 眼镜 = TCL "SmartGlasses" USB-C DP-Alt 显示器(DPCD rev 1.2, MAX_LINK_RATE=0x06=1.62G RBR only, 4 lane, 无 SSC)。
> 整理于本会话穷尽调查(多轮 ultracode workflow + 板上安全实验)。**只读/安全 sysfs + xrandr + 服务,未动内核/DTB 文件、未 unbind et7304。**

## 结论先行
源端(A7Z 这侧)在运行时软件层面**已被证实完全正确**:DP 链路能稳定锁定 **1.62G × 4 lane**(DPCD `0x202/0x203=0x77` = 4 lane 全 CR+EQ+SYMBOL_LOCKED, `0x204=0x01` interlane align),MSA 正确(RGB 1080p60),DE 实时扫真实 fb,X 路由健康。**但面板(据用户肉眼)仍黑**,连控制器 colorbar / 纯绿 fb 都没确认亮。故障已收敛到**链路锁定之后的最后一层**,最可能是"驱动 auto-neg 回退 + 色彩 MISC 不一致"或 sink 侧,均属**运行时软件够不着、需固件/驱动**的范围。

## 问题 → 证据 → 方案(编号)
1. **链路速率不匹配 [已修·运行时]** — 眼镜上限 1.62G(DPCD 0x001=0x06),旧 recipe 强推 2.7G → 主 lane 永不 symbol-lock → AUX 通但黑。**方案:`src_max_rate_debug=162` 速率盖帽**(auto 协商随即在 1.62G 锁 `0x77`),或 forced `lane_cfg_debug "4 162"+lane_debug_en=1`。两法都锁。已固化进 `dp1-force-on.service` + `dp-hotplug.sh`(备份 .bak-2p7g)。
2. **bpp=0 空视频流 [已修·运行时]** — forced 路径遗留 color depth/bpp=0。**方案:`lane_fmt_debug "0 8"`** → bpp24 RGB8。
3. **`lane_cfg_debug`/`lane_debug_en` 重断言是 NO-OP [关键认知]** — `lane_debug_en_store` 结尾 `/* FIXME:TODO: need to trigger atomic_disable and enable */`,只改软件结构、不碰硬件;debug lane 参数**仅在真实 atomic modeset(xrandr --off/--auto)时生效**。真正钉住 1.62G 的是 `src_max_rate_debug` 速率盖帽,不是那套"modeset 后重写"的仪式(那是安慰剂)。
4. **auto-neg AUX 读超时 [真·regression·需固件]** — 驱动训练路径读 sink cap/EDID-over-AUX 超时(dmesg `fail to read edp dpcd from extcon sink` / `edp wait aux reply timeout`),不盖速率就默认退回 2.7G(黑)。注意:**debug 路径的 `dpcd`/`ADJUST_REQUEST` 读是通的**(读到 12 06 c4、0x206 变化),所以 AUX 本身没坏,是驱动那条训练路径的读时机/写法有 bug。**运行时缓解=速率盖帽;根治=驱动补丁(固件)。**
5. **信号裕量/摆幅 [已表征·非黑因]** — 眼镜 ADJUST_REQUEST 一路请求到 swing3(0x33);A733 PHY 稳定上限 = swing2/pre≤1,swing3 或 pre≥2 直接断链(`0x00`)。**但默认摆幅下链路锁得很稳(`0x77`,请求降到 0x55)**——我一度用 swing2/pre 覆盖反而把它逼 marginal,清回默认即恢复。故裕量够、非黑因。
6. **combophy0 "USB3 Configuration mismatch" [红鲱鱼]** — cadence-combophy 在 mux teardown 瞬态打印;稳态 combo-phy 完全在 DP 4-lane `STATE_DP_C`,USB3 未争用。**非黑因。**(源:`bsp/drivers/phy/sunxi-cadence-combophy.c:2536 combo0_usb_param_config`。)
7. **DTB 三处补丁 [正确·勿动]** — 只读 fdtget:vdo=789575、edp0 extcon=0x235、xhci2 phys=`96 1ff`,全对。**DTB 不是问题,勿改。**
8. **DE 扫描 [健康]** — `/sys/kernel/debug/dri/0/state`:DP-1→DE-0 CRTC active，plane fb=XR24 1920x1080 真 buffer，vsync 实时递增。
9. **X 路由 [健康]** — DP-1 是唯一/主输出、覆盖整屏于 0+0，HDMI-1 disconnected 未抢主，无黑扩展区。
10. **时序 vs EDID [一致]** — CEA VIC16 1080p60(2200x1125, 148.5MHz），与 EDID 首选一致。
11. **色彩空间不一致 [疑点·非运行时可改]** — DRM plane 标 `BT.601 YCbCr limited`，而 fb 是 RGB(XR24)、DP-TX MSA 是 `RGB_8BIT`。若 DE 输出 YCbCr 而 MISC0 标 RGB(或反之),sink 可能黑/花。DP-1 **无 Broadcast RGB/Colorspace 的 xrandr 属性**、plane 色彩属性归 X 的 DRM master——运行时改不了,需驱动/X 配置(固件)。**当前最强的"锁定却黑"软件级嫌疑。**
12. **DP-TX 主视频流使能 [无法证实]** — `TR_VIDEO_STREAM_ENABLE`(0x05720800)被 `STRICT_DEVMEM` 挡(/dev/mem 对驱动 iomem 清零);但 `source_info` 有完整 MSA(Mvid=30037→148.5MHz、TU64、vsym44、RGB_8BIT)⇒ **强推测视频在发**。

## 还剩的两道"点亮"闸门
- **A. 你看一眼(2 秒)** — 板子当前:auto 协商 1.62G×4 锁定 + **整屏纯绿 fb** + ar-hud 已停(无 app 遮挡)。**绿=管线全通(之前黑是 app 画黑内容)、基本收尾;黑=像素确实没到面板 → 走 B。**
- **B. 固件根治**(见 `a7z-dp-alt-fixes.md` + `_fw/`)— 修驱动 auto-neg AUX 超时(第4条)+ 色彩 MISC(第11条)。源码/工具链/补丁已备(`radxa-pkg/linux-a733@5.15.147-21`,克隆在 `C:/2026soc/_fw/`),**卡在 PC 无 WSL2/Docker 编译环境 + 刷写有 brick 风险需确认**。BT(AIC8800)已 UP RUNNING、无需修。

## 为什么手机/Win 随便亮、A7Z 难
手机/PC 的 DP-Alt 栈成熟:**自动协商到眼镜的 1.62G + 完整链路训练 + 正确色彩 MISC + 视频使能**,一步到位。A7Z 的 A733 BSP 那条 auto-neg 训练路径有 AUX 读超时 bug(第4条)→ 退回错误 2.7G;绕过用 forced/盖帽虽能锁链路,但可能漏掉正常路径里的视频使能/色彩配置(第11、12条)。这是**驱动成熟度**问题,根治在固件。
