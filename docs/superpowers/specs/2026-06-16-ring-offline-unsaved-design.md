# 设计稿 — 径向环 离线/未保存 状态行 (P1.4)

> 日期 2026-06-16 · 分支 `darken_neko` · 仅前端 `smart_home_slint_a7z`
> 来源:`a7z_ar/docs/HANDOFF-2026-06-16-glove-ring.md` §8 P1
> 约束:**不碰网关 QSM368zp / 192.168.3.200**;不碰状态机钻取逻辑、下发链路、spec 既定布局。

## 1. 问题

网关离线时,环里提交开关/调值会:
1. `ring.select()` 立即**本地乐观改值**(`ring.rs`)。
2. `RingCmd` → 执行器 `api.toggle_device/set_device_value`,**失败只 `tracing::warn`,UI 零反馈**(`main.rs:1429-1438`)。
3. 轮询 `fetch_state()` 失败 → `set_online(false)` + 回灌 `last_state.json` 缓存 → `rebuild_ring()` 用缓存值**盖回乐观写回**(主灯 75%→又变 90%)。

用户看到值"跳回去"却不知为何。**修复:在环中心核底部加一行状态字,直白告知"网关离线·命令未确认"/"未保存"。**

## 2. 架构上下文 + 信号选取(踩坑记录)

标准前后端分离:前端 = A7Z 板上 Slint 客户端,后端 = 网关 FastAPI :8765(唯一真相源)。
唯一耦合 = `api.rs` 的 REST+WS。poll 路径已有 `set_online(pi5_ok)`(`main.rs:2452`),语义 = 后端可达。

**坑(实现前核对发现)**:`apply_state()` 结尾**无条件** `ui.set_online(true)`(`main.rs:652`),而 poll 路径顺序是
`set_online(pi5_ok)`(2452)→ `apply_state`(2495)→ 即每次轮询后 `online` 都被强制改回 `true`,**离线也是 true**。
故 `online` 不可直接复用。且 `online` 喂着 AmbientCorners 的 wifi 角标(`main.slint:415` `wifi-online: root.online`),
改它会动既有 UI 行为(违"不 freelance UI")。

**决策:新增专用 `gateway-online: bool` 属性**,poll 路径喂 `pi5_ok`,push_to_ui 读它。零触碰 `online`/wifi 角标语义,
**零新管线**(不加 mpsc 回传),纯 UI 改动,爆炸半径最小。

## 3. 状态模型(纯逻辑,可单测)

新增 `ring.rs`:

```rust
pub enum RingStatusKind { None = 0, Warn = 1, Info = 2 }
pub struct RingStatus { pub kind: i32, pub text: String }

/// 离线/未保存 状态行。online 来自 ui.get_online();level 来自 ring。
pub fn ring_status(online: bool, level: RingLevel) -> RingStatus
```

四态:

| 条件 | kind | 文案 | 颜色 |
|---|---|---|---|
| 离线 + Rooms/Devices | 1 Warn | `⚠ 网关离线 · 命令未确认` | 琥珀 |
| 离线 + Adjust | 1 Warn | `未保存 · ⚠ 离线不会确认` | 琥珀 |
| 在线 + Adjust | 2 Info | `未保存 · Enter 保存` | cyan dim |
| 在线 + Rooms/Devices | 0 None | `""`(隐藏) | — |

设计理由:Adjust 表盘**永远**有"未保存"提示(独立于 online,可单独验证);离线再叠加警告。

## 4. 组件改动

### 4.1 `ui/theme.slint`
补一个琥珀实色 token(对齐已有 `warm #FF9500` / `ar-glass-warn rgba(255,176,32,.5)` 警示色家族):
```
out property <color> ar-ring-warn: #FFB020;
```

### 4.2 `ui/components/radial-ring.slint`
- 加 2 个 in-property:`status-text: string` + `status-kind: int`(0 隐藏/1 警示/2 提示)。
- 中心核**下方**加一个独立 `status` Text(`status-kind != 0` 才显;**不**随 `adjusting` 透明度切换,故环视图/表盘两态都在)。
  - 位置:`y ≈ cy + 110px`(核底下、不压大数值/中心两行)。
  - 颜色:`status-kind == 1 ? Theme.ar-ring-warn : Theme.ar-ring-dim`。
  - 字号 16,`font-weight: 500`,居中,静止零重绘(符合 spec §10 低 GPU)。

### 4.3 `ui/components/app-scaffold.slint`
加 `ring-status-text` / `ring-status-kind` 两个 in-property,像其它 `ring-*` 一样透传给 `RadialRing`。

### 4.4 `ui/main.slint`(AppWindow)
加 `in property <bool> gateway-online: false;`(**不**接 AmbientCorners,纯给环用)。

### 4.5 `src/v2_nav.rs::push_to_ui`
读 `ui.get_gateway_online()` + `state.ring.level` → 调 `ring::ring_status()` → `ui.set_ring_status_text/kind(...)`。

### 4.6 `src/main.rs`(poll 路径,1 行)
在 `set_online(pi5_ok)`(`main.rs:2452`)旁加 `ui.set_gateway_online(pi5_ok);`。
> `rebuild_v2_tiles`(`main.rs:662`)末尾**已** `push_to_ui`(`:699`),poll 路径(`:2505`)会调它 → 状态行随轮询自动刷新,**无需补 push**。✅
> **不改** `apply_state` 的 `set_online(true)`(留着,避免动 wifi 角标)。

## 5. 数据流

```
poll fetch_state() 失败 ──► set_gateway_online(false) ──┐
gesture dispatch ───────────────────────────────────────┤
                                                         ▼
                       push_to_ui(ui, state):
                         online = ui.get_gateway_online()   // 不被 apply_state 盖回
                         st = ring_status(online, ring.level)
                         ui.set_ring_status_kind(st.kind)
                         ui.set_ring_status_text(st.text)
                                                         ▼
              app-scaffold (透传) ──► radial-ring status Text(kind!=0 显)
```

## 6. 测试 / 验证

- **单测**(`ring.rs`,板上 `cargo test`):`ring_status()` 4 态各一,断言 kind + text。
- **构建**:板上 debug(`push_smart_home_a7z.py` 同步源码 → cargo build)。
- **视觉验证**(`_ring_capture.py`):
  - 网关**当前关着** → 离线警示行(Rooms/Devices)+ Adjust 琥珀"未保存"行,**立等可拍**。
  - 在线 cyan "未保存·Enter 保存" 变体:等网关开机再补拍(不阻塞本次)。
- 重启:`sudo systemctl restart smart-home`。

## 7. 不做(YAGNI / 范围外)

- 不做真·逐命令 ACK 回传(用户已选复用 online 标志)。
- 不碰网关 QSM368zp。
- 不动钻取状态机 / 下发链路 / 既定布局。
- 不补在线态截图(等硬件)。

## 8. 改动面汇总

| 文件 | 改动 |
|---|---|
| `src/ring.rs` | +`RingStatus`/`ring_status()` + 4 单测 |
| `ui/theme.slint` | +`ar-ring-warn` 色 |
| `ui/components/radial-ring.slint` | +2 prop(status-text/kind) +1 status Text |
| `ui/components/app-scaffold.slint` | +2 prop 透传 |
| `ui/main.slint` | +`gateway-online` prop + 透传 ring-status-* 给 AppScaffold |
| `src/v2_nav.rs` | `push_to_ui` 读 `get_gateway_online()` 算状态并 set |
| `src/main.rs` | poll 路径 +1 行 `set_gateway_online(pi5_ok)` |
