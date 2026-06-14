# A7Z 家庭模式 · 全息环 UI 实现计划（Plan B）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有 `smart_home_slint_a7z` 里，把 Conjured 模式从 4×3 瓦片网格替换/并存为一个**全息径向环**（极简发光 + Q弹一次性转场），键盘/mock 驱动，能构建到 A7Z 板上截屏验证。

**Architecture:** 复用现有 `v2_nav::Mode`(Ambient/Conjured)、`summon()`/`tick()`/`idle_progress()`、gesture dispatch、`AmbientCorners` 四角、`Theme` AR 调色板。新增：① 环段数据类型 + 环焦点状态（纯 Rust，可单测）；② `radial-ring.slint` 视觉组件（驱动属性 `ring-focused`/`ring-segments`）；③ 在 `AppScaffold` 里 `use-radial` 开关下于 Conjured 显示环。视觉用 build+板上截屏验证（Slint UI 不可单测）。

**Tech Stack:** Rust + Slint 1.8（femtovg/winit/X11），cargo build --release on-board，paramiko 部署脚本，scrot 截屏。

**本计划范围**：里程碑 1（静态环上板）+ 里程碑 2（旋转 + Q弹辉光 + 一次性转场）。控制原型(4 种)、房间/数据三面、手套桥(`ar-ble-hub`)为后续独立计划，见 §后续。

---

## 前置项（阻塞 · 另计划）

A7Z 当前 winit 主线程空转、100% 一核 @ 0fps（[[a7z-ui-cpu-spin]]）。**本计划可在该问题之上先做（环用一次性转场、静止 0 重绘，不加剧空转）**，但全息转场要跑顺需先修空转（切 `backend-linuxkms-noseat` 直出 KMS，注意面板在 HDMI-A-1、需停 lightdm，见 [[a7z-dp-hotplug-recovery]]）。此为 Plan A，独立推进；里程碑 1/2 不依赖它完成，只依赖它拿到流畅截屏。

## 文件结构

| 文件 | 责任 | 动作 |
|---|---|---|
| `src/ring.rs` | 环段模型 + 环焦点旋转逻辑（纯 Rust，可单测） | 新建 |
| `src/v2_nav.rs` | `NavState` 增 `ring` 字段；`push_to_ui` 推环属性 | 改 |
| `src/main.rs` | 初始化环段；Left/Right 在 radial+Conjured 下转环焦点 | 改 |
| `ui/theme.slint` | 加 `ar-ring-cyan` 等 token | 改 |
| `ui/data-types.slint` | 加 `RingSegmentData` struct | 改 |
| `ui/main.slint` | `AppWindow` 加 `ring-segments`/`ring-focused`/`use-radial` 属性并下传 | 改 |
| `ui/components/radial-ring.slint` | 环视觉组件（段位/中心核/活动辉光/转场） | 新建 |
| `ui/components/app-scaffold.slint` | Conjured 且 use-radial 时显示 RadialRing | 改 |

---

## 里程碑 1：静态径向环在 Conjured 模式上板

### Task 1: 环段模型 + 焦点旋转（纯 Rust，TDD）

**Files:**
- Create: `a7z_ar/smart_home_slint_a7z/src/ring.rs`
- Test: 同文件 `#[cfg(test)] mod tests`

- [ ] **Step 1: 写失败测试**

`src/ring.rs`:
```rust
//! 径向环：6 段固定模型 + 焦点旋转。纯逻辑，无 Slint 依赖，可单测。

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RingSegment {
    pub label: String,   // 完整词：灯光/场景/空调/窗帘/门锁/影音
    pub value: String,   // 当前值文本，如 "80%"
    pub on: bool,
}

#[derive(Debug, Clone)]
pub struct RingState {
    pub segments: Vec<RingSegment>,
    pub focused: usize,
}

impl RingState {
    /// 默认 6 段（spec §6）。
    pub fn default_home() -> Self {
        let names = ["灯光", "场景", "空调", "窗帘", "门锁", "影音"];
        RingState {
            segments: names.iter().map(|n| RingSegment {
                label: n.to_string(), value: String::new(), on: false,
            }).collect(),
            focused: 0,
        }
    }
    /// 顺时针下一段（环绕）。
    pub fn rotate_next(&mut self) {
        if self.segments.is_empty() { return; }
        self.focused = (self.focused + 1) % self.segments.len();
    }
    /// 逆时针上一段（环绕）。
    pub fn rotate_prev(&mut self) {
        if self.segments.is_empty() { return; }
        self.focused = (self.focused + self.segments.len() - 1) % self.segments.len();
    }
    pub fn focused_segment(&self) -> Option<&RingSegment> {
        self.segments.get(self.focused)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_has_six_full_word_segments() {
        let r = RingState::default_home();
        assert_eq!(r.segments.len(), 6);
        assert_eq!(r.segments[0].label, "灯光");
        assert_eq!(r.focused, 0);
    }

    #[test]
    fn rotate_next_wraps() {
        let mut r = RingState::default_home();
        for _ in 0..5 { r.rotate_next(); }
        assert_eq!(r.focused, 5);
        r.rotate_next();
        assert_eq!(r.focused, 0); // 环绕
    }

    #[test]
    fn rotate_prev_wraps() {
        let mut r = RingState::default_home();
        r.rotate_prev();
        assert_eq!(r.focused, 5); // 0 → 5 环绕
    }
}
```

