# 设计规范交付包 (骑行 V2 + 居家 OPTIC + superpowers 设计稿)

> 子系统 ID：`design-specs`
> 仓库根：`E:/2026socgit`
> 覆盖目录：`a7z_ar/AR riding design`、`a7z_ar/AR in home design`、`docs/superpowers`

---

## 1. 概述

本子系统是整个「2026 移远科技·智能骑行头盔 + AR 眼镜 + 手套 + 智能家居 + 4G 语音」融合系统的**设计交付平面（design plane）**，不产出运行时二进制，而是给下游 AI agent / UI 工程师 / 固件工程师**直接消费的规范源与参考实现**。它由三块彼此独立又相互引用的资产组成：

1. **AR 骑行 HUD V2 设计包**（`a7z_ar/AR riding design/spec`）——面向 AR 眼镜（1920×1080、45° FOV、90 Hz）的骑行抬头显示：顶部状态条、速度/心率、朝上地图、转向提示、后向威胁环/车道条、威胁横幅。核心目标是**后方车辆威胁检测**的安全优先呈现。这是 `ar-hud-slint`（骑行模式 UI）与 `ar-network-spec/40 雷达威胁帧` 的上游规范。
2. **居家 OPTIC AR HUD 严格约束规范 + 参考实现**（`a7z_ar/AR in home design`）——面向「嵌入式系统设计赛 OPTIC Home OS」AR 眼镜端 UI 的强制设计约束（MUST/MUST NOT/NEVER/ALWAYS）、CSS 令牌、14 个标准组件类、强制 scale-to-fit 脚本、5 个已通过 P0 自检的参考 HTML 屏。这是 `smart_home_slint_a7z`（家庭模式全息环 UI）的视觉/几何法律。
3. **superpowers 设计稿 + 实施计划**（`docs/superpowers`）——把上述两个设计包落地到 Radxa Cubie A7Z 实机的**逐任务 TDD 计划书**与**根因级设计稿**：高 G 刹车红灯、A7Z 家庭全息环 UI、手套桥（glove→uinput / glove→解算）、骑行黑屏统一 hci0、环离线未保存状态行。

三者在系统中的位置：**设计平面（本子系统）→ 落地 Rust/Slint 代码（`smart_home_slint_a7z`、`ar-hud-slint`、`ar-ble-hub`）→ 网关/雷达/手套硬件平面**。骑行包统一 accent 为战术绿 `#7BFF59`；居家包统一 accent 为青蓝 `#7be3ff`；两者共享「AR 透视式黑底、发光而非阴影、45° FOV 收窄安全区」的底层物理约束。

---

## 2. 硬件与平台

### 2.1 AR 眼镜显示目标（两包共同）

| 参数 | 骑行 V2 值 | 居家 OPTIC 值 |
|---|---|---|
| 分辨率 | 1920 × 1080 | 1920 × 1080（单眼固定画布） |
| FOV | 45° 对角 | 45° 对角（实际约 38°H × 22°V） |
| 刷新率 | 90 Hz 最低 | 60 Hz（A7Z 光波导单眼） |
| 亮度 | 0–3000 nits (HDR) | — |
| 显示原理 | AR 透视，背景永不opaque | 透视式，黑像素 = 不发光 = 真实世界透过 |
| 像素角度 | — | ≈ 0.024°/px（< 20px 字外周不可读） |
| 输入 | — | 注视(gaze) + 捏合(pinch) + 语音；NO 鼠标/触摸 |
| 帧预算 | < 11 ms (90 Hz) | 静止 0 重绘（PowerVR pvrsrvkm 专有驱动，X11/winit + femtovg） |

### 2.2 落地板卡与外设

| 硬件 | 型号 / 规格 | 出处 |
|---|---|---|
| AR HMD | **Radxa Cubie A7Z**（AR HMD，光波导单眼 1920×1080 @ 60Hz） | home-radial-design |
| GPU 驱动 | PowerVR **pvrsrvkm** 专有驱动（非 Mesa），X11/winit + femtovg | home-radial-design §2 |
| 骑行头盔 MCU | **NUCLEO-F413ZH**（定制 MicroPython），集成 UniKnect Gen1-PRO | brake-light-design |
| 4G 模组 | 移远 **EC200U**（UniKnect Gen1-PRO 头盔通信） | brake-light-design |
| 加速度计 | **LIS2DH12**，I2C(1) @ **0x19**，静止合力 ≈ 9.81 m/s² | brake-light-design §2 |
| WS2812 灯条 | 单条，接 **G8（PG8）**，18 颗，全红 255 ≈ 360 mA | brake-light §8 |
| 头灯 | G7（GPIO 开关） | brake-light-design §2 |
| BLE 手套 | **FCM360W**（C 固件 `glove_fw_c`，BLE GATT server，flex + IMU） | glove-ring-control |
| 头盔 BLE | ESP32（name=**200helmet** / XR_HUD_ESP32，BD 地址 `F7:AD:3C:B5:1A:D5`，LE Random） | bike-hci0-unify §8 |
| AR 眼镜 BLE 电台 | **AIC8800**，单 LE-initiator 槽 | bike-hci0-unify §2 |
| 网关 | qsm368zp（QSM368zp / 192.168.3.200:8765，FastAPI） | home-radial-design |

