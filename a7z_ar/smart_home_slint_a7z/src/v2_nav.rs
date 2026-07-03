//! v2 Navigation state + tile model construction + gesture dispatch.
//!
//! This module owns the new "Big Picture v2" runtime state. It does
//! NOT replace the existing apply_state() flow in main.rs (which
//! still hydrates rooms / scenes / sensors / activities / etc. from
//! the Pi5 backend). Instead, it consumes that same `State` snapshot
//! to derive the flat `DeviceTileData` model used by the v2 grid.
//!
//! Lifecycle:
//!   1. Rust receives a `models::State` (HTTP /api/state or WS).
//!   2. apply_state() in main.rs populates v1 properties as before.
//!   3. apply_state() also calls `v2_nav::rebuild_tiles(...)` which
//!      produces the v2 tile list + page-count + clamped focus.
//!   4. Keyboard/mock gestures arrive via the AppScaffold callbacks
//!      and are dispatched through `dispatch_gesture`, mutating the
//!      shared `NavState`.

use crate::models;
use crate::ring::{Dev, HomeOverview, RingState, RoomNode};
use slint::{Color, ComponentHandle, Model, ModelRc, SharedString, VecModel, Weak};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

// Re-export the generated Slint types so callers can use `v2_nav::DeviceTileData`.
pub use crate::DeviceTileData;
pub use crate::RingSegmentData;
pub use crate::AppWindow;

// Per spec §2.1
pub const COLS: usize = 4;
pub const ROWS: usize = 3;
pub const PER_PAGE: usize = COLS * ROWS;

/// 2-context nav state. Mirrors §6.1 of the spec.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NavContext {
    TileGrid = 0,
    Detail = 1,
}

/// Phase G — Option C ambient/conjured mode.
///
/// In `Ambient`, the AppScaffold renders only the four corner pills
/// over a pure-transparent canvas (AR pass-through).
/// In `Conjured`, the dark-glass tile grid + scrim + hint bar fade in
/// over the corner pills. The user's last interaction at `last_input`
/// is consulted by `tick()` to auto-revert back to ambient after the
/// idle threshold elapses (default 5s per spec §C.4).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Mode {
    Ambient,
    Conjured { last_input: Instant },
}

impl Mode {
    pub fn as_i32(self) -> i32 {
        match self {
            Mode::Ambient => 0,
            Mode::Conjured { .. } => 1,
        }
    }
}

/// What kind of detail page to push for a given tile.
/// Mirrors §1.4.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TileKind {
    Device,
    Scene,
    Security,
    Energy,
    Music,
    Automations,
    Activity,
    Sensor,
    Family,
}

impl TileKind {
    pub fn as_str(self) -> &'static str {
        match self {
            TileKind::Device => "device",
            TileKind::Scene => "scene",
            TileKind::Security => "security",
            TileKind::Energy => "energy",
            TileKind::Music => "music",
            TileKind::Automations => "automations",
            TileKind::Activity => "activity",
            TileKind::Sensor => "sensor",
            TileKind::Family => "family",
        }
    }

    pub fn type_chip_label(self) -> &'static str {
        match self {
            TileKind::Device => "灯光",
            TileKind::Scene => "场景",
            TileKind::Security => "安防",
            TileKind::Energy => "能耗",
            TileKind::Music => "音乐",
            TileKind::Automations => "自动化",
            TileKind::Activity => "活动",
            TileKind::Sensor => "传感器",
            TileKind::Family => "家庭",
        }
    }
}

/// One row in the cached tile model. Persisted across gestures so the
/// Rust state machine can answer "what tile did the user select?"
/// without re-walking the Slint VecModel.
#[derive(Debug, Clone)]
pub struct TileEntry {
    pub kind: TileKind,
    pub device_id: String,    // empty for special-only tiles
    pub name: String,
    pub icon_glyph: String,   // already a SharedString-compatible UTF-8 glyph
    pub state_text: String,
    pub value_text: String,
    pub room_hint: String,
    pub is_on: bool,
    pub is_unreachable: bool,
    pub is_loading: bool,
    pub is_scene: bool,
    pub is_special: bool,
    pub is_wide: bool,
    pub type_chip: String,
}