- [ ] **Step 2: 跑测试确认失败（模块未接入）**

Run: `cd a7z_ar/smart_home_slint_a7z && cargo test --lib ring:: 2>&1 | tail -20`
Expected: 编译失败 —— `ring` 未在 crate 声明（下一步加 `mod ring;`）。

- [ ] **Step 3: 在 crate 声明模块**

`src/main.rs`，在现有 `mod` 列表（约第 6–13 行，`mod api; mod camera; ... mod v2_nav; mod xiaomi;`）加：
```rust
mod ring;
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cargo test --lib ring:: 2>&1 | tail -20`
Expected: `test result: ok. 3 passed`

- [ ] **Step 5: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/src/ring.rs a7z_ar/smart_home_slint_a7z/src/main.rs
git commit -m "feat(a7z-home): ring segment model + focus rotation (unit-tested)"
```

### Task 2: 主题 cyan token + RingSegmentData 类型

**Files:**
- Modify: `a7z_ar/smart_home_slint_a7z/ui/theme.slint`（global `Theme`，AR 调色板区，约 70–95 行）
- Modify: `a7z_ar/smart_home_slint_a7z/ui/data-types.slint`

- [ ] **Step 1: 加 cyan token**

`ui/theme.slint`，在 `ar-green` 行后加：
```slint
    out property <color> ar-ring-cyan:  #7BE3FF;            // spec 单一 accent
    out property <color> ar-ring-guide: rgba(123, 227, 255, 0.10);
    out property <color> ar-ring-dim:   rgba(106, 135, 148, 1.0);
```

- [ ] **Step 2: 加环段数据类型**

`ui/data-types.slint`，文件末尾加：
```slint
export struct RingSegmentData {
    label: string,
    value: string,
    is-on: bool,
}
```

- [ ] **Step 3: 验证 Slint 编译（本地 host）**

Run: `cargo build --release 2>&1 | tail -20`
Expected: 编译通过（类型/属性已被识别，暂未使用不报错）。

- [ ] **Step 4: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/ui/theme.slint a7z_ar/smart_home_slint_a7z/ui/data-types.slint
git commit -m "feat(a7z-home): cyan ring token + RingSegmentData type"
```

### Task 3: AppWindow 暴露环属性并下传

**Files:**
- Modify: `ui/main.slint`（`AppWindow`，Phase G 属性区约 114–124 行；以及向 `AppScaffold` 传参处）

- [ ] **Step 1: AppWindow 加 in 属性**

`ui/main.slint`，在 `tiles: [DeviceTileData]`（约 124 行）后加：
```slint
    in property <[RingSegmentData]> ring-segments;
    in property <int> ring-focused: 0;
    in property <bool> use-radial: true;
```

- [ ] **Step 2: 下传给 AppScaffold**

`ui/main.slint`，在实例化 `AppScaffold { ... }` 处（绑定 `mode`/`idle-progress`/`tiles` 的同一块）加：
```slint
        ring-segments: root.ring-segments;
        ring-focused: root.ring-focused;
        use-radial: root.use-radial;
```

- [ ] **Step 3: AppScaffold 声明同名 in 属性**

`ui/components/app-scaffold.slint`，在其 `mode`/`idle-progress` 属性附近加：
```slint
    in property <[RingSegmentData]> ring-segments;
    in property <int> ring-focused: 0;
    in property <bool> use-radial: true;
```
（若 `RingSegmentData` 未自动可见，在文件顶部 import：`import { RingSegmentData } from "../data-types.slint";`）