### 2.3 骑行头盔关键引脚

| 引脚 | 用途 | 备注 |
|---|---|---|
| I2C(1) @ 0x19 | LIS2DH12 加速度计 | F413 本地总线，与 EC200U AT 通路无关，可快速轮询 |
| G8 (PG8) | WS2812 灯条 | 平时转向灯（琥珀色 `LEFT`，`BRIGHTNESS=48`），刹车时纯红 255 覆盖 |
| G7 | 头灯 | GPIO 开关 |
| BLE 0xFFE2 | 灯控命令 | 收 `210,head,left,right,211` |

---

## 3. 软件架构与关键模块

### 3.1 骑行 V2 设计包（React 组件规范）

规范以 `../ar-hud-compact-bars-v2.jsx` 的 React 组件为实现目标，逐组件规定 props / 尺寸 / 状态 / 动画：

| 组件 | 职责 | 关键逻辑 |
|---|---|---|
| `TopStripV2` | 顶部统一状态条 | 3 状态药丸 + 电池 5 格 + 时间 + 骑行时长 + 朝向徽章；heading 5 Hz 更新，cardinal 2 Hz；传感器离线降到 30% 不透明度 |
| `SpeedHRCompact` | 速度 + 心率药丸 | HR 区从 BPM 算：Z2(<125)/Z3(125–145)/Z4(146–165)/Z5(>165)；BPM>170 切 danger 红 |
| `HeadingUpMap` | 朝上导航地图 | 骑手箭头固定底部指上，整幅地图 SVG group 按 `rotate(-heading)`；北针反转 `+heading`；街道标签反转保持可读 |
| `TurnCueV2` | 下一机动提示卡 | 箭头 ±90° 旋转；`dist<30` 卡片 350 ms 脉冲；机动完成 350 ms ease-in-out 滑到下一段 |
| `OmniThreatRingV2` | 全向威胁环（取代车道条） | 12 扇区（30°/段，可调 8–16），heading-relative，0°=正前顺时针；颜色=距离（同阈值）；每扇区取最近回波 |
| `RearLaneBarsV2` | 后向 3 车道条（保留为回退） | 填充宽度 `(1−dist/180)` clamp[0.08,1.0]；`closing>25` 提亮；空车道 3.5 s 扫描证明传感器在线 |
| `ThreatBannerV2` | 全宽临界威胁横幅 | 临界时替换 SpeedHRCompact；`blink 0.7s`；「HOLD LINE」保持不变（不建议变道）；威胁清除自动消失 |
| `HUDFrameL` | 1920×1080 视口容器 | 生产透明，设计画布用路面占位；径向渐晕模拟投影仪边缘光衰 |

### 3.2 居家 OPTIC 设计系统（可复用资产）

| 文件 | 职责 | 关键逻辑 |
|---|---|---|
| `AR-HOME-DESIGN-CONSTRAINTS.md` | 主规范（657 行，17 章 + 3 附录） | 所有 MUST/MUST NOT/NEVER/ALWAYS，最高权威 |
| `design-system/tokens.css` | CSS 变量令牌 + 基础重置 | 颜色/字体/几何常量；强制内联不许 @import |
| `design-system/components.css` | 14 个标准组件类（411 行） | `.card/.pill/.chip/.btn/.meter/.eyebrow/.screen-h1` 等，含角标 `::before/::after` |
| `design-system/scale-to-fit.js` | 强制 1920×1080 适配脚本 | 一字不改内联；`min(vw/1920, vh/1080)` 缩放 + 居中 |
| `design-system/geometry-spec.md` | 坐标/间距/重叠检测速查 | 三段式网格 + grid 列模板 + 重叠检测伪码 |
| `design-system/screen-template.html` | 新屏起点模板 | 令牌 + 安全区 + fit() 全部内联 |
| `reference-screens/*.html` | 5 屏已验证参考实现（P0 全过） | launcher/hud-main/scene-control/device-detail/energy-security |