/// Full v2 state — held in an Arc<Mutex<>> by main.rs so gesture
/// callbacks can mutate it without per-callback Arc juggling.
pub struct NavState {
    pub context: NavContext,
    pub current_page: u32,
    pub focused_index_in_page: u32,
    pub total_pages: u32,
    pub saved_page: u32,
    pub saved_index: u32,
    pub detail_focused_control: u32,
    pub detail_control_count: u32,
    pub detail_controls_focused: bool,
    pub input_locked: bool,
    pub tiles: Vec<TileEntry>,
    /// Phase G — ambient/conjured mode.
    pub mode: Mode,
    /// Radial-ring state (Conjured home mode) — rooms → devices → adjust.
    pub ring: RingState,
    /// A device command the ring produced this dispatch (toggle / set-value),
    /// drained by the gesture handler and sent to the backend. None most ticks.
    pub ring_cmd: Option<crate::ring::RingCmd>,
    /// 上一次 Back(拳) 的时刻 —— 800ms 内双拳 = 任意层直接收环(逃生门)。
    pub last_back: Option<Instant>,
    /// 显式收环后的 Summon 抑制窗 —— 防止松拳/张手立刻把环重新唤出。
    pub summon_suppress_until: Option<Instant>,
    /// 历史 Summon 次数(新手图例只在前几次显示)。
    pub summon_count: u32,
    /// 新手图例显示到此时刻(任何后续手势立即清除)。
    pub legend_until: Option<Instant>,
}

impl Default for NavState {
    fn default() -> Self {
        Self {
            context: NavContext::TileGrid,
            current_page: 0,
            focused_index_in_page: 0,
            total_pages: 1,
            saved_page: 0,
            saved_index: 0,
            detail_focused_control: 0,
            detail_control_count: 1,
            detail_controls_focused: false,
            input_locked: false,
            tiles: Vec::new(),
            mode: Mode::Ambient,
            ring: RingState::default_home(),
            ring_cmd: None,
            last_back: None,
            summon_suppress_until: None,
            summon_count: 0,
            legend_until: None,
        }
    }
}

impl NavState {
    /// Phase G — bump the last-input timestamp inside Conjured mode so
    /// the idle countdown restarts. No-op in Ambient mode (the only
    /// way to enter Conjured is via Summon, which sets it directly).
    pub fn on_input(&mut self) {
        if let Mode::Conjured { ref mut last_input } = self.mode {
            *last_input = Instant::now();
        }
    }

    /// Phase G — promote ambient → conjured (or refresh the idle timer
    /// when already conjured). Returns true if the mode actually changed.
    pub fn summon(&mut self) -> bool {
        let was_ambient = matches!(self.mode, Mode::Ambient);
        self.mode = Mode::Conjured { last_input: Instant::now() };
        if was_ambient {
            // 新手图例:前 3 次唤出各显示几秒手势词汇(首个有效手势清除)。
            self.summon_count = self.summon_count.saturating_add(1);
            if self.summon_count <= 3 {
                self.legend_until = Some(Instant::now() + Duration::from_secs(4));
            }
        }
        was_ambient
    }

    /// Phase G — periodic tick from the Slint UI timer (200ms cadence).
    /// Returns true if the mode just dropped to Ambient (caller pushes
    /// updated mode + opacity into Slint properties). Detail context
    /// never auto-dismisses — the user is actively in a detail page.
    pub fn tick(&mut self, idle_threshold_secs: u64) -> bool {
        if self.context != NavContext::TileGrid {
            // Reset the idle timer while in Detail so popping back to
            // the conjured grid still gives a fresh full window.
            if let Mode::Conjured { ref mut last_input } = self.mode {
                *last_input = Instant::now();
            }
            return false;
        }
        if let Mode::Conjured { last_input } = self.mode {
            if last_input.elapsed().as_secs() >= idle_threshold_secs {
                // 超时收起打断 Adjust 编辑时,值随之丢失——留一条 10s 通知,
                // 下次唤出环还能看到,绝不静默丢值。
                if self.ring.adjust_dirty() {
                    self.ring.notice = Some(crate::ring::Notice {
                        kind: 1,
                        text: "编辑已中断 · 未保存".to_string(),
                        until: Instant::now() + Duration::from_secs(10),
                    });
                }
                self.ring.reset(); // next summon starts at the rooms level
                self.mode = Mode::Ambient;
                return true;
            }
        }
        false
    }

    /// Phase G — remaining-fraction (0..1) of the idle window for the
    /// shrinking countdown bar. Returns 1.0 when ambient (bar hidden).
    pub fn idle_progress(&self, idle_threshold_secs: u64) -> f32 {
        match self.mode {
            Mode::Ambient => 1.0,
            Mode::Conjured { last_input } => {
                let elapsed = last_input.elapsed().as_secs_f32();
                let total = idle_threshold_secs as f32;
                (1.0 - (elapsed / total)).clamp(0.0, 1.0)
            }
        }
    }

    /// How many tiles live on `current_page` (last page may be short).
    pub fn items_on_current_page(&self) -> usize {
        let total = self.tiles.len();
        let start = (self.current_page as usize) * PER_PAGE;
        total.saturating_sub(start).min(PER_PAGE)
    }