- [ ] **Step 4: 验证编译**

Run: `cargo build --release 2>&1 | tail -20`
Expected: 通过。

- [ ] **Step 5: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/ui/main.slint a7z_ar/smart_home_slint_a7z/ui/components/app-scaffold.slint
git commit -m "feat(a7z-home): plumb ring props through AppWindow → AppScaffold"
```

### Task 4: radial-ring.slint 视觉组件（静态）

**Files:**
- Create: `ui/components/radial-ring.slint`

- [ ] **Step 1: 写组件**

`ui/components/radial-ring.slint`：
```slint
import { Theme } from "../theme.slint";
import { RingSegmentData } from "../data-types.slint";

// 全息径向环：6 段绕圆排布 + 中心核。纯黑底（AR 透视），单一 cyan accent。
// 由 ring-focused 决定活动段；几何用 cos/sin 在组件内算。
export component RadialRing inherits Rectangle {
    in property <[RingSegmentData]> segments;
    in property <int> focused: 0;
    in property <bool> shown: false;

    background: transparent;
    property <length> ring-radius: 300px;   // node 圆半径（1080p 下大轮盘）
    property <length> cx: self.width / 2;
    property <length> cy: self.height / 2;

    // 极淡引导圆
    guide := Rectangle {
        width: root.ring-radius * 2;
        height: self.width;
        x: root.cx - self.width / 2;
        y: root.cy - self.height / 2;
        border-radius: self.width / 2;
        border-width: 1px;
        border-color: Theme.ar-ring-guide;
        background: transparent;
    }

    // 6 段标签，按角度排布（i*60° - 90° 从顶部顺时针）
    for seg[i] in root.segments : Text {
        property <angle> a: (i * 60 - 90) * 1deg;
        text: seg.label;
        font-size: 22px;
        font-weight: 600;
        color: i == root.focused ? Theme.ar-ring-cyan : Theme.ar-ring-dim;
        horizontal-alignment: center;
        x: root.cx + root.ring-radius * cos(a) - self.width / 2;
        y: root.cy + root.ring-radius * sin(a) - self.height / 2;
    }

    // 活动段辉光（预烘焙感：径向渐变圆，不实时 blur）
    glow := Rectangle {
        property <angle> fa: (root.focused * 60 - 90) * 1deg;
        width: 110px; height: 110px;
        border-radius: 55px;
        x: root.cx + root.ring-radius * cos(fa) - self.width / 2;
        y: root.cy + root.ring-radius * sin(fa) - self.height / 2;
        background: @radial-gradient(circle, Theme.ar-ring-cyan.with-alpha(0.30) 0%, transparent 70%);
    }

    // 中心核：当前聚焦段
    VerticalLayout {
        x: root.cx - self.preferred-width / 2;
        y: root.cy - self.preferred-height / 2;
        alignment: center;
        Text {
            text: root.segments[root.focused].label;
            font-size: 15px;
            color: Theme.ar-ring-cyan;
            horizontal-alignment: center;
        }
        Text {
            text: root.segments[root.focused].value;
            font-size: 30px;
            font-weight: 700;
            color: white;
            horizontal-alignment: center;
        }
    }
}
```

> 注：Slint 的 `cos(angle)`/`sin(angle)` 接受 `angle` 类型返回 float，乘 `length` 得位置。若 `with-alpha`/`@radial-gradient` 语法在 1.8 上有出入，按编译器报错调整（这是 build+截屏迭代点）。

- [ ] **Step 2: 验证编译**

Run: `cargo build --release 2>&1 | tail -30`
Expected: 通过；如 Slint 语法报错，按报错修正 `cos/sin`、`with-alpha`、`@radial-gradient` 用法后再过。

- [ ] **Step 3: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/ui/components/radial-ring.slint
git commit -m "feat(a7z-home): static RadialRing slint component"
```

### Task 5: 在 Conjured 模式挂载环；Rust 初始化环段

**Files:**
- Modify: `ui/components/app-scaffold.slint`（Conjured 渲染区）
- Modify: `src/v2_nav.rs`（NavState 加 ring；push 环属性）
- Modify: `src/main.rs`（初始化默认环段）