### 3.3 A7Z 家庭全息环落地模块（Rust + Slint）

落地代码 `a7z_ar/smart_home_slint_a7z/`，superpowers 计划分里程碑构建：

| 模块 | 职责 |
|---|---|
| `src/ring.rs` | 环段模型 `RingSegment{label,value,on}` + `RingState{segments,focused}` + `rotate_next/prev`（环绕）；纯逻辑可单测；后续加 `RingLevel{Ring,Adjust}` + `adjust_value` + `enter_adjust/adjust_step/commit_adjust/cancel_adjust`；再加 `RingStatus`/`ring_status()`（离线/未保存 4 态） |
| `src/v2_nav.rs` | `NavState` 持 `ring`；`push_to_ui` 推环属性；`dispatch` 按 `ring.level` 分流 Left/Right/Select/Back |
| `src/main.rs` | 初始化 `default_home()`；radial+Conjured 下 Left→rotate_prev / Right→rotate_next；poll 路径 `set_gateway_online(pi5_ok)` |
| `ui/components/radial-ring.slint` | 6 段绕圆（`i*60−90°`）+ 中心核 + 预烘焙辉光 + Q弹一次性转场 + 离线状态行 |
| `ui/components/app-scaffold.slint` | FocusScope（LeftArrow/RightArrow/Return/Space/Escape → gesture 回调）；`use-radial && mode==1` 挂 RadialRing |
| `ui/theme.slint` | `ar-ring-cyan #7BE3FF` / `ar-ring-guide` / `ar-ring-dim` / `ar-ring-warn #FFB020` |

### 3.4 A7Z 手套桥模块（ar-ble-hub，Rust）

| 模块 | 职责 |
|---|---|
| `src/glove.rs` | `Frame::parse`（24B/36B/40B），字段 gesture/bend[5]/quat[4] i16 q15/acc[3]/gyr[3] |
| `src/keymap.rs` | IMU roll + 手势 → 离散 `Action{Left,Right,Select,Summon,Back}`；detent + 去抖（q15 阈值 STEP=6000） |
| `src/keysink.rs` | `KeySink`：打开 `/dev/uinput`，注册虚拟键盘，Action→KEY_LEFT/RIGHT/ENTER/SPACE/ESC |
| `src/calib.rs` | `Calib{open[5],fist[5],imu_level[3]}` + serde；`norm()` 把 raw 映射 0..1000 |
| `src/gesture.rs` | `GestureSolver`：校准 bend → Open/Fist/Pinch/Victory + 迟滞 + 边沿（稳定 N=3 帧发一次） |
| `src/roll.rs` | `RollSolver`：`atan2(ay,az)` 求 roll，相对增量累加，±STEP 出 Left/Right |
| `src/helmet_forward.rs` | 新增 unix-socket server `/run/ar-helmet.sock` 中继头盔原始帧给 ar-hud |

---

## 4. 关键文件清单