    /// Absolute tile index for the currently focused slot, if any.
    pub fn focused_absolute(&self) -> Option<usize> {
        let on_page = self.items_on_current_page();
        if on_page == 0 {
            return None;
        }
        let idx = (self.focused_index_in_page as usize).min(on_page - 1);
        Some((self.current_page as usize) * PER_PAGE + idx)
    }

    pub fn focused_entry(&self) -> Option<&TileEntry> {
        self.focused_absolute().and_then(|i| self.tiles.get(i))
    }
}

/// Recompute total-pages + clamp focused-index after the tile vec changes.
fn relayout(state: &mut NavState) {
    let total = state.tiles.len();
    state.total_pages = (((total + PER_PAGE - 1) / PER_PAGE).max(1)) as u32;
    if state.current_page >= state.total_pages {
        state.current_page = state.total_pages - 1;
    }
    let on_page = state.items_on_current_page();
    if on_page == 0 {
        state.focused_index_in_page = 0;
    } else if state.focused_index_in_page as usize >= on_page {
        state.focused_index_in_page = (on_page - 1) as u32;
    }
}

/// Convert a `TileEntry` vec into the Slint `DeviceTileData` model with
/// page/col/row assigned per spec §4.1.
pub fn build_slint_model(entries: &[TileEntry]) -> Vec<DeviceTileData> {
    let mut out: Vec<DeviceTileData> = Vec::with_capacity(entries.len());
    let mut grid_cursor: Vec<(u32, u32, u32)> = Vec::new(); // (page, col, row) per entry
    let mut col = 0u32;
    let mut row = 0u32;
    let mut page = 0u32;
    for e in entries {
        // 2-wide tile would need col+1 ≤ COLS-1. If we'd overflow, push
        // to next row (and wrap page if needed).
        let span: u32 = if e.is_wide { 2 } else { 1 };
        if col + span > COLS as u32 {
            col = 0;
            row += 1;
            if row >= ROWS as u32 {
                row = 0;
                page += 1;
            }
        }
        grid_cursor.push((page, col, row));
        col += span;
        if col >= COLS as u32 {
            col = 0;
            row += 1;
            if row >= ROWS as u32 {
                row = 0;
                page += 1;
            }
        }
    }
    for (i, e) in entries.iter().enumerate() {
        let (p, gc, gr) = grid_cursor[i];
        out.push(DeviceTileData {
            name: SharedString::from(e.name.as_str()),
            icon: SharedString::from(e.icon_glyph.as_str()),
            type_chip: SharedString::from(e.type_chip.as_str()),
            state_text: SharedString::from(e.state_text.as_str()),
            value_text: SharedString::from(e.value_text.as_str()),
            room_hint: SharedString::from(e.room_hint.as_str()),
            is_on: e.is_on,
            is_unreachable: e.is_unreachable,
            is_loading: e.is_loading,
            is_appearing: false,
            is_removing: false,
            is_scene: e.is_scene,
            is_special: e.is_special,
            tile_kind: SharedString::from(e.kind.as_str()),
            is_wide: e.is_wide,
            grid_col: gc as i32,
            grid_row: gr as i32,
            page_index: p as i32,
            device_id: SharedString::from(e.device_id.as_str()),
        });
    }
    out
}

