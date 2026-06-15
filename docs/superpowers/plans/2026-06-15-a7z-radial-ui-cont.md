# A7Z 全息环 · 二级控制 + 房间/数据（Plan B 续）

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development / executing-plans. Checkbox steps.

**Goal:** 在已落地的全息环（M1+M2）上加二级控制（spec §7 四原型）和房间/数据（§8）。本续作分里程碑；**M3a = 钻取导航栈 + 连续值表盘（Adjust）**为可构建可验证的第一片。

**Architecture:** 扩展 `ring.rs`/`v2_nav.rs`：环状态从单层加一个**层级栈**（Ring → Adjust / SubRing / Detail）。键盘/手套经现有 FocusScope→dispatch 驱动；Slint 侧 `radial-ring.slint` 按层级渲染不同视图。沿用极简发光 + 一次性转场 + 静止 0 重绘。

**已就绪上下文（M1+M2）:** `ring.rs` `RingState{segments,focused}` + rotate；`v2_nav::dispatch` 在 Conjured+radial 下 Left/Right 转环（M2）；`radial-ring.slint` 渲染环 + 中心核 + Q弹辉光；属性 `ring-segments`/`ring-focused`/`use-radial`。先读这三处确认现状（尤其 dispatch 里 Select 在 radial 下当前行为）。

---

## M3a · 钻取栈 + 连续值表盘（Adjust）

**交互（键盘/sim 可测；手套 GRAB→roll→RELEASE 后续映射到同路径）:**
环上转到可调段（灯光/空调/窗帘）→ **Select(Enter)** 进入 Adjust：环淡出、变成一圈数值表盘，中心大数值；**Left/Right** 减/加值（步进，带上下限）；**Select** 提交并回环；**Back(Esc)** 取消回环。不可调段（场景/门锁/影音）Select 维持现状（toggle 或 no-op）。

### Task 1: 环层级 + 段可调性（ring.rs，TDD）
**Files:** Modify `a7z_ar/smart_home_slint_a7z/src/ring.rs`
- [ ] `RingSegment` 加 `adjustable: bool` 与 `unit: String`（"%"/"°"），`min/max/step:i32`。`default_home()`：灯光(可调,%,0..100,5)、空调(可调,°,16..30,1)、窗帘(可调,%,0..100,10)、场景/门锁/影音(不可调)。
- [ ] 加 `RingLevel { Ring, Adjust }` 字段 `level` + `adjust_value:i32`。方法：`enter_adjust()`（若 focused 段可调：level=Adjust，adjust_value=解析当前 value 数字）、`adjust_step(delta:i32)`（clamp min..max）、`commit_adjust()`（把 value 写回 focused 段的 value 文本 + level=Ring）、`cancel_adjust()`（level=Ring 不改值）。
- [ ] 单测：enter 仅对可调段生效；step clamp 到 min/max；commit 写回文本；cancel 不改。`cargo test ring::` 板上绿。commit。

### Task 2: dispatch 接线（v2_nav.rs）
**Files:** Modify `src/v2_nav.rs`（radial 分支）、确认 `push_to_ui` 推新属性
- [ ] 在 Conjured+radial 的手势处理里按 `ring.level` 分流：
  - `Ring` 级：Left/Right=旋转（M2 已有）；**Select**=若 focused 可调则 `enter_adjust()`，否则原行为；Back=收回/退级。
  - `Adjust` 级：Left=`adjust_step(-step)`，Right=`adjust_step(+step)`，Select=`commit_adjust()`，Back=`cancel_adjust()`。每次 `on_input()` 重置 idle、返回 changed=true 重推。
- [ ] `push_to_ui` 增推：`ui.set_ring_level(...)`（0 Ring/1 Adjust）、`ui.set_ring_adjust_value(...)`、`ui.set_ring_adjust_unit(...)`。AppWindow + AppScaffold + RadialRing 加对应 in 属性（仿 M1 plumbing）。commit。

### Task 3: 表盘视图（radial-ring.slint）
**Files:** Modify `ui/components/radial-ring.slint`
- [ ] 加 `level:int`/`adjust-value:int`/`adjust-unit:string` in 属性。`level==1`(Adjust) 时：环的 6 段 + 辉光淡出（opacity 低），显示一圈进度弧（用 Slint `Path` 画弧，或一圈 Rectangle 近似；弧长 = (value-min)/(max-min)），中心大数值 `{adjust-value}{unit}`，cyan。`level==0` 维持 M2 环。转场用一次性 animate（opacity），静止不动。
- [ ] 板上 `cargo build --profile release-dev` + 部署 + 验证：sim/键盘 summon→转到灯光→Select→出表盘→Right 几次看数值升（80→85→90…）→Select 提交→回环看灯光 value 变。截图 `screenshots/adjust-a.png`(表盘) /`-b.png`(提交后)。commit。

> Slint 弧：1.8 无原生圆弧 stroke，可用 `Path { commands: "M.. A.." }` 或多段 Rectangle 旋转近似；按编译器调。够用即可，重点是数值随键变化。

---

## M3b/3c/3d（后续，outlined）
- **3b 列表子环**：分类段(灯光)Select→钻入子环(客厅灯/卧室灯/…)，层级栈加 SubRing；选具体设备→toggle 或进 Adjust。
- **3c 多参数卫星**：空调进 Detail：中心温度表盘 + 卫星模式段(制冷/制热/…)。
- **3d 预设色板**：灯光颜色子环 6 色板。

## M4 房间/数据（后续，outlined，spec §8）
- 4a 房间环：环加「更多」段→Select→房间环（客厅/主卧/…），中心实时显示该房间数据（需网关 snapshot 的 per-room 聚合）。
- 4b 设备状态卡：POINT（手套）/ 长按 → 展开 StatusCard。
- 4c 全屋总览板：StatusBoard 只读看板。

## 自检对照 spec
- §7 原型1 连续表盘 → M3a ✓；原型2/3/4 → M3b/c/d
- §8 房间/数据 → M4
- §9 手势：M3a 用键盘 Left/Right/Select/Back；手套 GRAB→Adjust 的键映射归 Plan C2