| 路径 | 作用 |
|---|---|
| `a7z_ar/AR riding design/spec/README.md` | 骑行 V2 设计包索引 + 目标硬件 + 性能预算 + 5 条优先级原则 |
| `a7z_ar/AR riding design/spec/Requirements.md` | 功能/非功能需求、用例、安全约束、威胁阈值、自动亮度、边缘用例 |
| `a7z_ar/AR riding design/spec/Design Tokens.md` | 颜色/字体/间距/威胁环几何/描边/辉光/动效/Z序 令牌（定值） |
| `a7z_ar/AR riding design/spec/Components.md` | 8 个组件 props/尺寸/状态/动画 |
| `a7z_ar/AR riding design/spec/Behavior.md` | 生命周期、威胁状态机、导航、传感器失效、动效、音频/触觉、数据契约 |
| `a7z_ar/AR riding design/spec/AR HUD V2 Spec.html` + `spec-content.jsx` | 带编号标注的可视化规范（浏览器打开） |
| `a7z_ar/AR in home design/AR-HOME-DESIGN-CONSTRAINTS.md` | 居家 AR HUD 严格约束规范 v1.0（最高权威） |
| `a7z_ar/AR in home design/design-system/tokens.css` | 居家颜色/字体/几何 CSS 令牌 |
| `a7z_ar/AR in home design/design-system/components.css` | 14 个标准组件类 |
| `a7z_ar/AR in home design/design-system/scale-to-fit.js` | 强制 1920×1080 适配脚本 |
| `a7z_ar/AR in home design/design-system/geometry-spec.md` | 几何与布局速查 + 重叠检测伪码 |
| `a7z_ar/AR in home design/reference-screens/{launcher-index,hud-main,scene-control,device-detail,energy-security}.html` | 5 屏已通过 P0 的参考实现 |
| `docs/superpowers/specs/2026-06-14-brake-light-design.md` | 高 G 刹车红灯设计（算法 + 阈值） |
| `docs/superpowers/specs/2026-06-15-a7z-home-radial-design.md` | A7Z 家庭全息环交互设计（IA/状态机/手势/视觉） |
| `docs/superpowers/specs/2026-06-16-bike-hci0-unify-design.md` | 统一 hci0 修骑行黑屏根因 + 双裸 L2CAP 方案 |
| `docs/superpowers/specs/2026-06-16-ring-offline-unsaved-design.md` | 环离线/未保存状态行（online 标志踩坑） |
| `docs/superpowers/plans/2026-06-14-brake-light.md` | 刹车红灯逐任务 TDD 计划 + pytest 用例 |
| `docs/superpowers/plans/2026-06-15-a7z-home-radial-ui.md` | 家庭全息环 UI 里程碑 1/2 计划（含 Slint 代码） |
| `docs/superpowers/plans/2026-06-15-a7z-radial-ui-cont.md` | 二级控制 + 房间/数据续作计划（M3a Adjust 表盘） |
| `docs/superpowers/plans/2026-06-15-a7z-glove-bridge.md` | 手套桥 Plan C（glove→uinput，含 keymap/keysink） |
| `docs/superpowers/plans/2026-06-15-glove-ring-control.md` | glove→ring 完整解算 + 引导式校准（含 40B 线协议） |

---

## 5. 协议与数据格式

### 5.1 骑行 传感器→HUD 遥测（TypeScript 契约）

```ts
type Telemetry = {
  speed_kmh: number;        // GPS 地速
  heading_deg: number;      // GPS 航向 0–360
  position: [lat, lng];
  satellites: number;
  hr_bpm: number | null;
  battery_pct: number;
  radar_threats: Array<{
    lane: 0 | 1 | 2;        // 0=左 1=中 2=右（相对骑手）
    distance_m: number;
    relative_speed_kmh: number;  // > 0 = 正在接近
    confidence: number;     // 0–1
  }>;
  bt_connected: boolean;
  ant_connected: boolean;
};
```
HUD 以 **10 Hz** 摄入，**90 Hz** 插值渲染。

### 5.2 骑行威胁阈值 / 状态编码（RearLaneBars 与 OmniThreatRing 共享）

| 距离 | 状态 | 颜色 | 行为 |
|---|---|---|---|
| ≥ 90 m | TRACKED | `#7BFF59` accent.primary | 实心，无动画 |
| 40–89 m | CLOSING | `#FFB020` state.warn | 辉光光晕，不闪 |
| < 40 m | CRITICAL | `#FF3B30` state.danger | 闪 0.7 s + 强辉光 + 全威胁横幅 |
| 任意距离 closing > 25 km/h | (修饰) | — | closing 指示提亮，横幅提前一档触发 |

- **TTC** = `distance / closingSpeed`，`closingSpeed = (rider_speed − vehicle_speed)` clamp 非负；`closingSpeed ≤ 5 km/h` 一律按 TRACKED。
- **迟滞**：全部阈值 10 m 迟滞；CRITICAL→CLOSING 需距离恢复 >50 m，CLOSING→TRACKED 需 >100 m。
- **雷达车道分配**：±10° 内→lane1(中)；左 10–35°→lane0；右 10–35°→lane2；>35° 忽略；`confidence<0.6` 忽略。

### 5.3 骑行雷达触发条件

- **F6 威胁横幅**：任意后向车辆 `distance < 40m` 或 `TTC < 3s`。
- 横幅副标题示例：`38M · 64 KMH · TTC 2.1S · HOLD LINE`；由 OmniThreatRing 触发时 lane 换成钟点/方位标签（如 `VEHICLE · 4 O'CLOCK`）。
- 音频：临界 2× **800 Hz** 蜂鸣（80 ms/次，1 Hz 重复）；转向 ≤30 m「ding」**1200 Hz** 150 ms；低电 **600 Hz** 双蜂鸣。骨传导换能器，音量随环境麦克风缩放。

### 5.4 骑行威胁环几何令牌（OmniThreatRingV2）