- [ ] **Step 1: app-scaffold 挂载 RadialRing**

`ui/components/app-scaffold.slint` 顶部 import：
```slint
import { RadialRing } from "radial-ring.slint";
```
在渲染 `TileGridPage` 的同层（Conjured 内容区），加条件显示：
```slint
    if root.use-radial && root.mode == 1 : RadialRing {
        width: 100%; height: 100%;
        segments: root.ring-segments;
        focused: root.ring-focused;
        shown: root.mode == 1;
    }
```
并把原 `TileGridPage` 的显示条件改为 `if !root.use-radial && root.mode == 1`（保留旧网格做 A/B，不删）。

- [ ] **Step 2: NavState 加 ring 字段**

`src/v2_nav.rs`，`use` 区加 `use crate::ring::RingState;`；`NavState` struct（约 130 行）加字段：
```rust
    pub ring: RingState,
```
`NavState::default()`（或 Default 派生处）初始化 `ring: RingState::default_home()`。若是 `#[derive(Default)]`，给 `RingState` 也派生 `Default`（或手写 `Default for NavState` 调 `default_home()`）。

- [ ] **Step 3: push_to_ui 推环属性**

`src/v2_nav.rs` 的 `push_to_ui`（约 626 行）末尾加：
```rust
    ui.set_ring_focused(state.ring.focused as i32);
    let segs: Vec<RingSegmentData> = state.ring.segments.iter().map(|s| RingSegmentData {
        label: SharedString::from(s.label.as_str()),
        value: SharedString::from(s.value.as_str()),
        is_on: s.on,
    }).collect();
    ui.set_ring_segments(ModelRc::new(VecModel::from(segs)));
```
（确保文件已 `use slint::{Model, ModelRc, VecModel, SharedString};` 与生成类型 `RingSegmentData`。）

- [ ] **Step 4: 验证编译（host）**

Run: `cargo build --release 2>&1 | tail -30`
Expected: 通过。

- [ ] **Step 5: 上板构建 + 截屏验证**

Run: `D:/anaconda3/python.exe E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_smart_home_a7z.py deploy`
Expected: 板上 `cargo build --release` 通过、服务重启、回拉截图到 `a7z_ar/AR_linux_a7z/screenshots/smart-home-on-a7z.png`。
验证：按 Space/H 唤出后（mode→Conjured），截图应显示**居中的发光六段环**（灯光/场景/空调/窗帘/门锁/影音）+ 中心核 + 活动段 cyan 辉光，四角 AmbientCorners 仍在。

- [ ] **Step 6: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/src/v2_nav.rs a7z_ar/smart_home_slint_a7z/src/main.rs a7z_ar/smart_home_slint_a7z/ui/components/app-scaffold.slint
git commit -m "feat(a7z-home): mount RadialRing in Conjured mode; deploy+screenshot verified"
```

---

## 里程碑 2：旋转 + Q弹辉光 + 一次性转场

### Task 6: Left/Right 旋转环焦点（TDD + 上板）

**Files:**
- Modify: `src/ring.rs`（测试已覆盖 rotate_next/prev）
- Modify: `src/main.rs`（在 radial+Conjured 下，Left→rotate_prev、Right→rotate_next，推 UI）

- [ ] **Step 1: 写 dispatch 钩子测试**

`src/ring.rs` tests 加：
```rust
    #[test]
    fn left_right_helpers_move_focus() {
        let mut r = RingState::default_home();
        r.rotate_next(); r.rotate_next();        // → 2 (空调)
        assert_eq!(r.focused_segment().unwrap().label, "空调");
        r.rotate_prev();                          // → 1 (场景)
        assert_eq!(r.focused_segment().unwrap().label, "场景");
    }
```

- [ ] **Step 2: 跑测试确认通过**（逻辑已存在）

Run: `cargo test --lib ring:: 2>&1 | tail -10`
Expected: ok. 4 passed.

- [ ] **Step 3: main.rs 在手势里转环**

`src/main.rs` 的 `wire_gesture!` 区，对 `on_on_gesture_focus_left/right` 增加 radial 分支：当 `use_radial` 且 `state.mode` 为 Conjured，则 `state.ring.rotate_prev()/rotate_next()` 并 `state.on_input()`（重置 idle），随后 `v2_nav::push_to_ui` 推新 `ring-focused`。最简实现：在 left/right 两个回调里，dispatch 前判断：
```rust
    // 在 left 回调闭包内，取锁后：
    if USE_RADIAL && matches!(state.mode, v2_nav::Mode::Conjured{..}) {
        state.ring.rotate_prev();
        state.on_input();
        drop(state);
        if let Some(ui) = ui_weak.upgrade() { v2_nav::push_to_ui(&ui, &nav.lock().unwrap()); }
        return;
    }
