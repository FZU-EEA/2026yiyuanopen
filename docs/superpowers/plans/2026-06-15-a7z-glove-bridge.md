# A7Z 手套桥实现计划（Plan C）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 让手套手势经 `ar-ble-hub` 映射成**离散键盘事件注入 uinput**，由 `smart_home` 现有的 FocusScope（方向键/回车/空格/Esc）驱动全息环——**smart_home 零改动**。

**Architecture:** glove 帧 → `glove::Frame::parse` → **新的 IMU/手势→动作 mapper**（roll 量化成 Left/Right + detent 去抖；PINCH→Enter；OPEN→Space 召唤；FIST→Esc 返回）→ **新的 `KeySink`**（`/dev/uinput` 虚拟键盘，发 KEY_LEFT/RIGHT/ENTER/SPACE/ESC）→ 内核 input → X11 → 全屏聚焦的 smart_home → FocusScope → `v2_nav::dispatch` → 环旋转/选中。

**Tech Stack:** Rust（ar-ble-hub，bluer/tokio）、Linux uinput（`/dev/uinput`，evdev KEY codes）、板上 cargo build、X11/scrot 验证。

**硬件约束（重要）：** 目前**没有实物手套在广播**，且 FCM360W 用 16-bit UUID(0x180B/2A2D/2A2F/2A2E) + hex-ASCII 包装（`ar-network-spec/22` 记录的偏差，与 `registry.rs` 的 128-bit 不一致）。因此：
- **C1（本计划主体，无需手套）**：KeySink + mapper + **合成帧仿真**（`AR_GLOVE_SIM=1` 跑脚本化手势，不开 BLE 引擎），板上验证环响应。
- **C2（阻塞硬件）**：真 FCM360W 连接 + 16-bit/hex-ASCII 适配，留待手套上电。

## 现有结构（trust these）
- `ar-ble-hub/src/main.rs`: BLE 引擎 → `HubEvent` channel → `handle_event(sink, arbiter, ev)`；glove 帧分支 `frame.to_input(hand)` → `sink.emit(iev)`。sink = `LogSink`。
- `src/input.rs`: `InputEvent`{PointerHint/Click/DragStart/DragEnd}、`trait InputSink{fn emit(&mut self, InputEvent)}`、`LogSink`。
- `src/glove.rs`: `Gesture`{None/Open/Fist/Point/Pinch/Victory/ThumbsUp/Ok/Grab/Release/Tap}、`Frame`{gesture, bend[5], quat[4] i16 q15, aux, flags...}、`Frame::parse(&[u8])->Option<Frame>`、`to_input(hand)->Vec<InputEvent>`（指针向，**本计划不复用，改走离散 mapper**）。
- `src/registry.rs`: `SourceKind::Glove(Hand)`、`Hand`{L,R}。
- smart_home FocusScope（`a7z_ar/smart_home_slint_a7z/ui/components/app-scaffold.slint:320`）已处理 Key.LeftArrow/RightArrow/Return/Space/Escape → `on-gesture-focus-left/right/select/summon/back`。

## 文件结构
| 文件 | 责任 | 动作 |
|---|---|---|
| `src/keymap.rs` | IMU roll + 手势 → 离散动作（Left/Right/Select/Summon/Back）；detent + 去抖。纯逻辑可单测 | 新建 |
| `src/keysink.rs` | `KeySink`：打开 /dev/uinput，注册虚拟键盘，动作→KEY_* 注入 | 新建 |
| `src/main.rs` | `AR_GLOVE_SIM=1` 时跑合成帧→keymap→KeySink（跳过 BLE 引擎）；否则现有路径但 sink 用 KeySink + keymap | 改 |
| `src/sim.rs` | 合成手套帧脚本源（召唤→右转×2→选中→返回） | 新建 |
| `Cargo.toml` | 无新依赖（uinput 用裸 ioctl/write via libc?）；若用 `libc` 则加 | 改 |

> uinput 实现：可用纯 `libc`（open `/dev/uinput`、`UI_SET_EVBIT/UI_SET_KEYBIT` ioctl、`UI_DEV_SETUP`/`UI_DEV_CREATE`、write `input_event`）。加 `libc = "0.2"`。避免引第三方 evdev crate 以保持 arm64 原生构建简单。