```
ring.sectors   = 12（30°/段，可调 8–16）
ring.origin    = heading-relative，0°=top-center，顺时针
ring.band      = 20px CRITICAL / 16px CLOSING / 10px TRACKED
ring.gap       = 2° 暗缝
ring.proximity = clamp(1 − dist/150, 0, 1) → 弧厚 + 不透明度
ring.empty     = 6% 空扇区 tick；全空时 motion.scan 单次扫描
```
中心保护区 **640 × 360 px** 永不放常驻 UI（仅威胁横幅与转向覆盖可进入）。

### 5.5 居家颜色令牌 + 十六进制/OKLCH 对照

```css
--fg:#ffffff; --fg-dim:rgba(255,255,255,0.80); --muted:rgba(255,255,255,0.46);
--line:rgba(140,220,255,0.34); --line-soft:rgba(140,220,255,0.16);
--accent:#7be3ff; --accent-dim:rgba(123,227,255,0.55);
--ok:#7df5b4; --warn:#ffd166; --danger:#ff7a7a;
```
| Hex | OKLCH | 角色 |
|---|---|---|
| `#000000` | oklch(0 0 0) | 背景纯黑（=AR 透视） |
| `#7be3ff` | oklch(84% 0.14 198) | 唯一青蓝主强调 |
| `#7df5b4` | oklch(89% 0.16 152) | 状态绿 在线/已锁 |
| `#ffd166` | oklch(84% 0.15 80) | 状态黄 警告 |
| `#ff7a7a` | oklch(72% 0.18 22) | 状态红 离线/危险 |

### 5.6 居家安全区与三段式网格（safe-local 坐标）

```
全画布 1920×1080；安全区 (200,120)–(1720,960) = 1520×840
Header  y∈[0,140]     Gutter-1 y∈[140,180]
Main    y∈[180,690]   Gutter-2 y∈[690,740]
Footer  y∈[740,840]
```
安全区外仅允许 §7.5 锚定标记（30×30 十字，0–4 个/屏）。元素密度硬上限：卡片 3 / 芯片 5 / 按钮 4 / 药丸 4 / 状态点 6 / 关键单值 5 / 可交互 ≤7 / 可见 ≤24。字号绝对下限 **20px**，字重 ≤500（透视底上 bold 产生光晕）。

### 5.7 居家真实设备与协议术语（内容真实性约束 §14）

- 设备名必须真实：`Midea CA-32 变频空调`、`Aqara 智能开关`、`Yeelight 吸顶灯`、`小米米家网关`（参考屏用 `Midea · 1.5 匹`）。
- 协议术语必须真实：`Matter 1.3 over Thread` / `Thread 1.4` / `Zigbee 3.0` / `BLE 5.3` / `Wi-Fi 6` / `BLE Mesh` / `Modbus RTU`；参考屏用 `Matter 1.3 · Thread 1.4 · Zigbee 3 · BLE 5.3`，「Matter 1.3 统一抽象层」。
- 数值合理范围：边缘 RTT 1.5–8 ms、网关吞吐 50–200 设备、家庭功率 0.5–12 kW、光伏 0–6 kW、AC 16–30 °C、灯光 0–100% / 2700–6500 K。

### 5.8 FCM360W 手套 40B 线协议（glove_fw_c send_input_frame，已验证）

```
AB | 36(LEN) | p[0]=ver<<4|hand | p[1]=seq | p[2]=gesture(0=host) |
p[3]=flags(0x01 IMU_OK) | p[4..13]=bend[5] i16 (ADS raw>>4 ~0..2047; f4=aux mV) |
p[14..21]=quat i16 (identity 32767,0,0,0) | p[22..23]=aux |
p[24..29]=acc[3] i16 mg | p[30..35]=gyr[3] i16 (gyr_raw*50000/32768) |
crc8(LEN..payload) | 5A
```
- BLE：adv 名 `glove_L`/`glove_R`，svc UUID `...0001`，input `...0002`（notify+CCCD），status `...0003`，ctrl `...0004`（128-bit，GLOVE_UUID_BYTES base），notify 帧 ≤40 Hz。
- Control 特征 `...0004`：`CMD_CALIB_START=0x02`（复位固件自学习）；CAPTURE_OPEN/FIST/ZERO_IMU 为固件 no-op（校准在 host 侧做）。
- FCM360W **偏差记录**（`ar-network-spec/22`）：也见 16-bit UUID(0x180B/2A2D/2A2F/2A2E) + hex-ASCII 包装，与 registry.rs 的 128-bit 不一致。

### 5.9 手套桥离散动作映射