```
right 回调同理用 `rotate_next()`。`USE_RADIAL` 用 const 或 `std::env::var("AR_RADIAL").as_deref()!=Ok("0")` 默认开。

- [ ] **Step 4: 上板构建 + 手动验证旋转**

Run: `D:/anaconda3/python.exe E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_smart_home_a7z.py deploy`
Expected: 服务起。用 `GESTURE_AUTO_DEMO=1`（drop-in 临时加，或键盘）触发 Right，多张截图应见焦点 cyan 高亮在六段间移动、中心核换名。

- [ ] **Step 5: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/src/ring.rs a7z_ar/smart_home_slint_a7z/src/main.rs
git commit -m "feat(a7z-home): Left/Right rotate ring focus in Conjured (radial)"
```

### Task 7: Q弹辉光跟随 + 一次性转场（视觉，上板迭代）

**Files:**
- Modify: `ui/components/radial-ring.slint`

- [ ] **Step 1: 给辉光与中心核加 Q弹 animate**

`glow` 的 x/y 加弹性过渡（跟随 focused 平滑移动，不瞬移）：
```slint
        animate x, y { duration: 420ms; easing: cubic-bezier(0.34, 1.56, 0.64, 1); }
```
中心核数值 Text 加换段回弹（缩放/透明），用 `states` + `animate`，或对 opacity：
```slint
        // 中心核 VerticalLayout 上
        opacity: 1.0;
        animate opacity { duration: 220ms; easing: ease-out; }
```

- [ ] **Step 2: 唤出绽放一次性转场**

`RadialRing` 根 `Rectangle` 加 states，基于 `shown`：
```slint
    states [
        up when root.shown : { opacity: 1.0; }
        down when !root.shown : { opacity: 0.0; }
    ]
    transitions [
        in up : { animate opacity { duration: 400ms; easing: cubic-bezier(0.2,0.9,0.25,1); } }
    ]
    opacity: 0.0;
```
（缩放绽放可加 `property <float> s` 驱动子层 scale；Slint 1.8 无直接根 scale，用子容器 `Rectangle { ... }` 的 width/height 或 `Flickable`/transform 视编译情况，build 迭代。）

- [ ] **Step 3: 上板构建 + 截屏/录屏验证 Q弹**

Run: `D:/anaconda3/python.exe E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_smart_home_a7z.py deploy`
Expected: 唤出时环带过冲绽放；连续 Right 时辉光 Q弹平移到下一段（不瞬移）。静止后无持续重绘（对照 [[a7z-ui-cpu-spin]] 探针 `a7z_perf_probe.py` 应仍 idle）。

- [ ] **Step 4: 提交**

```bash
git add a7z_ar/smart_home_slint_a7z/ui/components/radial-ring.slint
git commit -m "feat(a7z-home): Q-elastic glow-follow + one-shot conjure transition"
```

---

## 自检对照 spec

- spec §6 一级环（6 完整词段 + 中心核）→ Task 1/4/5 ✓
- spec §5 四角 → 复用现有 `AmbientCorners`（Task 5 保留）✓
- spec §10 极简发光 + 一次性 Q弹转场 + 低 GPU（静止 0 重绘）→ Task 4/7 ✓
- spec §9 手势：本计划只接键盘 Left/Right/Select/Summon（已存在）；**手套桥见后续 Plan C** ✓（不在本计划）
- spec §7 控制原型、§8 房间/数据 → **后续里程碑/计划**，本计划是可见骨架切片 ✓

## 后续（独立计划）

- **Plan A**：修 winit 空转（[[a7z-ui-cpu-spin]]）——切直出 KMS / 定位 Poll。
- **Plan B 续**：里程碑 3 控制原型(连续表盘/列表子环/多参数卫星/预设色板)；里程碑 4 房间环+数据卡+总览板。
- **Plan C**：`ar-ble-hub` 手套桥（`input.rs` UinputSink/socket + glove 帧→动作映射 + HAPTIC 回写），接到本 UI 的 gesture 入口。