/// Build the tile entries from a backend `State` snapshot.
///
/// Order (per §1.2):
///   1. Device tiles (sorted by room then by on-first)
///   2. Scene tiles
///   3. Special: 安防 / 能耗 / 音乐 / 自动化 / 活动 / 家庭
///   4. 传感器 (2-wide) — always last
pub fn build_tiles_from_state(
    s: &models::State,
    ec_has_data: bool,
    asr_text: &str,
    music_title: &str,
) -> Vec<TileEntry> {
    let mut out: Vec<TileEntry> = Vec::new();

    // 1. Device tiles.
    for room in &s.rooms {
        let mut devs: Vec<&models::Device> = room.devices.iter().collect();
        devs.sort_by(|a, b| b.on.cmp(&a.on));
        for d in devs {
            let icon = crate::glyph_str(crate::dev_icon(&d.r#type, &d.id));
            let on_text = if d.on { "已开启" } else { "已关闭" };
            let val = d.value_label.clone().unwrap_or_default();
            let value_text = if !val.is_empty() {
                val
            } else if d.value > 0.0 && !d.unit.is_empty() {
                format!("{}{}", d.value.round() as i64, d.unit)
            } else {
                String::new()
            };
            out.push(TileEntry {
                kind: TileKind::Device,
                device_id: d.id.clone(),
                name: d.name.clone(),
                icon_glyph: icon,
                state_text: on_text.to_string(),
                value_text,
                room_hint: room.name.clone(),
                is_on: d.on,
                is_unreachable: false,
                is_loading: false,
                is_scene: false,
                is_special: false,
                is_wide: false,
                type_chip: device_type_label(&d.r#type).to_string(),
            });
        }
    }

    // v3 simplification (per "用老的设计风格 + 简化 + 商业化中控参考"):
    // first screen is devices-only. Scenes, security, energy, music,
    // automations, activity, family, sensor all moved out of the grid;
    // their state surfaces in StatusBar chrome or via the device-detail
    // page's quick-actions. The TileKind variants are kept in the enum
    // so the dynamic protocol consumer + Slint string mapping still
    // compile without a sweeping refactor.
    let _ = ec_has_data;
    let _ = asr_text;
    let _ = music_title;

    out
}

/// Infer dial adjustability + range from the backend device. The backend gives
/// a value + unit but no min/max; %-valued (lights/curtains) and °-valued (AC)
/// devices get a dial, everything else is an on/off toggle.
fn dev_from_device(d: &models::Device) -> Dev {
    let unit = d.unit.clone();
    let (adjustable, min, max, step) = if unit == "°" || d.r#type == "ac" || d.r#type == "aircon" {
        (true, 16, 30, 1)
    } else if unit == "%" {
        let step = if d.r#type == "curtain" || d.r#type == "blind" { 10 } else { 5 };
        (true, 0, 100, step)
    } else {
        (false, 0, 0, 0)
    };
    let value = if adjustable {
        (d.value.round() as i32).clamp(min, max)
    } else {
        0
    };
    Dev {
        id: d.id.clone(),
        name: d.name.clone(),
        on: d.on,
        value,
        unit,
        adjustable,
        min,
        max,
        step,
        kind: d.r#type.clone(),
    }
}

/// Map a backend State snapshot into the ring's rooms + whole-home overview.
pub fn build_ring_from_state(s: &models::State) -> (Vec<RoomNode>, HomeOverview) {
    let temp_of = |room_id: &str| -> Option<f32> {
        s.telemetry
            .rooms
            .iter()
            .find(|t| t.room_id == room_id)
            .map(|t| t.temperature as f32)
    };

    let mut rooms: Vec<RoomNode> = Vec::new();
    let mut total_devices = 0usize;
    let mut total_on = 0usize;
    for r in &s.rooms {
        let devices: Vec<Dev> = r.devices.iter().map(dev_from_device).collect();
        if devices.is_empty() {
            // 空房间(如米家 0 设备)不上环:空段 Select 是静默 no-op,在拇指
            // 传感器时好时坏的背景下会被误读为"手套又坏了"——最伤信任的死键。
            continue;
        }
        total_devices += devices.len();
        total_on += devices.iter().filter(|d| d.on).count();
        rooms.push(RoomNode {
            id: r.id.clone(),
            name: r.name.clone(),
            temp: temp_of(&r.id),
            devices,
        });
    }

    let security = match s.security_mode.as_deref() {
        Some("disarm") | Some("disarmed") | Some("off") => "撤防",
        Some("home") => "在家",
        Some("away") => "离家",
        Some("sleep") => "睡眠",
        _ => "",
    }
    .to_string();
    let energy = s
        .cost
        .as_ref()
        .map(|c| format!("今日 {:.1} 度", c.today_kwh))
        .unwrap_or_default();
    let present = s.family.iter().filter(|m| m.present).count();
    let presence = if present > 0 {
        format!("在家 {} 人", present)
    } else {
        String::new()
    };

    (
        rooms,
        HomeOverview {
            total_devices,
            total_on,
            security,
            energy,
            presence,
        },
    )
}

/// Rebuild the ring from a fresh backend State (focus + drill level preserved).
pub fn rebuild_ring(state: &mut NavState, s: &models::State) {
    let (rooms, overview) = build_ring_from_state(s);
    state.ring.rebuild(rooms, overview);
}

/// Replace the tile list with a fresh set (e.g. from inventory/state).
/// Triggers a relayout (recompute pages + clamp focus).
pub fn replace_tiles(state: &mut NavState, tiles: Vec<TileEntry>) {
    state.tiles = tiles;
    relayout(state);
}

/// Apply a `device_changed` mutation in-place if the tile exists.
pub fn mutate_device(state: &mut NavState, device_id: &str, on: bool, value: f64, value_label: &str) {
    if let Some(t) = state.tiles.iter_mut().find(|t| t.device_id == device_id && t.kind == TileKind::Device) {
        t.is_on = on;
        if !value_label.is_empty() {
            t.value_text = value_label.to_string();
        } else if value > 0.0 {
            t.value_text = format!("{}", value.round() as i64);
        }
        t.state_text = if on { "已开启" } else { "已关闭" }.to_string();
    }
}

/// Apply a `device_added` event.
pub fn add_device(state: &mut NavState, entry: TileEntry) {
    // Append device tiles before the first non-device tile (keeps grouping).
    let insert_at = state
        .tiles
        .iter()
        .position(|t| t.kind != TileKind::Device)
        .unwrap_or(state.tiles.len());
    state.tiles.insert(insert_at, entry);
    relayout(state);
}

/// Apply a `device_removed` event. Applies §2.3 focus-collapse rule.
pub fn remove_device(state: &mut NavState, device_id: &str) {
    let prev_focus_abs = state.focused_absolute().unwrap_or(0);
    if let Some(i) = state.tiles.iter().position(|t| t.device_id == device_id && t.kind == TileKind::Device) {
        state.tiles.remove(i);
    }
    let new_total = state.tiles.len();
    if new_total == 0 {
        state.current_page = 0;
        state.focused_index_in_page = 0;
        state.total_pages = 1;
        return;
    }
    // Recompute paging.
    relayout(state);
    // Collapse focus rule: min(F, newN - 1).
    let new_focus_abs = prev_focus_abs.min(new_total - 1);
    state.current_page = (new_focus_abs / PER_PAGE) as u32;
    state.focused_index_in_page = (new_focus_abs % PER_PAGE) as u32;
}

/// Dispatch a gesture event. Returns true if the UI should be re-pushed
/// to Slint (focus/page/context changed).
///
/// Phase G — every gesture (except the dedicated `Summon`) also calls
/// `on_input()` so the idle countdown restarts. In Ambient mode any
/// directional key implicitly summons the grid (per spec §C.4), so we
/// promote to Conjured before the usual focus logic runs.
pub fn dispatch(state: &mut NavState, g: crate::gesture_source::Gesture) -> bool {
    use crate::gesture_source::Gesture as G;
    if state.input_locked {
        return false;
    }
    // 手势层诊断钩子(RUST_LOG=debug 可见)——排查"环被谁唤出/谁在刷 idle"。
    tracing::debug!(gesture = ?g, mode = state.mode.as_i32(), "ring dispatch");
    // 显式收环(双拳)后的短抑制窗:松拳/张手的过渡姿态在 Ambient 下会被
    // 判成 Summon 或方向手势,不加窗则刚收起的环立刻被重新唤出。
    if matches!(state.mode, Mode::Ambient)
        && state
            .summon_suppress_until
            .map_or(false, |t| Instant::now() < t)
    {
        return false;
    }
    // Dedicated Summon (open hand) — always EXPAND / refresh the conjured ring,
    // never collapse. The natural "relax to an open hand" after a pinch/roll
    // would otherwise dismiss the ring; collapsing is via Back (fist) at the
    // rooms level instead.
    if let G::Summon = g {
        let _ = state.summon();
        return true;
    }
    // Any non-Summon gesture refreshes the idle timer when conjured,
    // or implicitly summons when ambient + TileGrid context.
    if matches!(state.mode, Mode::Ambient) && state.context == NavContext::TileGrid {
        let _ = state.summon();
    } else {
        state.on_input();
    }
    // ---- Radial home mode (Conjured): Left/Right rotate the wheel
    // focus instead of moving the hidden tile-grid focus. Placed here in
    // `dispatch` (not the main.rs keyboard closures) so BOTH inputs work:
    // the keyboard closures AND the GESTURE_AUTO_DEMO mock loop funnel
    // through dispatch(). `on_input()` above already reset idle; returning
    // true makes the caller re-push `ring-focused` to Slint. ----
    if radial_enabled() && matches!(state.mode, Mode::Conjured { .. }) {
        use crate::ring::{RingCmd, RingLevel};
        // 双拳逃生门:800ms 内两次 Back(拳) = 任意层直接收环。深层退出从
        // 最多 3 连拳变成双拳;失败方向安全(收环不下发任何设备命令)。
        if g == G::Back {
            let now = Instant::now();
            if state
                .last_back
                .map_or(false, |t| now.duration_since(t).as_millis() <= 800)
            {
                if state.ring.adjust_dirty() {
                    state.ring.notice = Some(crate::ring::Notice {
                        kind: 1,
                        text: "编辑已中断 · 未保存".to_string(),
                        until: now + Duration::from_secs(10),
                    });
                }
                state.ring.reset();
                state.mode = Mode::Ambient;
                state.summon_suppress_until = Some(now + Duration::from_millis(1000));
                state.last_back = None;
                return true;
            }
            state.last_back = Some(now);
        } else {
            state.last_back = None;
        }
        // 新手图例在首个有效环内手势后收起。
        state.legend_until = None;
        match state.ring.level {
            // ---- Rooms / Devices: rotate + drill (rooms → devices → adjust) ----
            RingLevel::Rooms | RingLevel::Devices => match g {
                G::Left => {
                    state.ring.rotate_prev();
                    return true;
                }
                G::Right => {
                    state.ring.rotate_next();
                    return true;
                }
                G::Select => {
                    // Rooms → drill into that room's devices. Devices →
                    // adjustable opens the value dial; on/off device toggles
                    // (emits a backend Toggle command the handler executes).
                    if let Some(cmd) = state.ring.select() {
                        state.ring_cmd = Some(cmd);
                    }
                    return true;
                }
                G::Back => {
                    // Devices → pop to rooms; Rooms → collapse to ambient.
                    if let Some(RingCmd::Collapse) = state.ring.back() {
                        state.mode = Mode::Ambient;
                    }
                    return true;
                }
                _ => {}
            },
            // ---- Adjust: step value / commit (set-value) / cancel ----
            // Up/Down mirror Right/Left: the dial reads as a vertical value
            // (a big number), so ↑/↓ are the instinctive step keys — they
            // were dead keys before 2026-07-03, which read as "adjust is
            // broken" on a keyboard.
            RingLevel::Adjust => match g {
                G::Left | G::Down => {
                    state.ring.adjust_step(-1);
                    return true;
                }
                G::Right | G::Up => {
                    state.ring.adjust_step(1);
                    return true;
                }
                G::Select => {
                    // Commit → emit SetValue command + write back locally.
                    if let Some(cmd) = state.ring.select() {
                        state.ring_cmd = Some(cmd);
                    }
                    return true;
                }
                G::Back => {
                    state.ring.back(); // cancel, no write-back
                    return true;
                }
                _ => {}
            },
        }
    }
    match (g, state.context) {
        // ---- TileGrid context ----
        (G::Right, NavContext::TileGrid) => {
            let on_page = state.items_on_current_page();
            if on_page == 0 {
                return false;
            }
            let mut idx = state.focused_index_in_page as usize;
            idx += 1;
            if idx >= on_page {
                // Try page-next
                if (state.current_page + 1) < state.total_pages {
                    state.current_page += 1;
                    state.focused_index_in_page = 0;
                } else {
                    state.focused_index_in_page = (on_page - 1) as u32;
                }
            } else {
                state.focused_index_in_page = idx as u32;
            }
            true
        }
        (G::Left, NavContext::TileGrid) => {
            let mut idx = state.focused_index_in_page as i32;
            idx -= 1;
            if idx < 0 {
                if state.current_page > 0 {
                    state.current_page -= 1;
                    let new_on_page = state.items_on_current_page();
                    state.focused_index_in_page = if new_on_page == 0 { 0 } else { (new_on_page - 1) as u32 };
                } else {
                    state.focused_index_in_page = 0;
                }
            } else {
                state.focused_index_in_page = idx as u32;
            }
            true
        }
        (G::Down, NavContext::TileGrid) => {
            let on_page = state.items_on_current_page();
            if on_page == 0 {
                return false;
            }
            let cur = state.focused_index_in_page as usize;
            let col = cur % COLS;
            let row = cur / COLS;
            if row + 1 < ROWS {
                let cand = (row + 1) * COLS + col;
                if cand < on_page {
                    state.focused_index_in_page = cand as u32;
                    return true;
                }
            }
            // Try wrap to next page, same col.
            if (state.current_page + 1) < state.total_pages {
                state.current_page += 1;
                let new_on_page = state.items_on_current_page();
                let cand = col.min(new_on_page.saturating_sub(1));
                state.focused_index_in_page = cand as u32;
                return true;
            }
            false
        }
        (G::Up, NavContext::TileGrid) => {
            let cur = state.focused_index_in_page as usize;
            let col = cur % COLS;
            let row = cur / COLS;
            if row > 0 {
                state.focused_index_in_page = ((row - 1) * COLS + col) as u32;
                return true;
            }
            // Wrap to prev page bottom row, same col.
            if state.current_page > 0 {
                state.current_page -= 1;
                let new_on_page = state.items_on_current_page();
                let target_row = (ROWS - 1).min(if new_on_page == 0 { 0 } else { (new_on_page - 1) / COLS });
                let cand = (target_row * COLS + col).min(new_on_page.saturating_sub(1));
                state.focused_index_in_page = cand as u32;
                return true;
            }
            false
        }
        (G::PageNext, NavContext::TileGrid) => {
            if (state.current_page + 1) < state.total_pages {
                state.current_page += 1;
                state.focused_index_in_page = 0;
                state.input_locked = true; // 550ms lock per §7.4
                return true;
            }
            false
        }
        (G::PagePrev, NavContext::TileGrid) => {
            if state.current_page > 0 {
                state.current_page -= 1;
                state.focused_index_in_page = 0;
                state.input_locked = true;
                return true;
            }
            false
        }
        (G::Select, NavContext::TileGrid) => {
            // Save focus, push detail context.
            state.saved_page = state.current_page;
            state.saved_index = state.focused_index_in_page;
            state.context = NavContext::Detail;
            state.detail_focused_control = 0;
            state.detail_controls_focused = false;
            state.input_locked = true; // 450ms lock per §7.4
            true
        }
        (G::Back, NavContext::TileGrid) => {
            // No-op at grid level per §6.2 (could trigger lock screen).
            false
        }

        // ---- Detail context ----
        (G::Up, NavContext::Detail) => {
            if state.detail_focused_control > 0 {
                state.detail_focused_control -= 1;
            }
            state.detail_controls_focused = true;
            true
        }
        (G::Down, NavContext::Detail) => {
            if state.detail_focused_control + 1 < state.detail_control_count {
                state.detail_focused_control += 1;
            }
            state.detail_controls_focused = true;
            true
        }
        (G::Left, NavContext::Detail) | (G::Right, NavContext::Detail) => {
            // Per-control semantics (slider − / +) handled by the caller
            // after observing the focused control. Here we just flag a
            // refresh so the caller can dispatch the value change.
            state.detail_controls_focused = true;
            true
        }
        (G::Select, NavContext::Detail) => {
            // Caller observes detail_focused_control and dispatches the
            // matching control-activated callback.
            true
        }
        (G::Back, NavContext::Detail) => {
            // Pop detail; restore saved focus.
            state.context = NavContext::TileGrid;
            state.current_page = state.saved_page;
            state.focused_index_in_page = state.saved_index;
            state.detail_controls_focused = false;
            state.input_locked = true; // 400ms lock per §7.4
            true
        }
        (G::PageNext, NavContext::Detail) | (G::PagePrev, NavContext::Detail) => {
            false // page flips meaningless in Detail context
        }
        // Phase G — Summon is handled by the early-return above; the
        // match has to be exhaustive over the Gesture enum but this
        // arm is statically unreachable.
        (G::Summon, _) => unreachable!("Summon handled before match"),
    }
}

/// Push the current NavState into the Slint properties on `ui`.
/// Called after every dispatch + after every tile model rebuild.
///
/// Phase G also propagates the ambient/conjured `mode` and the
/// idle-progress (1.0..0.0) so the bottom countdown bar shrinks in
/// real time. The idle threshold is hard-coded to 5s per spec C.4.
pub fn push_to_ui(ui: &AppWindow, state: &NavState) {
    ui.set_nav_context(state.context as i32);
    ui.set_current_page(state.current_page as i32);
    ui.set_page_count(state.total_pages as i32);
    ui.set_focused_index(state.focused_index_in_page as i32);
    ui.set_detail_focused_control(state.detail_focused_control as i32);
    ui.set_detail_controls_focused(state.detail_controls_focused);
    ui.set_mode(state.mode.as_i32());
    ui.set_idle_progress(state.idle_progress(IDLE_THRESHOLD_SECS));
    let focused_id = state
        .focused_entry()
        .map(|t| t.device_id.clone())
        .unwrap_or_default();
    ui.set_focused_device_id(SharedString::from(focused_id.as_str()));

    // Radial-ring (Conjured home mode) — rooms → devices → adjust.
    ui.set_ring_focused(state.ring.focused() as i32);
    let segs: Vec<RingSegmentData> = state
        .ring
        .ui_segments()
        .into_iter()
        .map(|(label, value, on)| RingSegmentData {
            label: SharedString::from(label.as_str()),
            value: SharedString::from(value.as_str()),
            is_on: on,
        })
        .collect();
    ui.set_ring_segments(ModelRc::new(VecModel::from(segs)));

    // ring_level: 0 ring-view (rooms/devices), 1 adjust dial. ring_depth:
    // 0 rooms, 1 devices. Center core shows breadcrumb + overview/summary.
    ui.set_ring_level(state.ring.level.ui_level());
    ui.set_ring_depth(state.ring.level.ui_depth());
    ui.set_ring_adjust_value(state.ring.adjust_value);
    ui.set_ring_adjust_unit(SharedString::from(state.ring.focused_unit()));
    ui.set_ring_adjust_fraction(state.ring.adjust_fraction());
    ui.set_ring_title(SharedString::from(state.ring.center_title().as_str()));
    ui.set_ring_center1(SharedString::from(state.ring.center_line1().as_str()));
    ui.set_ring_center2(SharedString::from(state.ring.center_line2().as_str()));

    // 离线/未保存 状态行 — 读 gateway-online(避开被 apply_state 盖回的 online)。
    let st = status_line(state, ui.get_gateway_online());
    ui.set_ring_status_kind(st.kind);
    ui.set_ring_status_text(SharedString::from(st.text.as_str()));
}

/// 状态行合成。单行资源的优先级仲裁(见 docs/ring-hci-roadmap 横切约定):
/// 离线警示(kind=1) > 瞬态通知(取消/中断) > 新手图例 > 层级默认提示。
pub fn status_line(state: &NavState, online: bool) -> crate::ring::RingStatus {
    let st = crate::ring::ring_status(online, state.ring.level);
    if st.kind == 1 {
        return st;
    }
    let now = Instant::now();
    if let Some(n) = state.ring.notice.as_ref().filter(|n| n.until > now) {
        return crate::ring::RingStatus { kind: n.kind, text: n.text.clone() };
    }
    if state.legend_until.map_or(false, |t| t > now) {
        return crate::ring::RingStatus {
            kind: 2,
            text: "捏=选 · 拳=退 · 转腕=换 · 双拳=收起".into(),
        };
    }
    st
}

/// Idle-window length per spec §C.4 — 5s after last interaction the
/// conjured grid auto-fades back to ambient.
pub const IDLE_THRESHOLD_SECS: u64 = 5;

/// The radial home wheel is the ONLY home-mode UI. The legacy tile-grid
/// system (scrim + grid + hint bar + detail slide-in) was removed from the
/// scaffold 2026-07-03; the old `AR_RADIAL=0` fallback is gone with it, so
/// the TileGrid/Detail gesture arms below are unreachable and kept only
/// until the next nav refactor sweeps them.
pub fn radial_enabled() -> bool {
    true
}

/// Push the current tile list into the Slint VecModel on `ui`.
pub fn push_tiles_to_ui(ui: &AppWindow, state: &NavState) {
    let model = build_slint_model(&state.tiles);
    ui.set_tiles(ModelRc::new(VecModel::from(model)));
}

/// Schedule an input-lock release on the UI thread.
pub fn schedule_unlock(state_arc: Arc<Mutex<NavState>>, duration: Duration) {
    let s2 = state_arc.clone();
    slint::Timer::single_shot(duration, move || {
        if let Ok(mut s) = s2.lock() {
            s.input_locked = false;
        }
    });
}

/// When user presses Select on a tile, populate the detail-* properties
/// before flipping nav-context. Called by the gesture handler in main.rs.
pub fn populate_detail_for_focused(ui: &AppWindow, state: &NavState) {
    let Some(entry) = state.focused_entry() else { return; };
    ui.set_detail_device_id(SharedString::from(entry.device_id.as_str()));
    ui.set_detail_device_name(SharedString::from(entry.name.as_str()));
    ui.set_detail_device_icon(SharedString::from(entry.icon_glyph.as_str()));
    ui.set_detail_type_label(SharedString::from(entry.type_chip.as_str()));
    ui.set_detail_room_name(SharedString::from(entry.room_hint.as_str()));
    ui.set_detail_is_on(entry.is_on);
    ui.set_detail_tile_kind(SharedString::from(entry.kind.as_str()));

    // For device tiles, read value/range from the cached state via the
    // legacy device-dialog-* properties Rust already populated.
    if matches!(entry.kind, TileKind::Device) {
        ui.set_detail_value(ui.get_device_dialog_value());
        ui.set_detail_value_label(ui.get_device_dialog_value_label());
        ui.set_detail_value_unit(ui.get_device_dialog_value_unit());
        ui.set_detail_has_range(ui.get_device_dialog_has_range());
    } else {
        ui.set_detail_value(0.0);
        ui.set_detail_has_range(false);
    }
}

// ---------- helpers reused from main.rs ----------
fn device_type_label(ty: &str) -> &'static str {
    match ty {
        "light" | "lamp" => "灯光",
        "ac" | "aircon" => "空调",
        "tv" => "电视",
        "curtain" | "blind" => "窗帘",
        "robot" => "扫地机",
        "humi" | "humidifier" => "加湿器",
        "fan" => "油烟机",
        "water" => "净水器",
        "speaker" | "music" => "音箱",
        "lock" | "door" => "门锁",
        "camera" => "摄像头",
        "plug" | "outlet" => "插座",
        _ => "设备",
    }
}

#[allow(dead_code)]
fn debug_color() -> Color {
    Color::from_rgb_u8(0, 122, 255)
}