| 手势/输入 | Action | uinput KEY |
|---|---|---|
| Pinch / Tap | Select | KEY_ENTER |
| Open | Summon | KEY_SPACE |
| Fist | Back | KEY_ESC |
| 腕滚 roll +STEP | Right | KEY_RIGHT |
| 腕滚 roll −STEP | Left | KEY_LEFT |

校准后 bend 分类：Open(全 <250) / Fist(全 >700) / Pinch(拇>600 & 食>600 & 中/无/小<400) / Victory(食<300 & 中<300 & 无>600 & 小>600)；norm 到 0..1000。

---

## 6. 数据流与工作流程

### 6.1 骑行威胁检测状态机

CLEAR →(200m 内新车/已知车道)→ TRACKED →(<90m)→ CLOSING →(<40m 或 TTC<2.5s)→ CRITICAL（+横幅）；任意态车辆离开全部 3 车道 >2s → CLEAR。全部转移 10 m 迟滞防抖。

### 6.2 A7Z 家庭全息环交互状态机 + 手套端到端

```mermaid
flowchart TD
  A["Ambient 四角常驻 HUD"] -->|"张掌+抬手 ZERO_IMU"| B["Conjured 一级环"]
  B -->|"腕滚 detent"| B
  B -->|"捏合 PINCH"| C["执行/钻入下一级"]
  B -->|"握拳-转-放 GRAB..RELEASE"| D["Adjust 数值表盘"]
  D -->|"提交"| B
  B -->|"食指 POINT"| E["设备状态卡/数据"]
  B -->|"张掌 OPEN 顶层"| A
  B -->|"5s 不动 腕动重置"| A
  F["告警 门铃/安防/SOS"] -->|"任意态打断浮到最前"| F
```

手套物理链路：
```
FCM360W glove ──BLE notify(...0002, 40B ≤40Hz)──▶ A7Z ar-ble-hub(BLE central, 占 hci0)
  Frame::parse → Calib.norm → GestureSolver + RollSolver → Action
  → KeySink(/dev/uinput) → 内核 input → X11 → 全屏聚焦 smart_home FocusScope
  → v2_nav::dispatch → RadialRing 旋转/选中；HAPTIC 走 Control 特征回写
  (旁路) frame → /run/ar-glove.sock → 独立 glove_calib 引导校准 app
```

### 6.3 骑行导航朝上工作流

- `heading` 由 GPS course 平滑 0.5 s → SVG group `rotate(-heading)`；北针 `+heading` 反转、街道标签 `+heading` 反转保持可读。
- 瓦片 Z16 默认，speed>35 km/h 切 Z15；预取当前视口每方向 1 瓦片缓冲。
- 转向渐进：>500m 60% 亮度；≤500m 满亮；≤100m 350 ms 脉冲；≤30m 满脉冲 + ding。
- 偏航：off route 15 s 变琥珀，30 s 变红 + 语音「rerouting」，5 s 内出新路线。

### 6.4 环离线/未保存状态行数据流

```
poll fetch_state() 失败 → set_gateway_online(false)
  → push_to_ui: online=get_gateway_online()(不被 apply_state 盖回)
  → ring_status(online, level) → set_ring_status_kind/text
  → app-scaffold 透传 → radial-ring status Text(kind!=0 显)
```
四态：离线+Rooms/Devices→「⚠ 网关离线·命令未确认」(琥珀)；离线+Adjust→「未保存·⚠ 离线不会确认」(琥珀)；在线+Adjust→「未保存·Enter 保存」(cyan dim)；在线+Rooms/Devices→隐藏。

---

## 7. 关键技术与攻坚

### 7.1 骑行切换黑屏（Bug1，root cause 实锤）

- **问题**：Victory 手势切骑行模式后黑屏不动。
- **根因（journal 逐帧坐实的自毁链）**：Victory → ar-glove `ModeArbiter` 停 smart-home 并 `systemctl start ar-hud` → ar-hud（即便 `--demo`）的 `wifi_provision` BLE 扫描（`main.rs:110`）**拉起 `bluetooth.service`** → ar-glove `Conflicts=bluetooth.service`（裸 L2CAP 要 bluetoothd 关）被 systemd **停掉** → ar-glove 退出触发 `ModeArbiter::stop_all()`（`main.rs:144`）**停掉刚起的 ar-hud + smart-home** → 三 UI 全 down 黑屏。两独立缺陷 D1（hci0/bluetoothd 独占冲突）+ D2（退出 stop_all 拆 UI）。
- **解决（方案 A，spike PASS）**：ar-glove 同持**手套 + 头盔两条裸 L2CAP central**，头盔帧经 unix socket `/run/ar-helmet.sock` 转发给 ar-hud，ar-hud 弃用 bluer 从 socket 消费，bluetoothd 永不起。删 `Conflicts=bluetooth`；`stop_all()` 常驻化不拆 UI；`wifi_provision` BLE 扫描门控关闭。Phase 0 spike **2026-06-16 PASS（commit e963e07）**：手套 + 头盔并发裸链稳定，头盔反复重连期间 glove 持续 streaming 1792 帧不断。