---

## C1 · 里程碑：合成手势驱动环（无需实物手套）

### Task 1: keymap —— IMU roll/手势 → 离散动作（TDD）
**Files:** Create `src/keymap.rs`; 测试同文件。

- [ ] Step 1 写失败测试 + 实现：
```rust
//! 手套 → 离散环动作映射。roll 量化为左右步进（detent + 去抖），手势映射执行键。
use crate::glove::{Frame, Gesture};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action { Left, Right, Select, Summon, Back, None }

/// 把 q15 四元数的 roll 分量近似成角度步进。状态机持有上次落点，跨过 ±STEP 才发一步。
pub struct KeyMap { last_roll_q15: i16, accum: i32 }
const STEP: i32 = 6000; // q15 阈值 ≈ 腕滚一档；去抖

impl KeyMap {
    pub fn new() -> Self { Self { last_roll_q15: 0, accum: 0 } }
    /// 输入一帧，输出 0..N 个离散动作（先手势、再 roll 步进）。
    pub fn feed(&mut self, f: &Frame) -> Vec<Action> {
        let mut out = Vec::new();
        match f.gesture {
            Gesture::Pinch | Gesture::Tap => out.push(Action::Select),
            Gesture::Open  => out.push(Action::Summon), // 上下文区分(召唤/返回)交给 UI；本桥统一发 Summon=Space
            Gesture::Fist  => out.push(Action::Back),
            _ => {}
        }
        // roll：用 quat[1] (x) 作相对步进近似（真实现可换 yaw）。
        let roll = f.quat.get(1).copied().unwrap_or(0) as i32;
        self.accum += roll - self.last_roll_q15 as i32;
        self.last_roll_q15 = f.quat.get(1).copied().unwrap_or(0);
        while self.accum >= STEP { self.accum -= STEP; out.push(Action::Right); }
        while self.accum <= -STEP { self.accum += STEP; out.push(Action::Left); }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn frame(g: Gesture, qx: i16) -> Frame { /* 构造最小 Frame；按 glove.rs 字段 */ unimplemented!() }
    #[test] fn pinch_selects() { /* feed Pinch → [Select] */ }
    #[test] fn roll_right_steps() { /* 连续增大 qx 跨 STEP → 含 Right */ }
}
```
> 实现 `frame(...)` 测试辅助需按 `glove.rs` 的 `Frame` 真实字段构造（gesture/quat 等）。若 `Frame` 字段私有，加 `#[cfg(test)]` 构造或公开必要字段。Build 时按编译器报错对齐。

- [ ] Step 2-5: 板上 `cargo test keymap::` 绿、commit。

### Task 2: KeySink —— uinput 虚拟键盘
**Files:** Create `src/keysink.rs`; Modify `Cargo.toml`（加 `libc = "0.2"`）。

- [ ] 实现 `KeySink`：`new()` 打开 `/dev/uinput`，`UI_SET_EVBIT(EV_KEY)` + 注册 KEY_LEFT/RIGHT/ENTER/SPACE/ESC，`UI_DEV_SETUP`+`UI_DEV_CREATE`；`fn send(&mut self, Action)` 写 key down+up `input_event`（含 EV_SYN）。Action→KEY_*：Left→KEY_LEFT, Right→KEY_RIGHT, Select→KEY_ENTER, Summon→KEY_SPACE, Back→KEY_ESC。
- [ ] 编译通过（板上，需 root 才能开 /dev/uinput——运行时验证，不在单测）。commit。

### Task 3: sim + main 接线（合成帧验证）
**Files:** Create `src/sim.rs`; Modify `src/main.rs`。