### 7.2 高 G 刹车检测（朝向无关）

- **问题**：单条 G8 灯条平时作转向，需在急刹时点纯红尾灯，且不依赖头盔朝向。
- **根因/难点**：加速度含重力，长急刹会把 EMA 基线带偏导致 `mag` 衰减误释放；主线程新增 IMU 读与 upload 线程争用 I2C。
- **解决**：`brake_detect.py` 纯逻辑——① 重力基线 `g_vec` 慢 EMA（τ≈2s，α=0.05）；② 动态加速度 `d=a−g_vec`，`mag=|d|`；③ `mag ≥ FREEZE(0.3g≈2.9)` 时**冻结** EMA 不更新；④ `mag ≥ BRAKE(0.5g≈4.9)` 持续 ≥SUSTAIN(120ms) 触发；⑤ 掉回后 HOLD(1500ms) 余晖再灭。引入 `i2c_lock` 串行化所有 I2C 读。刹车优先覆盖转向，走满 255 不经 `BRIGHTNESS=48` 缩放。MicroPython 兼容：无 f-string / 无类型注解，用 `utime.ticks_diff` 防回绕。

### 7.3 头盔遥测「连上却零 notify」

- **问题**：spike 中头盔连上 + 开 2 个 CCCD 后 4s 零 notify → 超时重连。
- **根因（疑）**：桌面裸上电无传感器（心率/雷达/车速）→ 无遥测可发，或需先写 start 命令。
- **状态（未决 🟡）**：Phase 1 须确认头盔何时/如何发遥测（查 ar-hud `ble.rs` 订阅哪个 char、是否曾收真数据、查 COM49 串口）。

### 7.4 手套桥「按住狂发键」与四元数 roll 非线性

- **问题**：keymap 每帧 gesture 匹配就发键，真手套连续流帧会按住 PINCH/OPEN/FIST 狂发 Enter/Space/Esc；用 `quat[1]` 当 roll 是 `≈sin(θ/2)·axis`，过 ~90° 变号，累加器停滞/反向。sim 每手势只发一帧掩盖了两问题。
- **解决**：GestureSolver 记 `last_gesture` 仅跳变（neutral→手势，稳定 N=3 帧）发一次并 re-arm；RollSolver 改从 `atan2(ay,az)` 求 roll + 解缠角度增量、STEP 改角度阈值，需真手套 IMU 校准轴。

### 7.5 环离线值「跳回去」+ online 标志不可复用

- **问题**：网关离线时环乐观改值，`fetch_state()` 失败回灌 `last_state.json` 缓存盖回乐观写（主灯 75%→跳回 90%），用户不知为何。
- **根因（实现前核对发现的坑）**：`apply_state()` 结尾**无条件** `ui.set_online(true)`（`main.rs:652`），poll 顺序 `set_online(pi5_ok)`(2452)→`apply_state`(2495)，故 `online` 每轮被强制改回 true，离线也 true 不可复用；且 `online` 喂 AmbientCorners wifi 角标，改它违「不 freelance UI」。
- **解决**：新增专用 `gateway-online: bool` 属性（不接 AmbientCorners），poll 喂 `pi5_ok`，push_to_ui 读它算 `ring_status()` 四态；零新管线、爆炸半径最小。

### 7.6 A7Z 主线程空转（全息环前置阻塞）

- **问题**：当前家居 UI winit 主线程事件循环空转、100% 一核 @ 0fps，全息动效无 60Hz 余量。
- **解决方向（Plan A，独立）**：切 `backend-linuxkms-noseat` 直出 KMS（注意面板在 HDMI-A-1、需停 lightdm 让出 DRM master），或定位 winit Poll 忙轮询。全息环用一次性转场 + 静止 0 重绘先做，不加剧空转。

### 7.7 无光学手部追踪下的「环浮在手上」

- **问题**：BLE 手套只给 IMU 朝向，无光学手追，做不到环真浮在手上。
- **解决**：固定锚点（下方居中）+ 腕转驱动焦点；唤出即 `ZERO_IMU` + 全程相对旋转免疫 yaw 漂移。5 个互不冲突离散手势 + 腕滚；FIST 静止态 / VICTORY / OK / THUMBS_UP 全留空降误识别；动作前 GESTURE_STABLE 去抖；单手套全功能，双手套仅 SOS/联合确认。

---

## 8. 部署 / 运行 / 状态

### 8.1 骑行头盔（F413 + EC200U）

- 源目录 `E:\2026socchina\200U_in_test\code\`，部署工具 `..\deploy_f413.py`，控制台口 **COM49**（会变）。
- PC 单测 `python -m pytest .../tests/test_brake_detect.py -v`（纯逻辑）；设备验证：部署 + 复位，手持板做明显急停 → G8 变纯红维持 ~1.5s 余晖后恢复，轻晃不触发。
- 验收：急刹 ≥0.5g 持续 ≥120ms → 0.1–0.2s 内纯红满亮；减速停后 ~1.5s 再灭；日常颠簸/缓慢倾斜/转弯不误触发；不影响 4G/TCP/GNSS/BLE/音频/转向。

### 8.2 A7Z 家庭全息环（smart_home_slint_a7z）

- 板上无本地 toolchain，构建走 `cargo build --release`（`push_smart_home_a7z.py deploy` / `push_ble_hub.py`）；`D:/anaconda3/python.exe .../tools/push_smart_home_a7z.py deploy` 会板上编译、重启服务、回拉截图 `screenshots/smart-home-on-a7z.png`。
- 单测板上 `cargo test --lib ring::`；视觉验证 `_ring_capture.py` 截图；重启 `sudo systemctl restart smart-home`。
- 数据/控制走网关 `192.168.3.200:8765` 的 `/api/ar/snapshot`、`/api/ar/ws`、`/api/ar/control`（`ar-network-spec/30`）。

### 8.3 A7Z 手套桥（ar-ble-hub）

- C1 里程碑（无实物手套）已完成：keymap(6/6 单测) + KeySink(uinput libc) + sim(`AR_GLOVE_SIM=1` 绕过 BLE)，板上验证合成手套 → 环召唤 + 旋转（截图 `screenshots/glove-sim-a.png`/`-b.png`）；commit `cb10b1c`/`f2eb11b`/`a3257d8` 已 push，Review APPROVE 无 Critical。
- 运行 uinput 需 root：`sudo AR_GLOVE_SIM=1 RUST_LOG=info ./target/release-dev/ar-ble-hub`。
- ar-ble-hub `Conflicts=ar-mode-switcher.service`（抢 hci0），启用前须停 mode-switcher；C2（真 FCM360W 16-bit/hex-ASCII 适配 + HAPTIC）待手套上电。
- 校准：`glove_calib` 独立 Slint app 读 `/run/ar-glove.sock` 引导张开/握拳/捏合/静止/腕转 → 写 `/etc/ar-glove/calib.json`，ar-ble-hub 热重载（SIGHUP / mtime-watch）。

### 8.4 骑行黑屏统一 hci0（bike-hci0-unify）

- A 路径 Phase 0 spike **PASS（e963e07）**；分支 `darken_neko`，只 push 不 force，不碰网关 QSM368zp。改动面：`ar-ble-hub/src/l2cap.rs`（多设备裸 reader）、新增 `helmet_forward.rs`、`ar-glove.service` 删 `Conflicts=bluetooth`、`ar-hud-slint/src/ble.rs`（或 `helmet_socket.rs` 从 socket 读）、`main.rs`（bike 走 socket 源 + 门控 wifi_provision BLE）。头盔 BD `F7:AD:3C:B5:1A:D5`（板上裸扫 `_helmet_scan.py`）。

### 8.5 居家 OPTIC 参考屏

- 版本 `v1.0 · 2026-05-26 · 嵌入式系统设计赛 OPTIC Home OS · AR HUD 模块`。
- 5 屏参考实现（hud-main 客厅主视图 / scene-control 情景模式 / device-detail 空调详情 440px 仪表 / energy-security 能源与安防 / launcher-index 竞赛评审）P0 自检全过，几何验证记录见 `geometry-spec.md §7`（如 hud-main cards↔bot 115px ✓、device-detail dial 适配 470 高 main ✓）。
- 每屏自包含单一 `<style>` + 单一 `<script>`，无外部 CSS/JS 依赖，NEVER 引 CDN/Google Fonts/Tailwind/Bootstrap；index.html 用 `<iframe>` 嵌 screens/*.html 预览。