- [ ] `sim.rs`：产出脚本化 `Frame` 序列（t0 Open=召唤；+1.5s 起 roll 右转两档；+? Pinch 选中；+? Fist 返回），间隔发送。
- [ ] `main.rs`：`if std::env::var("AR_GLOVE_SIM").as_deref()==Ok("1")` → **不开 BLE 引擎**，跑 `sim → KeyMap::feed → KeySink::send`，循环；否则现有路径（glove 帧 sink 换成 KeySink+KeyMap，替换 `to_input` 那段）。
- [ ] **板上验证**：smart_home 全屏运行中（已部署）；`sudo AR_GLOVE_SIM=1 RUST_LOG=info ./target/release-dev/ar-ble-hub &`（root，开 uinput）；隔几秒 scrot 两张——应见环**被召唤出来 + 焦点右移两段 + 选中**，证明 glove→uinput→FocusScope→环 全链路通（无需实物手套）。停掉 sim 进程。commit。

> 焦点风险：smart_home 的 FocusScope 需有 X 键盘焦点。若 sim 注入的键环无反应，多半是 FocusScope 未抓焦点——则在 smart_home 启动时让根 FocusScope `focus()`（这是允许的 smart_home 改动，记为 Task 3b）。

### Task 3b（条件）: 确保 FocusScope 抓焦点
若 Task 3 验证环不响应注入键：`smart_home` 启动后 `ui.invoke_*` 或在 .slint 里给根 FocusScope 设初始焦点（`init => { fs.focus(); }`）。改动 + 重新部署 smart_home + 复验。commit。

---

## C2 · 里程碑（阻塞：需实物手套上电）
- 适配 FCM360W：`registry.rs` 加按名(`glove_L/glove_R`)过滤例外 + 16-bit UUID(服务0x180B/notify0x2A2F)，`ble.rs` 订阅；解析 hex-ASCII 包装（`ar-network-spec/22`）→ 原 24B 帧 → 现有 `Frame::parse`。
- 部署 ar-ble-hub.service（注意 `Conflicts=ar-mode-switcher.service`，二者抢 hci0——启用前停 mode-switcher）。
- HAPTIC 回写（Control 特征）确认震。
- 真手套端到端：戴手→腕转→环转，捏合→选中。

### C2 前必修（C1 code review 暴露，仅影响真手套路径，sim 路径不受影响）
- **手势边沿检测**（`keymap.rs:61-66`）：现在每帧 gesture 匹配就发键；真手套连续流帧 → 按住 PINCH/OPEN/FIST 会狂发 Enter/Space/Esc。改：`KeyMap` 记 `last_gesture`，仅在跳变(neutral→手势)时发一次。sim 因每手势只发一帧而掩盖了此问题。
- **四元数 roll 推导**（`keymap.rs:68-80`）：现用 `quat[1]` 当相对 roll，是 `≈sin(θ/2)·axis`，非线性、过 ~90° 变号 → 真 IMU 连续腕滚时累加器会停滞/反向。改：从四元数 `atan2` 取前臂轴 roll、累加**解缠**角度增量；`STEP` 改成角度阈值。**需用真手套 IMU 数据校准轴/约定**，故放 C2 验证。sim 用合成单调值掩盖了此问题（届时 `sim.rs` 也要发真实滚动四元数）。
- **X 焦点管理**（C1 验证时实测）：常驻 `optic-hud` Chromium kiosk 抢 X 键盘焦点；家居模式必须把 smart_home 抬到最前并夺焦（或停 kiosk），注入键才落到环上。归 `ar-mode-switcher` 进入 home 模式时处理。
- 次要硬化（C1 review，可选）：`send()` 非原子（部分写可能卡住按键）、`write_event` 短写 errno、send 连续失败无回退。

### C1 实测状态（已完成并验证）
keymap（6/6 单测）+ KeySink（uinput libc）+ sim（`AR_GLOVE_SIM=1` 绕过 BLE）已实现，板上验证合成手套 → 环召唤 + 旋转（截图 `screenshots/glove-sim-a.png`/`-b.png`）。commit `cb10b1c`/`f2eb11b`/`a3257d8`，已 push。Review 判 APPROVE，无 Critical，uinput FFI 布局/ioctl/资源清理均正确。

## 自检对照 spec §9
- roll→Left/Right、PINCH→Select、OPEN→Summon、FIST→Back：Task 1 ✓（HAPTIC/POINT 详看留 C2/后续）
- 触觉回写：C2 ✓（C1 无手套不可发）
- 单手套可用：C1 仿真即单源 ✓
