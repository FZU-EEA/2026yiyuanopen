//! Smart Home — Slint port entry point.
//!
//! Rust (tokio) <→ Slint UI bridge. WebSocket listens for backend
//! pushes; REST POSTs drive state mutations from UI callbacks.

// Crate-level `dead_code` allow. rustc 1.95.0 hits an ICE in
// `rustc_passes::dead::check_mod_deathness` (a slice-index panic while
// rendering the unused-field diagnostic) for `models` / `xiaomi`.
// Setting the lint to `allow` crate-wide stops the pass from building
// that diagnostic and sidesteps the compiler bug. Several decoded-but-
// unsurfaced protocol fields (Scene.color, Cost.rate_yuan_per_kwh,
// Automation.action_scene_id, LampState.wifi/mqtt) are kept for wire
// completeness, so an allow is harmless here.
//
// AUDIT NOTE (kept intentionally): this is a *workaround*, not a
// permanent silencing. When the toolchain is bumped past the fixed
// rustc, this attribute should be removed (or narrowed to the specific
// `models` / `xiaomi` modules with per-field `#[allow]`s) so genuine
// dead code is surfaced again. The desktop build still needs it today.
#![allow(dead_code)]

mod api;
mod bluetooth;
mod camera;
mod icons;
mod models;
mod mqtt;
mod wifi;
mod xiaomi;

use api::Api;
use icons::{
    activity_icon_name, automation_icon_name, device_type_to_icon_name, icon_char,
    motion_kind_icon_name, room_icon_name, scene_icon_name, weather_icon_for,
};
use models::State;
use slint::{Color, ComponentHandle, Model, ModelRc, SharedString, VecModel, Weak};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tokio::sync::mpsc;

slint::include_modules!();

// Development-only fallback endpoints. Production / on-board builds
// MUST override these via the `BACKEND_URL` / `SENSOR_URL` env vars
// (see `main()`); the literals here only exist so a desktop dev build
// starts without extra setup. If the host is unreachable the WS / HTTP
// loops just retry with backoff and the UI shows "离线" — harmless.
// Do NOT bake a real deployment address here.
const DEFAULT_BACKEND: &str = "http://192.168.6.187:8765";
const DEFAULT_SENSOR: &str = "http://106.126.2.127:5000"; // cloud upload_server

/// Convert a Material Icon char into a SharedString for Slint.
fn glyph(c: char) -> SharedString {
    let mut buf = [0u8; 4];
    SharedString::from(c.encode_utf8(&mut buf) as &str)
}

/// Material Icon glyph char for a device type + id. Mirrors Flutter
/// _DeviceIcon._iconFor (main.dart ~line 1802). Special-cased ids
/// (kettle/heater/pendant) fall back to the generic lightbulb.
fn dev_icon(ty: &str, id: &str) -> char {
    let suffix = id.split('.').next_back().unwrap_or("");
    match ty {
        "light" | "lamp" => icon_char("lightbulb_outline"),
        "ac" | "aircon" => icon_char("ac_unit"),
        "fan" => icon_char("air"),
        "curtain" | "blind" => icon_char("blinds"),
        "tv" => icon_char("tv"),
        "speaker" | "music" => icon_char("speaker"),
        "lock" | "door" => icon_char("lock_outline"),
        "camera" => icon_char("videocam_outlined"),
        "plug" | "outlet" => icon_char("bolt_outlined"),
        "robot" => icon_char("smart_toy_outlined"),
        "humi" | "humidifier" => icon_char("water_drop_outlined"),
        "water" => icon_char("opacity"),
        _ => match suffix {
            "kettle" | "heater" => icon_char("lightbulb_outline"),
            "pendant" | "bedside" | "desklamp" | "main_light" | "ambient" => {
                icon_char("lightbulb_outline")
            }
            _ => icon_char(device_type_to_icon_name(ty)),
        },
    }
}

fn room_icon(id: &str) -> char {
    icon_char(room_icon_name(id))
}

fn scene_icon(id: &str) -> char {
    icon_char(scene_icon_name(id))
}

/// Sidebar scene tile dot color. Mirrors Flutter Scene.color (pass
/// through from backend); fallback palette keyed by scene id when
/// unset so the dot is always visible.
fn scene_dot_color(id: &str) -> Color {
    match id {
        "home" => Color::from_rgb_u8(52, 199, 89),      // green
        "away" => Color::from_rgb_u8(255, 149, 0),      // warm
        "night" | "sleep" => Color::from_rgb_u8(175, 82, 222), // purple
        "morning" => Color::from_rgb_u8(247, 200, 114), // gold
        "movie" | "theater" => Color::from_rgb_u8(91, 141, 239), // accent
        "work" => Color::from_rgb_u8(0, 122, 255),
        _ => Color::from_rgb_u8(142, 142, 147),
    }
}

/// Material Icon glyph for a backend ActivityEntry.icon string.
/// Mirror of Flutter _NotificationBanner._iconFor().
fn activity_icon(icon: &str) -> char {
    icon_char(activity_icon_name(icon))
}

/// Category color: device=warm, scene=accent, automation=purple,
/// system=teal. Mirror of Flutter _NotificationBanner._categoryColor().
fn category_color(category: &str) -> Color {
    match category {
        "scene" => Color::from_rgb_u8(91, 141, 239),       // accent
        "automation" => Color::from_rgb_u8(191, 90, 242),  // purple
        "device" => Color::from_rgb_u8(255, 184, 69),      // warm
        _ => Color::from_rgb_u8(52, 199, 230),             // teal (system/other)
    }
}

/// Material Icon char for a motion-event kind.
fn motion_kind_icon(kind: &str) -> char {
    icon_char(motion_kind_icon_name(kind))
}

/// Material Icon char for an Automation.icon string.
fn automation_icon(kind: &str) -> char {
    icon_char(automation_icon_name(kind))
}

/// Seconds-since-epoch timestamp -> human relative time in Chinese.
/// Mirror of Flutter ActivityEntry.relativeTime().
fn relative_time(entry_ts: f64) -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(entry_ts);
    let diff = (now - entry_ts).max(0.0);
    if diff < 30.0 {
        "刚刚".into()
    } else if diff < 60.0 {
        format!("{} 秒前", diff as i64)
    } else if diff < 3600.0 {
        format!("{} 分钟前", (diff / 60.0) as i64)
    } else if diff < 86400.0 {
        format!("{} 小时前", (diff / 3600.0) as i64)
    } else if diff < 86400.0 * 7.0 {
        format!("{} 天前", (diff / 86400.0) as i64)
    } else {
        // Fall back to MM-DD in UTC+8.
        let local = (entry_ts as i64) + 8 * 3600;
        let days = local / 86400;
        let (_, m, d) = ymd_from_days(days);
        format!("{:02}-{:02}", m, d)
    }
}

/// Map a device type to the Chinese label shown in the detail dialog.
/// Mirror of Flutter _DeviceDetailDialog._deviceTypeLabel().
fn device_type_label(ty: &str) -> &'static str {
    match ty {
        "light" | "lamp" => "灯",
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

/// Devices with a continuous value where the detail dialog should show a slider
/// (brightness 0..100, temp 16..30, volume 0..100). Mirrors Flutter Device.hasRange.
fn device_has_range(ty: &str) -> bool {
    matches!(
        ty,
        "light" | "lamp" | "speaker" | "music" | "ac" | "aircon" | "curtain" | "blind" | "fan"
    )
}

/// Value label shown above the slider — mirrors Flutter Device.valueLabel.
fn device_value_label_ui(ty: &str) -> &'static str {
    match ty {
        "light" | "lamp" => "亮度",
        "speaker" | "music" => "音量",
        "ac" | "aircon" => "温度",
        "curtain" | "blind" => "开合度",
        "fan" => "风速",
        _ => "",
    }
}

/// Look up a device by id across all rooms; returns (device_name, room_name).
/// Falls back to the raw id + empty room name when no match.
fn resolve_device_room(ui: &AppWindow, device_id: &str) -> (String, String) {
    let rooms = ui.get_rooms();
    for i in 0..rooms.row_count() {
        if let Some(room) = rooms.row_data(i) {
            let devs = room.devices.clone();
            for j in 0..devs.row_count() {
                if let Some(d) = devs.row_data(j) {
                    if d.id.as_str() == device_id {
                        return (d.name.to_string(), room.name.to_string());
                    }
                }
            }
        }
    }
    (device_id.to_string(), String::new())
}

/// Mirror of seed.scene_actions() on the Python backend. Used by the
/// scene detail dialog. Keep in sync when scenes change server-side.
fn scene_actions_for(scene_id: &str) -> Vec<(&'static str, &'static str)> {
    // Tuples: (device_id, action_summary).
    match scene_id {
        "home" => vec![
            ("living.main_light", "开启 · 设为 90"),
            ("living.ambient", "开启 · 设为 60"),
            ("living.ac", "开启 · 设为 24"),
            ("living.curtain", "开启 · 设为 100"),
            ("living.tv", "关闭"),
            ("bedroom.bedside", "关闭"),
        ],
        "away" => vec![
            ("living.main_light", "关闭"),
            ("living.ambient", "关闭"),
            ("living.ac", "关闭"),
            ("living.tv", "关闭"),
            ("living.curtain", "关闭 · 设为 0"),
            ("bedroom.ceiling", "关闭"),
            ("bedroom.bedside", "关闭"),
            ("bedroom.ac", "关闭"),
            ("kitchen.pendant", "关闭"),
            ("study.desklamp", "关闭"),
            ("study.ac", "关闭"),
        ],
        "sleep" => vec![
            ("living.main_light", "关闭"),
            ("living.ambient", "关闭"),
            ("living.tv", "关闭"),
            ("bedroom.ceiling", "关闭"),
            ("bedroom.bedside", "开启 · 设为 15"),
            ("bedroom.ac", "开启 · 设为 26"),
            ("bedroom.humidifier", "开启 · 设为 60"),
        ],
        "theater" | "movie" => vec![
            ("living.main_light", "开启 · 设为 20"),
            ("living.ambient", "开启 · 设为 40"),
            ("living.tv", "开启 · 设为 65"),
            ("living.curtain", "开启 · 设为 0"),
        ],
        _ => vec![],
    }
}

fn dev_value_label(d: &models::Device) -> String {
    match &d.value_label {
        Some(label) if !label.is_empty() && d.value > 0.0 => {
            format!("{} · {}{}", label, d.value.round() as i64, d.unit)
        }
        Some(label) if !label.is_empty() => label.clone(),
        _ => {
            if d.on {
                "已开启".to_string()
            } else {
                "关闭".to_string()
            }
        }
    }
}

fn argb_to_color(argb: u64) -> Color {
    let a = ((argb >> 24) & 0xff) as u8;
    let r = ((argb >> 16) & 0xff) as u8;
    let g = ((argb >> 8) & 0xff) as u8;
    let b = (argb & 0xff) as u8;
    Color::from_argb_u8(a, r, g, b)
}

thread_local! {
    /// Banner auto-hide timer. Lives on the UI thread (slint::Timer is
    /// !Send), created lazily on first use.
    static BANNER_TIMER: std::cell::RefCell<slint::Timer> =
        std::cell::RefCell::new(slint::Timer::default());
}

/// Lifecycle handle for a single MJPEG streaming task.
///
/// DUPLICATE-TASK FIX
/// ------------------
/// Each MJPEG entry point (camera dialog, security-tab embedded view,
/// doorbell overlay) used to `spawn` a fresh `run_mjpeg*` task every
/// time it was triggered, without ensuring the previous task had
/// stopped. Re-opening the dialog, or flipping in/out of the security
/// tab quickly, stacked multiple tasks all decoding JPEGs and racing
/// to write the same Slint image property.
///
/// `MjpegTask` owns the task's `cancel` flag AND its `JoinHandle`.
/// `restart()` (a) sets the old cancel flag, (b) `abort()`s the old
/// `JoinHandle`, then (c) installs a fresh flag + handle for the new
/// task — guaranteeing at most one live task per stream slot. The
/// abort is clean because `run_mjpeg*` is fully cancel-safe (every
/// read is bounded by a short timeout — see `camera.rs`).
struct MjpegTask {
    cancel: Arc<AtomicBool>,
    handle: Option<tokio::task::JoinHandle<()>>,
}

impl MjpegTask {
    /// A stopped slot: no task running, cancel flag pre-set so any
    /// `cancel.load()` reads as "cancelled/idle".
    fn idle() -> Self {
        Self {
            cancel: Arc::new(AtomicBool::new(true)),
            handle: None,
        }
    }

    /// Stop whatever task this slot was running (cancel flag + abort)
    /// and start a fresh one via `spawn_fn`, which receives the new
    /// cancel flag and must return the spawned `JoinHandle`.
    fn restart<F>(&mut self, spawn_fn: F)
    where
        F: FnOnce(Arc<AtomicBool>) -> tokio::task::JoinHandle<()>,
    {
        // Stop the previous task: flag it, then abort the handle so it
        // is reaped even if it is mid-await.
        self.cancel.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() {
            h.abort();
        }
        // Fresh flag for the new task so the just-cancelled one cannot
        // be un-cancelled by a later `store(false)`.
        let cancel = Arc::new(AtomicBool::new(false));
        let handle = spawn_fn(cancel.clone());
        self.cancel = cancel;
        self.handle = Some(handle);
    }

    /// Stop the running task (cancel flag + abort) without starting a
    /// new one.
    fn stop(&mut self) {
        self.cancel.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() {
            h.abort();
        }
    }
}

/// Populate `current-room-name`, `current-on-count`, `current-total-count`,
/// `current-devices` from the given state snapshot and active-room id.
/// Factored out so the `room-selected` callback can re-derive the device
/// list instantly (without waiting for the next WS-triggered fetch).
fn update_current_room_ui(ui: &AppWindow, s: &State, active_id: &str) {
    if let Some(room) = s.rooms.iter().find(|r| r.id == active_id) {
        ui.set_current_room_name(SharedString::from(room.name.as_str()));
        ui.set_current_on_count(room.devices.iter().filter(|d| d.on).count() as i32);
        ui.set_current_total_count(room.devices.len() as i32);
        let devs: Vec<DeviceData> = room
            .devices
            .iter()
            .map(|d| DeviceData {
                id: SharedString::from(d.id.as_str()),
                name: SharedString::from(d.name.as_str()),
                icon: glyph(dev_icon(&d.r#type, &d.id)),
                is_on: d.on,
                value: d.value as f32,
                unit: SharedString::from(d.unit.as_str()),
                value_label: SharedString::from(dev_value_label(d)),
                type_key: SharedString::from(d.r#type.as_str()),
            })
            .collect();
        ui.set_current_devices(ModelRc::new(VecModel::from(devs)));
    }
}

fn apply_state(
    ui: &AppWindow,
    s: &State,
    last_activity_id: &Mutex<i64>,
    last_doorbell_id: &Mutex<i64>,
    on_new_doorbell: &dyn Fn(&models::MotionEvent),
) {
    // ---- rooms ----
    let rooms_model: Vec<RoomData> = s
        .rooms
        .iter()
        .map(|r| {
            let devs: Vec<DeviceData> = r
                .devices
                .iter()
                .map(|d| DeviceData {
                    id: SharedString::from(d.id.as_str()),
                    name: SharedString::from(d.name.as_str()),
                    icon: glyph(dev_icon(&d.r#type, &d.id)),
                    is_on: d.on,
                    value: d.value as f32,
                    unit: SharedString::from(d.unit.as_str()),
                    value_label: SharedString::from(dev_value_label(d)),
                    type_key: SharedString::from(d.r#type.as_str()),
                })
                .collect();
            RoomData {
                id: SharedString::from(r.id.as_str()),
                name: SharedString::from(r.name.as_str()),
                icon: glyph(room_icon(&r.id)),
                on_count: r.devices.iter().filter(|d| d.on).count() as i32,
                total_count: r.devices.len() as i32,
                devices: ModelRc::new(VecModel::from(devs)),
            }
        })
        .collect();
    ui.set_rooms(ModelRc::new(VecModel::from(rooms_model)));

    // ---- scenes ----
    let scenes: Vec<SceneData> = s
        .scenes
        .iter()
        .map(|sc| SceneData {
            id: SharedString::from(sc.id.as_str()),
            name: SharedString::from(sc.name.as_str()),
            icon: glyph(scene_icon(&sc.id)),
            dot_color: scene_dot_color(&sc.id),
            active: sc.active,
        })
        .collect();
    ui.set_scenes(ModelRc::new(VecModel::from(scenes)));

    // ---- sensors (aggregate across rooms) ----
    let per_room: Vec<&models::RoomTelemetry> = s.telemetry.rooms.iter().collect();
    let n = per_room.len().max(1) as f64;
    ui.set_sensors(SensorData {
        temperature: (per_room.iter().map(|r| r.temperature).sum::<f64>() / n) as f32,
        humidity: (per_room.iter().map(|r| r.humidity).sum::<f64>() / n) as f32,
        power_w: per_room.iter().map(|r| r.power_w).sum::<f64>() as f32,
        comfort: (per_room.iter().map(|r| r.comfort_score).sum::<f64>() / n) as f32,
    });

    // ---- Active room + current devices ----
    let active_id = if ui.get_active_room_id().is_empty() {
        s.rooms.first().map(|r| r.id.clone()).unwrap_or_default()
    } else {
        ui.get_active_room_id().to_string()
    };
    ui.set_active_room_id(SharedString::from(active_id.as_str()));
    update_current_room_ui(ui, s, &active_id);

    // ---- favorites ----
    let all_devs: Vec<&models::Device> =
        s.rooms.iter().flat_map(|r| r.devices.iter()).collect();
    let favs: Vec<FavoriteData> = s
        .favorites
        .iter()
        .take(6)
        .filter_map(|f| {
            let fid = f.device_id();
            all_devs.iter().find(|d| d.id == fid).map(|d| FavoriteData {
                device_id: SharedString::from(d.id.as_str()),
                name: SharedString::from(d.name.as_str()),
                icon: glyph(dev_icon(&d.r#type, &d.id)),
                value_text: SharedString::from(if d.on {
                    if d.value > 0.0 {
                        format!("已开启 · {}{}", d.value.round() as i64, d.unit)
                    } else {
                        "已开启".into()
                    }
                } else {
                    "关闭".into()
                }),
                is_on: d.on,
            })
        })
        .collect();
    ui.set_favorites(ModelRc::new(VecModel::from(favs)));

    // ---- family ----
    let family: Vec<FamilyMemberData> = s
        .family
        .iter()
        .map(|m| FamilyMemberData {
            id: SharedString::from(m.id.as_str()),
            name: SharedString::from(m.name.as_str()),
            initial: SharedString::from(m.name.chars().next().map(|c| c.to_string()).unwrap_or_default()),
            color: argb_to_color(m.avatar_color),
            present: m.present,
        })
        .collect();
    ui.set_family(ModelRc::new(VecModel::from(family)));

    // ---- music ----
    if let Some(np) = &s.now_playing {
        ui.set_music_title(SharedString::from(
            np.title.clone().unwrap_or_else(|| "—".into()).as_str(),
        ));
        ui.set_music_artist(SharedString::from(
            np.artist
                .clone()
                .or_else(|| np.album.clone())
                .unwrap_or_default()
                .as_str(),
        ));
        ui.set_music_playing(np.playing);
        let pct = if np.duration_s > 0.0 {
            (np.position_s / np.duration_s).clamp(0.0, 1.0) as f32
        } else {
            0.0
        };
        ui.set_music_progress(pct);
    }

    // ---- activities ----
    let activities: Vec<ActivityData> = s
        .recent_activity
        .iter()
        .map(|a| ActivityData {
            id: a.id as i32,
            title: SharedString::from(a.title.as_str()),
            subtitle: SharedString::from(a.subtitle.as_str()),
            relative_time: SharedString::from(relative_time(a.timestamp)),
            icon_emoji: glyph(activity_icon(&a.icon)),
            accent: category_color(&a.category),
        })
        .collect();
    ui.set_activities(ModelRc::new(VecModel::from(activities)));

    // ---- security mode + motion events (Batch 2) ----
    ui.set_security_mode(SharedString::from(
        s.security_mode.clone().unwrap_or_else(|| "disarm".into()).as_str(),
    ));
    let motion: Vec<MotionEventData> = s
        .recent_motion
        .iter()
        .map(|m| MotionEventData {
            id: m.id as i32,
            room: SharedString::from(m.room.as_str()),
            zone: SharedString::from(m.zone.as_str()),
            kind: SharedString::from(m.kind.as_str()),
            relative_time: SharedString::from(relative_time(m.timestamp)),
            icon_emoji: glyph(motion_kind_icon(&m.kind)),
        })
        .collect();
    ui.set_motion_events(ModelRc::new(VecModel::from(motion)));

    // ---- automations ----
    let automations: Vec<AutomationData> = s
        .automations
        .iter()
        .map(|a| AutomationData {
            id: SharedString::from(a.id.as_str()),
            name: SharedString::from(a.name.as_str()),
            description: SharedString::from(a.description.as_str()),
            trigger: SharedString::from(a.trigger.as_str()),
            icon_emoji: glyph(automation_icon(&a.icon)),
            enabled: a.enabled,
        })
        .collect();
    ui.set_automations(ModelRc::new(VecModel::from(automations)));

    // ---- banner: if first activity id changed, flash it for 4 s ----
    if let Some(first) = s.recent_activity.first() {
        let mut last = last_activity_id.lock().unwrap();
        if *last != 0 && *last != first.id {
            // New event. Populate banner fields + flip visible flag.
            ui.set_banner_title(SharedString::from(first.title.as_str()));
            ui.set_banner_subtitle(SharedString::from(first.subtitle.as_str()));
            ui.set_banner_icon_emoji(glyph(activity_icon(&first.icon)));
            ui.set_banner_accent(category_color(&first.category));
            ui.set_banner_visible(true);
            // Auto-hide after 4 s.
            let ui_weak = ui.as_weak();
            BANNER_TIMER.with(|t| {
                t.borrow().start(
                    slint::TimerMode::SingleShot,
                    Duration::from_secs(4),
                    move || {
                        if let Some(ui) = ui_weak.upgrade() {
                            ui.set_banner_visible(false);
                        }
                    },
                );
            });
        }
        *last = first.id;
    }

    // ---- Energy tab: hero strip + 24h curve + room bars + top5 ----
    let total_w: f64 = s.telemetry.rooms.iter().map(|r| r.power_w).sum();
    ui.set_energy_total_power(SharedString::from(format_watts(total_w)));
    if let Some(cost) = &s.cost {
        ui.set_energy_today_kwh(SharedString::from(format!("{:.2} kWh", cost.today_kwh)));
        ui.set_energy_today_yuan(SharedString::from(format!("¥{:.2}", cost.today_yuan)));
        ui.set_energy_today_co2(SharedString::from(format!("{:.2} kg", cost.co2_kg)));
    } else {
        ui.set_energy_today_kwh(SharedString::from("—"));
        ui.set_energy_today_yuan(SharedString::from("—"));
        ui.set_energy_today_co2(SharedString::from("—"));
    }

    // 24h curve: aggregate per-room power_w into a single time series.
    let curve = aggregate_curves(&s.time_series);
    let (cmds, max_v) = compute_power_curve_path(&curve);
    ui.set_power_curve_commands(SharedString::from(cmds));
    ui.set_power_curve_has_data(curve.len() >= 2);
    if curve.len() >= 2 {
        // Y-axis labels: 0 / max/2 / max (simple, matches the 3 grid lines).
        ui.set_power_curve_max_label(SharedString::from(format!("{}W", max_v.round() as i64)));
        ui.set_power_curve_mid_label(SharedString::from(format!(
            "{}W",
            (max_v / 2.0).round() as i64
        )));
        ui.set_power_curve_low_label(SharedString::from("0W"));
        // X labels from first / middle / last sample timestamp.
        let first_t = curve.first().map(|p| p.t).unwrap_or(0.0);
        let last_t = curve.last().map(|p| p.t).unwrap_or(0.0);
        let mid_t = (first_t + last_t) / 2.0;
        let fmt_hm = |ts: f64| -> String {
            if ts <= 0.0 {
                return String::from("—");
            }
            let secs = ts as i64 + 8 * 3600;
            let tod = secs.rem_euclid(86400);
            format!("{:02}:{:02}", tod / 3600, (tod % 3600) / 60)
        };
        ui.set_power_curve_x_first(SharedString::from(fmt_hm(first_t)));
        ui.set_power_curve_x_mid(SharedString::from(fmt_hm(mid_t)));
        ui.set_power_curve_x_last(SharedString::from(fmt_hm(last_t)));
    } else {
        ui.set_power_curve_max_label(SharedString::from(""));
        ui.set_power_curve_mid_label(SharedString::from(""));
        ui.set_power_curve_low_label(SharedString::from(""));
        ui.set_power_curve_x_first(SharedString::from(""));
        ui.set_power_curve_x_mid(SharedString::from(""));
        ui.set_power_curve_x_last(SharedString::from(""));
    }

    // Room breakdown bars: each room's current power / peak across rooms.
    let max_room_w = s
        .telemetry
        .rooms
        .iter()
        .map(|r| r.power_w)
        .fold(0.0_f64, f64::max)
        .max(1.0);
    let room_name_by_id: std::collections::HashMap<&str, &str> = s
        .rooms
        .iter()
        .map(|r| (r.id.as_str(), r.name.as_str()))
        .collect();
    let room_bars: Vec<RoomBarData> = s
        .telemetry
        .rooms
        .iter()
        .map(|r| RoomBarData {
            name: SharedString::from(
                room_name_by_id
                    .get(r.room_id.as_str())
                    .copied()
                    .unwrap_or(r.room_id.as_str()),
            ),
            power_text: SharedString::from(format_watts(r.power_w)),
            ratio: ((r.power_w / max_room_w) as f32).clamp(0.02, 1.0),
        })
        .collect();
    ui.set_room_bars(ModelRc::new(VecModel::from(room_bars)));

    // Top 5 device usage by on_seconds_today.
    let mut usage_rows: Vec<(&models::DeviceUsage, &models::Device)> = Vec::new();
    let all_devs: Vec<&models::Device> =
        s.rooms.iter().flat_map(|r| r.devices.iter()).collect();
    for u in &s.device_usage {
        if u.on_seconds_today <= 0.0 {
            continue;
        }
        if let Some(d) = all_devs.iter().find(|d| d.id == u.device_id) {
            usage_rows.push((u, d));
        }
    }
    usage_rows
        .sort_by(|a, b| b.0.on_seconds_today.partial_cmp(&a.0.on_seconds_today).unwrap_or(std::cmp::Ordering::Equal));
    let top_secs = usage_rows.first().map(|(u, _)| u.on_seconds_today).unwrap_or(1.0).max(1.0);
    let top_usage: Vec<DeviceUsageData> = usage_rows
        .into_iter()
        .take(5)
        .map(|(u, d)| DeviceUsageData {
            name: SharedString::from(d.name.as_str()),
            icon: glyph(dev_icon(&d.r#type, &d.id)),
            time_text: SharedString::from(format_on_time(u.on_seconds_today)),
            share: (u.on_seconds_today / top_secs) as f32,
        })
        .collect();
    ui.set_top_usage(ModelRc::new(VecModel::from(top_usage)));

    // ---- Doorbell trigger ----
    // Scan recent_motion for a new `doorbell` event we haven't seen.
    if let Some(db) = s
        .recent_motion
        .iter()
        .find(|m| m.kind == "doorbell")
    {
        let mut last = last_doorbell_id.lock().unwrap();
        if *last != 0 && *last != db.id {
            on_new_doorbell(db);
        }
        // Initialize on first state push so we don't fire for stale events.
        *last = db.id;
    }

    // ---- Lock screen hero aggregates + AQ advice bar ----
    update_lock_hero_and_aq(ui, s);

    ui.set_online(true);
}

fn ec_metrics_from_sensor(
    d: &serde_json::Value,
) -> Vec<EcMetric> {
    fn f(v: &serde_json::Value) -> Option<f64> {
        v.as_f64()
    }
    let lat = d.get("lat").and_then(f);
    let lon = d.get("lon").and_then(f);
    let alt = d.get("alt").and_then(f);
    let spd = d.get("spd").and_then(f);
    let temp = d.get("temp").and_then(f);
    let humi = d.get("humi").and_then(f);
    let ax = d.get("ax").and_then(f).unwrap_or(0.0);
    let ay = d.get("ay").and_then(f).unwrap_or(0.0);
    let az = d.get("az").and_then(f).unwrap_or(0.0);

    vec![
        EcMetric {
            label: SharedString::from("位置"),
            icon: glyph(icon_char("satellite_alt")),
            accent: Color::from_rgb_u8(50, 213, 131),
            value: SharedString::from(match (lat, lon) {
                (Some(la), Some(lo)) => format!("{:.5},{:.5}", la, lo),
                _ => "—".into(),
            }),
        },
        EcMetric {
            label: SharedString::from("海拔/速度"),
            icon: glyph(icon_char("eco_outlined")),
            accent: Color::from_rgb_u8(52, 199, 230),
            value: SharedString::from(format!(
                "{}m · {}km/h",
                alt.map(|v| format!("{:.0}", v)).unwrap_or_else(|| "—".into()),
                spd.map(|v| format!("{:.1}", v)).unwrap_or_else(|| "—".into())
            )),
        },
        EcMetric {
            label: SharedString::from("温湿度"),
            icon: glyph(icon_char("thermostat")),
            accent: Color::from_rgb_u8(255, 184, 70),
            value: SharedString::from(format!(
                "{}°C · {}%",
                temp.map(|v| format!("{:.1}", v)).unwrap_or_else(|| "—".into()),
                humi.map(|v| format!("{:.0}", v)).unwrap_or_else(|| "—".into())
            )),
        },
        EcMetric {
            label: SharedString::from("加速度"),
            icon: glyph(icon_char("directions_run")),
            accent: Color::from_rgb_u8(91, 141, 239),
            value: SharedString::from(format!("{:.1}/{:.1}/{:.1}", ax, ay, az)),
        },
    ]
}

/// Format a POSIX timestamp (seconds) as HH:MM:SS in UTC+8.
/// Used by the BLE message history row.
fn format_hms(ts: f64) -> String {
    if ts <= 0.0 {
        return String::new();
    }
    let secs = ts as i64 + 8 * 3600;
    let tod = secs.rem_euclid(86400);
    let hh = tod / 3600;
    let mm = (tod % 3600) / 60;
    let ss = tod % 60;
    format!("{:02}:{:02}:{:02}", hh, mm, ss)
}

// ---------------------------------------------------------------
// Batch 3 helpers (Energy tab + Lock screen + Doorbell)
// ---------------------------------------------------------------

/// Format watts as "320 W" (rounded).
fn format_watts(w: f64) -> String {
    format!("{} W", w.round() as i64)
}

/// Format a duration in seconds as "Xh Ym" or "Xm". Mirror of
/// Flutter DeviceUsageInfo.label.
fn format_on_time(secs: f64) -> String {
    let total_min = (secs / 60.0).round() as i64;
    if total_min < 60 {
        format!("{}m", total_min)
    } else {
        let h = total_min / 60;
        let m = total_min % 60;
        if m == 0 {
            format!("{}h", h)
        } else {
            format!("{}h {}m", h, m)
        }
    }
}

/// Sum parallel room power-curves by matching timestamps. Mirror of
/// Flutter _EnergyPage._aggregateCurves. Returns sorted by t.
fn aggregate_curves(series: &[models::RoomTimeSeries]) -> Vec<models::TimePoint> {
    use std::collections::BTreeMap;
    let mut acc: BTreeMap<i64, f64> = BTreeMap::new();
    for s in series {
        for p in &s.power_w {
            // Bucket by integer seconds so floats with tiny diffs match.
            let k = p.t.round() as i64;
            *acc.entry(k).or_insert(0.0) += p.v;
        }
    }
    acc.into_iter()
        .map(|(t, v)| models::TimePoint { t: t as f64, v })
        .collect()
}

/// Build an SVG path `d=` string for a series of samples, mapped into
/// a 600×180 local coordinate space with 44px left pad and 6px top /
/// 6px bottom padding (matching power-curve.slint).
/// Returns (commands, max_value) — commands is empty when the series
/// has fewer than 2 points.
fn compute_power_curve_path(points: &[models::TimePoint]) -> (String, f64) {
    if points.len() < 2 {
        return (String::new(), 0.0);
    }
    let left = 44.0_f64;
    let right = 596.0_f64;
    let top = 6.0_f64;
    let bottom = 174.0_f64;
    let width = right - left;
    let height = bottom - top;

    let t_min = points.first().map(|p| p.t).unwrap_or(0.0);
    let t_max = points.last().map(|p| p.t).unwrap_or(1.0);
    let t_span = (t_max - t_min).max(1.0);

    let mut max_v = 0.0_f64;
    let mut min_v = f64::INFINITY;
    for p in points {
        if p.v > max_v { max_v = p.v; }
        if p.v < min_v { min_v = p.v; }
    }
    if !min_v.is_finite() { min_v = 0.0; }
    // Pad the range a touch so the line does not touch the edges.
    let span = (max_v - min_v).abs();
    let (mn, mx) = if span < 1e-3 {
        (min_v - 1.0, max_v + 1.0)
    } else {
        let pad = span * 0.15;
        (((min_v - pad).max(0.0)), max_v + pad)
    };
    let v_span = (mx - mn).max(1e-3);

    let mut cmds = String::with_capacity(points.len() * 16);
    for (i, p) in points.iter().enumerate() {
        let x = left + width * ((p.t - t_min) / t_span);
        let y = bottom - height * ((p.v - mn) / v_span);
        if i == 0 {
            cmds.push_str(&format!("M {:.1} {:.1}", x, y));
        } else {
            cmds.push_str(&format!(" L {:.1} {:.1}", x, y));
        }
    }
    (cmds, max_v)
}

/// Time-of-day ambient color for the lock screen. Single solid color
/// — intentionally avoids @linear-gradient which killed FPS last time.
#[allow(dead_code)]
fn time_of_day_color(hour: u32) -> Color {
    // Light ambient palette matching the Flutter pastel theme. All
    // colors remain light for AOD readability — no dark navy.
    match hour {
        0..=4   => Color::from_rgb_u8(200, 196, 216),   // late night lavender-gray
        5..=7   => Color::from_rgb_u8(245, 208, 184),   // dawn warm pink-cream
        8..=10  => Color::from_rgb_u8(232, 240, 248),   // morning sky tint
        11..=13 => Color::from_rgb_u8(217, 233, 244),   // midday light sky (bg3)
        14..=16 => Color::from_rgb_u8(232, 228, 242),   // afternoon lavender (bg2)
        17..=19 => Color::from_rgb_u8(245, 192, 176),   // sunset peach
        20..=21 => Color::from_rgb_u8(216, 210, 228),   // evening dim lavender
        _       => Color::from_rgb_u8(200, 196, 216),   // deep night lavender-gray
    }
}

fn current_hour() -> u32 {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    let local = secs + 8 * 3600; // UTC+8
    ((local % 86400) / 3600) as u32
}

fn greeting_for(hour: u32) -> &'static str {
    match hour {
        0..=5 => "夜深了",
        6..=10 => "早安",
        11..=13 => "午安",
        14..=17 => "下午好",
        18..=21 => "晚上好",
        _ => "夜深了",
    }
}

fn ymd_from_days(mut days: i64) -> (i64, u32, u32) {
    days += 719468;
    let era = if days >= 0 { days } else { days - 146096 } / 146097;
    let doe = (days - era * 146097) as u32;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    (y, m, d)
}

fn update_clock(ui: &AppWindow) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    let local = secs + 8 * 3600; // UTC+8
    let tod = local % 86400;
    let hh = tod / 3600;
    let mm = (tod % 3600) / 60;
    ui.set_clock_time(SharedString::from(format!("{:02}:{:02}", hh, mm)));
    ui.set_clock_hour(SharedString::from(format!("{:02}", hh)));
    ui.set_clock_minute(SharedString::from(format!("{:02}", mm)));
    let days_epoch = local / 86400;
    let wd = ((days_epoch + 4) % 7) as usize;
    let wk = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
    let (_, month, day) = ymd_from_days(days_epoch as i64);
    ui.set_clock_date(SharedString::from(format!("{}月{}日", month, day)));
    ui.set_weekday_label(SharedString::from(wk[wd]));
    ui.set_greeting(SharedString::from(format!(
        "{}，主人",
        greeting_for(hh as u32)
    )));
}

/// Three-stop ambient palette for the lock screen (bgTop / bgMid /
/// bgBot). Mirror of Flutter _ScreenSaverPalette.forHour.
/// Returned colors are solid — we compose them via three stacked
/// Rectangles in the Slint side (no gradient shader).
fn lock_palette_for(hour: u32) -> (Color, Color, Color, Color, Color, Color) {
    // (bg-top, bg-mid, bg-bot, glow-primary, accent-warm, accent-cool)
    let mk = |rgb: u32| -> Color {
        Color::from_rgb_u8((rgb >> 16) as u8, (rgb >> 8) as u8, rgb as u8)
    };
    match hour {
        5..=7 => (
            mk(0x1A1B3A), mk(0x3D2A4F), mk(0xB86A5C),
            mk(0xFFB088), mk(0xFFCBAA), mk(0xC4B4FF),
        ),
        8..=10 => (
            mk(0x3E7FBF), mk(0x5FA9D9), mk(0xB6E5F0),
            mk(0xFFF2CC), mk(0xFFD58A), mk(0xBFE6F9),
        ),
        11..=13 => (
            mk(0x1E63A8), mk(0x2A8FC8), mk(0x7CC5E7),
            mk(0xFFF9E1), mk(0xFFE08A), mk(0xB9E7FA),
        ),
        14..=16 => (
            mk(0x2E5287), mk(0x6B7FB8), mk(0xE0A07E),
            mk(0xFFCE8A), mk(0xFFD099), mk(0xC4D5FF),
        ),
        17..=19 => (
            mk(0x201435), mk(0x703060), mk(0xE26A4A),
            mk(0xFF9A4E), mk(0xFFB98A), mk(0xD09BE3),
        ),
        20..=21 => (
            mk(0x0B0D2A), mk(0x1E1747), mk(0x3D1F5A),
            mk(0x8A6BFF), mk(0xFFB85C), mk(0xBFA3FF),
        ),
        _ => (
            mk(0x030510), mk(0x0A0F24), mk(0x141A36),
            mk(0x5B67CC), mk(0xFFC27A), mk(0xA0B0FF),
        ),
    }
}

/// Apply the current-hour ambient palette to the UI's lock-screen
/// properties. Called from the 30s clock tick + startup.
fn update_lock_palette(ui: &AppWindow) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let hh = ((secs + 8 * 3600) / 3600 % 24) as u32;
    let (top, mid, bot, glow, warm, cool) = lock_palette_for(hh);
    ui.set_lock_bg_top(top);
    ui.set_lock_bg_mid(mid);
    ui.set_lock_bg_bot(bot);
    ui.set_lock_bg_color(mid);
    let _ = glow;
    ui.set_lock_accent_warm(warm);
    ui.set_lock_accent_cool(cool);
}

/// Populate lock-screen hero-pill aggregates (indoor avg temp / total
/// power / active device count / indoor PM2.5) + the AQ advice bar.
/// Mirrors the Flutter _ScreenSaver aggregate loop.
fn update_lock_hero_and_aq(ui: &AppWindow, s: &State) {
    // Indoor averages over rooms.
    let n = s.telemetry.rooms.len().max(1) as f64;
    let temp_avg = s.telemetry.rooms.iter().map(|r| r.temperature).sum::<f64>() / n;
    let power_sum = s.telemetry.rooms.iter().map(|r| r.power_w).sum::<f64>();
    let avg_humi = s.telemetry.rooms.iter().map(|r| r.humidity).sum::<f64>() / n;
    let avg_comfort =
        s.telemetry.rooms.iter().map(|r| r.comfort_score).sum::<f64>() / n;
    let active_devices: i32 = s
        .rooms
        .iter()
        .flat_map(|r| r.devices.iter())
        .filter(|d| d.on)
        .count() as i32;
    // RoomTelemetry in this port has no pm25 field; fall back to "—".
    let pm_text = "—".to_string();

    ui.set_lock_avg_temp_text(SharedString::from(format!("{:.1}°", temp_avg)));
    ui.set_lock_power_text(SharedString::from(format!("{} W", power_sum.round() as i64)));
    ui.set_lock_active_devices_text(SharedString::from(format!("{}", active_devices)));
    ui.set_lock_pm25_text(SharedString::from(pm_text));

    // Briefing card — mirrors Flutter _BriefingCard.highlights.
    // Backend has no weather endpoint, so outdoor condition / rain
    // chance are omitted; we show indoor summary + comfort instead.
    let aq_label = if avg_humi < 40.0 {
        "空气干燥"
    } else if avg_humi > 70.0 {
        "空气偏湿"
    } else {
        "空气适宜"
    };
    let highlights = format!(
        "室内 {}°C  ·  {}  ·  {} 设备运行",
        (temp_avg as i64), aq_label, active_devices
    );
    ui.set_lock_briefing_highlights(SharedString::from(highlights));

    // Period label — Flutter _BriefingCard._periodLabel.
    let hh = current_hour();
    let period = match hh {
        0..=4 => "凌晨",
        5..=8 => "清晨",
        9..=11 => "上午",
        12..=13 => "正午",
        14..=17 => "下午",
        18..=21 => "傍晚",
        _ => "深夜",
    };
    ui.set_lock_period_label(SharedString::from(period));

    // ---- Weather Hero Card ----
    // When telemetry.weather is present, populate the formatted strings
    // + per-day forecast model. Otherwise flip `available: false` so
    // the card and its space collapse.
    if let Some(w) = s.telemetry.weather.as_ref() {
        ui.set_lock_weather_available(true);
        ui.set_lock_weather_condition(SharedString::from(w.condition.as_str()));
        ui.set_lock_weather_temp_text(SharedString::from(format!(
            "{}°",
            w.temperature.round() as i64
        )));
        ui.set_lock_weather_icon_char(glyph(weather_icon_for(&w.condition)));
        ui.set_lock_weather_humi_text(SharedString::from(format!(
            "湿度 {}%",
            w.humidity.round() as i64
        )));
        ui.set_lock_weather_aqi_text(SharedString::from(if w.aqi_label.is_empty() {
            format!("AQI {}", w.aqi)
        } else {
            format!("AQI {} {}", w.aqi, w.aqi_label)
        }));

        let days: Vec<WeatherDayData> = w
            .forecast
            .iter()
            .map(|d| WeatherDayData {
                label: SharedString::from(d.label.as_str()),
                high_text: SharedString::from(format!("{}°", d.high.round() as i64)),
                low_text: SharedString::from(format!("{}°", d.low.round() as i64)),
                icon_char: glyph(weather_icon_for(&d.condition)),
                pop: d.pop as i32,
            })
            .collect();
        ui.set_lock_weather_forecast(ModelRc::new(VecModel::from(days)));
    } else {
        ui.set_lock_weather_available(false);
        ui.set_lock_weather_forecast(ModelRc::new(VecModel::from(Vec::<WeatherDayData>::new())));
    }

    // hour-night flag drives the constellation dots.
    ui.set_lock_hour_night(hh >= 20 || hh < 5);

    // AQ advice bar — simple comfort heuristic using temperature /
    // humidity since pm2.5/co2/voc aren't exposed by the Python
    // backend's RoomTelemetry shape. Priority: high humidity > low
    // comfort score. Empty message hides the bar.

    if avg_humi >= 75.0 {
        ui.set_aq_icon_char(glyph(icon_char("water_drop_outlined")));
        ui.set_aq_message(SharedString::from(format!(
            "湿度 {:.0}% 偏高，建议开启除湿",
            avg_humi
        )));
        ui.set_aq_color(Color::from_rgb_u8(91, 141, 239));
    } else if avg_comfort > 0.0 && avg_comfort < 55.0 {
        ui.set_aq_icon_char(glyph(icon_char("air_outlined")));
        ui.set_aq_message(SharedString::from(format!(
            "舒适度 {:.0}/100，建议调节空调或通风",
            avg_comfort
        )));
        ui.set_aq_color(Color::from_rgb_u8(255, 140, 0));
    } else {
        ui.set_aq_icon_char(SharedString::from(""));
        ui.set_aq_message(SharedString::from(""));
    }
}

/// Populate the bottom-nav items model **once**, at startup.
///
/// IDEMPOTENCY / DUPLICATE-TAB FIX
/// ------------------------------
/// The 米家 (Xiaomi) tab is a *fixed* entry in this list, exactly like
/// every other tab. The earlier (lost) build appended a 米家 nav tab
/// from inside the Xiaomi `/devices` refresh path, so each poll added
/// another duplicate tab. The fix is structural: the tab is declared
/// here, once, and the poll loop (`spawn_xiaomi_poll`) ONLY updates the
/// `xiaomi-devices` model — it never touches `bottom-nav-items`. There
/// is therefore exactly one 米家 tab by construction, regardless of how
/// many times the device list refreshes.
///
/// TEAM 4 — MQTT TAB INTEGRATION POINT
/// ----------------------------------
/// Add the "MQTT" tab as one more fixed `BottomNavItem` in the vec
/// below, immediately AFTER the 米家 entry (marked with a comment).
/// Pick a distinct `id` (e.g. "mqtt"), give it a Material-Icon glyph,
/// add a matching `if (active-tab == "mqtt")` branch in ui/main.slint,
/// and drive its own model property — do NOT append it from any poll
/// loop. That keeps the MQTT tab idempotent for free, same as 米家.
fn init_bottom_nav(ui: &AppWindow) {
    let items: Vec<BottomNavItem> = vec![
        BottomNavItem {
            id: SharedString::from("home"),
            name: SharedString::from("首页"),
            icon_char: glyph(icon_char("home_outlined")),
        },
        BottomNavItem {
            id: SharedString::from("energy"),
            name: SharedString::from("能耗"),
            icon_char: glyph(icon_char("bolt_outlined")),
        },
        BottomNavItem {
            id: SharedString::from("automations"),
            name: SharedString::from("自动化"),
            icon_char: glyph(icon_char("smart_toy_outlined")),
        },
        BottomNavItem {
            id: SharedString::from("security"),
            name: SharedString::from("安防"),
            icon_char: glyph(icon_char("shield_outlined")),
        },
        BottomNavItem {
            id: SharedString::from("sensor"),
            name: SharedString::from("采集"),
            icon_char: glyph(icon_char("satellite_alt")),
        },
        // ---- 米家 (Xiaomi) — fixed entry, registered exactly once. ----
        BottomNavItem {
            id: SharedString::from("xiaomi"),
            name: SharedString::from("米家"),
            icon_char: glyph(icon_char("devices_other_outlined")),
        },
        // >>> TEAM 4: insert the "MQTT" BottomNavItem HERE <<<
        // ---- MQTT — fixed entry, registered exactly once (Team 4). ----
        // Like the 米家 tab above, this is a static nav item declared
        // once here. The MQTT discovery loop (`spawn_mqtt_listener`)
        // only ever updates the `mqtt-*` model properties — it NEVER
        // touches `bottom-nav-items`, so exactly one MQTT tab exists.
        BottomNavItem {
            id: SharedString::from("mqtt"),
            name: SharedString::from("MQTT"),
            icon_char: glyph(icon_char("router")),
        },
        BottomNavItem {
            id: SharedString::from("settings"),
            name: SharedString::from("设置"),
            icon_char: glyph(icon_char("settings_outlined")),
        },
    ];
    ui.set_bottom_nav_items(ModelRc::new(VecModel::from(items)));
}

/// Map a Xiaomi device class to a Material-Icon glyph char.
fn xiaomi_icon(kind: &str) -> char {
    match kind {
        "light" | "lamp" => icon_char("lightbulb_outline"),
        "tv" => icon_char("tv"),
        "ac" | "aircon" => icon_char("ac_unit"),
        "fan" => icon_char("air"),
        "speaker" | "music" => icon_char("speaker"),
        "plug" | "outlet" => icon_char("bolt_outlined"),
        "curtain" | "blind" => icon_char("blinds"),
        "humi" | "humidifier" => icon_char("water_drop_outlined"),
        _ => icon_char("devices_other_outlined"),
    }
}

/// Convert bridge devices into the Slint model rows.
fn xiaomi_rows(devices: &[xiaomi::XiaomiDevice]) -> Vec<XiaomiDeviceData> {
    devices
        .iter()
        .map(|d| XiaomiDeviceData {
            did: SharedString::from(d.did.as_str()),
            name: SharedString::from(if d.name.is_empty() {
                d.did.as_str()
            } else {
                d.name.as_str()
            }),
            icon: glyph(xiaomi_icon(&d.kind)),
            is_on: d.on,
            value_label: SharedString::from(
                d.value_label.as_deref().unwrap_or(""),
            ),
            remote: d.remote || d.kind == "tv",
        })
        .collect()
}

/// Spawn the 米家 device-refresh loop.
///
/// Polls the Xiaomi bridge `/devices` every 5s and pushes the result
/// into the `xiaomi-devices` model. CRITICAL: this loop only ever
/// writes the device model + the `xiaomi-bridge-online` flag — it must
/// never append a nav tab. The 米家 tab is fixed (see `init_bottom_nav`).
fn spawn_xiaomi_poll(
    rt: &tokio::runtime::Runtime,
    mi: xiaomi::Xiaomi,
    ui_weak: Weak<AppWindow>,
) {
    rt.spawn(async move {
        loop {
            match mi.list_devices().await {
                Ok(devices) => {
                    tracing::debug!("xiaomi poll: {} device(s)", devices.len());
                    let rows = xiaomi_rows(&devices);
                    let ui_weak = ui_weak.clone();
                    let _ = slint::invoke_from_event_loop(move || {
                        if let Some(ui) = ui_weak.upgrade() {
                            ui.set_xiaomi_devices(ModelRc::new(VecModel::from(rows)));
                            ui.set_xiaomi_bridge_online(true);
                        }
                    });
                }
                Err(e) => {
                    tracing::warn!("xiaomi /devices refresh: {}", e);
                    let ui_weak = ui_weak.clone();
                    let _ = slint::invoke_from_event_loop(move || {
                        if let Some(ui) = ui_weak.upgrade() {
                            ui.set_xiaomi_bridge_online(false);
                        }
                    });
                }
            }
            tokio::time::sleep(Duration::from_secs(5)).await;
        }
    });
}

/// Map `mqtt::ConnStatus` to the string the MQTT page expects
/// ("connecting" / "online" / "offline").
fn mqtt_status_str(s: mqtt::ConnStatus) -> &'static str {
    match s {
        mqtt::ConnStatus::Connecting => "connecting",
        mqtt::ConnStatus::Online => "online",
        mqtt::ConnStatus::Offline => "offline",
    }
}

/// Build the Slint per-strip model rows for one lamp.
///
/// The per-strip dialog expects exactly 5 rows. If the device echoed
/// fewer (older firmware, or a partial payload) the list is left empty
/// so the dialog shows its "firmware unsupported" note rather than a
/// half-populated UI. A full 5-entry array is mapped 1:1.
fn mqtt_strip_rows(strips: &[mqtt::StripState]) -> Vec<MqttStripData> {
    if strips.len() != 5 {
        return Vec::new();
    }
    strips
        .iter()
        .map(|s| MqttStripData {
            power: s.power,
            brightness: s.brightness as f32,
            effect: SharedString::from(s.effect.as_str()),
            color_r: s.color[0] as i32,
            color_g: s.color[1] as i32,
            color_b: s.color[2] as i32,
        })
        .collect()
}

/// Optimistically mutate strip `idx` of the lamp `suffix` in the UI.
///
/// Applies `f` to the matching `MqttStripData`. The `strips` field is a
/// `ModelRc` (a ref-counted handle): the lamps-list row and the
/// `mqtt-strip-dialog-lamp` copy share the SAME underlying `VecModel`,
/// so a single `set_row_data` here updates both the lamp card swatch
/// and the open per-strip dialog instantly. We prefer the dialog's
/// lamp copy as the lookup source (it always carries a 5-entry strips
/// array while the dialog is open); otherwise we scan the list model.
/// Returns whatever `f` returns, or `None` if no such strip exists.
fn mqtt_mutate_strip<R>(
    ui: &AppWindow,
    suffix: &str,
    idx: i32,
    f: impl Fn(&mut MqttStripData) -> R,
) -> Option<R> {
    if !(0..=4).contains(&idx) {
        return None;
    }
    let idx = idx as usize;

    // Resolve the strips VecModel for this lamp — via the open dialog
    // copy if it matches, else by scanning the lamps list model.
    let strips: Option<ModelRc<MqttStripData>> = {
        let dlamp = ui.get_mqtt_strip_dialog_lamp();
        if ui.get_show_mqtt_strip_dialog() && dlamp.suffix.as_str() == suffix {
            Some(dlamp.strips)
        } else {
            let lamps = ui.get_mqtt_lamps();
            let mut found = None;
            for i in 0..lamps.row_count() {
                if let Some(lamp) = lamps.row_data(i) {
                    if lamp.suffix.as_str() == suffix {
                        found = Some(lamp.strips);
                        break;
                    }
                }
            }
            found
        }
    };

    let strips = strips?;
    let sm = strips.as_any().downcast_ref::<VecModel<MqttStripData>>()?;
    let mut strip = sm.row_data(idx)?;
    let result = f(&mut strip);
    sm.set_row_data(idx, strip);
    Some(result)
}

/// Convert discovered DSLamps into the Slint model rows.
fn mqtt_rows(lamps: &[mqtt::Lamp]) -> Vec<MqttLampData> {
    lamps
        .iter()
        .map(|l| MqttLampData {
            suffix: SharedString::from(l.suffix.as_str()),
            name: SharedString::from(if l.state.name.is_empty() {
                format!("DSLamp-{}", l.suffix)
            } else {
                l.state.name.clone()
            }),
            online: l.state.online,
            power: l.state.power,
            brightness: l.state.brightness as f32,
            effect: SharedString::from(l.state.effect.as_str()),
            color_r: l.state.color[0] as i32,
            color_g: l.state.color[1] as i32,
            color_b: l.state.color[2] as i32,
            strips: ModelRc::new(VecModel::from(mqtt_strip_rows(&l.state.strips))),
        })
        .collect()
}

/// Push the current MQTT broker status + lamp list into the UI model.
/// Called from the listener loop on every change signal. CRITICAL:
/// this only writes the `mqtt-*` model properties — it must never
/// append a nav tab. The MQTT tab is fixed (see `init_bottom_nav`).
fn refresh_mqtt_ui(client: &mqtt::Mqtt, ui_weak: Weak<AppWindow>) {
    let status = mqtt_status_str(client.status());
    // Send the raw `Vec<mqtt::Lamp>` (it is `Send`) across the event
    // loop boundary, then build the Slint rows INSIDE the closure.
    // `MqttLampData` carries a `ModelRc` (Rc-based, not `Send`), so the
    // rows themselves must never be constructed off the UI thread.
    let lamps = client.lamps();
    let _ = slint::invoke_from_event_loop(move || {
        if let Some(ui) = ui_weak.upgrade() {
            ui.set_mqtt_broker_status(SharedString::from(status));
            let rows = mqtt_rows(&lamps);
            // If the per-strip dialog is open, refresh its lamp from the
            // freshly-decoded rows so per-strip state stays live (the
            // device retains state and re-echoes it on every change).
            if ui.get_show_mqtt_strip_dialog() {
                let open = ui.get_mqtt_strip_dialog_lamp().suffix;
                if let Some(updated) =
                    rows.iter().find(|r| r.suffix == open).cloned()
                {
                    ui.set_mqtt_strip_dialog_lamp(updated);
                }
            }
            ui.set_mqtt_lamps(ModelRc::new(VecModel::from(rows)));
        }
    });
}

/// Spawn the MQTT listener loop.
///
/// Runs `mqtt::Mqtt::run_listener` (broker connect + `lamp/+/state`
/// subscription + auto-reconnect) on the tokio runtime, and forwards
/// every change signal into a UI refresh. Mirrors `spawn_xiaomi_poll`:
/// it only updates the `mqtt-lamps` / `mqtt-broker-status` model — it
/// never appends a nav tab.
fn spawn_mqtt_listener(
    rt: &tokio::runtime::Runtime,
    client: mqtt::Mqtt,
    ui_weak: Weak<AppWindow>,
) {
    let (tx, mut rx) = mpsc::channel::<()>(16);
    // Listener task: drives the broker connection.
    {
        let client = client.clone();
        rt.spawn(async move { client.run_listener(tx).await });
    }
    // UI-refresh task: re-renders the MQTT page on every change signal.
    rt.spawn(async move {
        while rx.recv().await.is_some() {
            refresh_mqtt_ui(&client, ui_weak.clone());
        }
    });
}

/// Build the Slint scan-list model rows from a `wifi::Network` slice.
fn wifi_rows(nets: &[wifi::Network]) -> Vec<WifiNetworkData> {
    nets.iter()
        .map(|n| WifiNetworkData {
            ssid: SharedString::from(n.ssid.as_str()),
            signal: n.signal as i32,
            secured: n.secured,
            active: n.active,
        })
        .collect()
}

/// Push the current WiFi status into the Settings-tab model.
///
/// Like `refresh_mqtt_ui`, this only writes the `wifi-*` model
/// properties — it must never append a nav tab. The Settings tab is a
/// fixed entry (see `init_bottom_nav`).
fn refresh_wifi_status(
    h: &tokio::runtime::Handle,
    client: &wifi::Wifi,
    ui_weak: Weak<AppWindow>,
) {
    let client = client.clone();
    h.spawn(async move {
        let status = client.status().await.unwrap_or_default();
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_wifi_radio_on(status.radio_on);
                ui.set_wifi_ssid(SharedString::from(status.ssid.as_str()));
                ui.set_wifi_ip(SharedString::from(status.ip.as_str()));
            }
        });
    });
}

/// Run one WiFi scan and push the result into the `wifi-networks`
/// model, toggling `wifi-scanning` around the (slow) `nmcli` call.
fn refresh_wifi_scan(
    h: &tokio::runtime::Handle,
    client: &wifi::Wifi,
    ui_weak: Weak<AppWindow>,
) {
    let client = client.clone();
    h.spawn(async move {
        {
            let ui_weak = ui_weak.clone();
            let _ = slint::invoke_from_event_loop(move || {
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_wifi_scanning(true);
                }
            });
        }
        let nets = client.scan().await;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_wifi_scanning(false);
                match nets {
                    Ok(nets) => {
                        let rows = wifi_rows(&nets);
                        ui.set_wifi_networks(ModelRc::new(VecModel::from(rows)));
                    }
                    Err(e) => tracing::warn!("wifi scan: {}", e),
                }
            }
        });
    });
}

/// Spawn the periodic WiFi status poll.
///
/// Refreshes the `wifi-*` status model every 8s so the Settings tab
/// reflects connect/disconnect events driven from outside the app.
/// CRITICAL: only writes the `wifi-*` model — never the bottom-nav.
fn spawn_wifi_poll(
    rt: &tokio::runtime::Runtime,
    client: wifi::Wifi,
    ui_weak: Weak<AppWindow>,
) {
    let h = rt.handle().clone();
    rt.spawn(async move {
        loop {
            refresh_wifi_status(&h, &client, ui_weak.clone());
            tokio::time::sleep(Duration::from_secs(8)).await;
        }
    });
}

/// Build the Slint scan-list model rows from a `bluetooth::Device`
/// slice. Mirrors `wifi_rows`.
fn bt_rows(devs: &[bluetooth::Device]) -> Vec<BtDeviceData> {
    devs.iter()
        .map(|d| BtDeviceData {
            mac: SharedString::from(d.mac.as_str()),
            name: SharedString::from(d.name.as_str()),
            connected: d.connected,
            paired: d.paired,
        })
        .collect()
}

/// Push the current Bluetooth controller status into the Settings-tab
/// model. Like `refresh_wifi_status`, only writes the `bt-*` model
/// properties — never appends a nav tab.
fn refresh_bt_status(
    h: &tokio::runtime::Handle,
    client: &bluetooth::Bluetooth,
    ui_weak: Weak<AppWindow>,
) {
    let client = client.clone();
    h.spawn(async move {
        let status = client.status().await.unwrap_or_default();
        // Paired count for the Settings summary row.
        let paired = client.paired().await.unwrap_or_default();
        let paired_count = paired.len() as i32;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_bt_powered(status.powered);
                ui.set_bt_controller_name(SharedString::from(
                    status.name.as_str(),
                ));
                ui.set_bt_paired_count(paired_count);
            }
        });
    });
}

/// Run one Bluetooth scan and push the result into the `bt-devices`
/// model, toggling `bt-scanning` around the (slow) `bluetoothctl`
/// discovery pass. Mirrors `refresh_wifi_scan`.
fn refresh_bt_scan(
    h: &tokio::runtime::Handle,
    client: &bluetooth::Bluetooth,
    ui_weak: Weak<AppWindow>,
) {
    let client = client.clone();
    h.spawn(async move {
        {
            let ui_weak = ui_weak.clone();
            let _ = slint::invoke_from_event_loop(move || {
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_bt_scanning(true);
                }
            });
        }
        let devs = client.scan().await;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_bt_scanning(false);
                match devs {
                    Ok(devs) => {
                        let rows = bt_rows(&devs);
                        ui.set_bt_devices(ModelRc::new(VecModel::from(rows)));
                    }
                    Err(e) => tracing::warn!("bluetooth scan: {}", e),
                }
            }
        });
    });
}

/// Spawn the periodic Bluetooth status poll.
///
/// Refreshes the `bt-*` status model every 8s so the Settings tab
/// reflects power/pair changes driven from outside the app.
/// CRITICAL: only writes the `bt-*` model — never the bottom-nav.
fn spawn_bt_poll(
    rt: &tokio::runtime::Runtime,
    client: bluetooth::Bluetooth,
    ui_weak: Weak<AppWindow>,
) {
    let h = rt.handle().clone();
    rt.spawn(async move {
        loop {
            refresh_bt_status(&h, &client, ui_weak.clone());
            tokio::time::sleep(Duration::from_secs(8)).await;
        }
    });
}

fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info,reqwest=warn,hyper=warn".into()),
        )
        .init();

    let base = std::env::var("BACKEND_URL").unwrap_or_else(|_| DEFAULT_BACKEND.to_string());
    let sensor_base =
        std::env::var("SENSOR_URL").unwrap_or_else(|_| DEFAULT_SENSOR.to_string());
    tracing::info!("Backend: {}, Sensor: {}", base, sensor_base);

    // Material Icons font is bundled via `import "../assets/
    // MaterialIcons-Regular.otf";` in ui/main.slint, so the Slint
    // compiler embeds it at build time — no runtime registration
    // needed (the public `register_font_*` API was removed in 1.16
    // in favor of the bundle path + fontique collection).

    let ui = AppWindow::new()?;
    init_bottom_nav(&ui);
    update_lock_palette(&ui);
    let api = Arc::new(Api::new(&base));
    // Xiaomi (米家) bridge client — reads XIAOMI_BRIDGE_URL, default :8088.
    let xiaomi_client = xiaomi::Xiaomi::from_env();
    // MQTT client (Team 4) — reads MQTT_BROKER, default 192.168.3.193:1883.
    // Controls DSLamp devices over the JSON command/state protocol.
    let mqtt_client = mqtt::Mqtt::from_env();
    ui.set_mqtt_broker_address(SharedString::from(mqtt_client.broker()));
    // WiFi controller — wraps `nmcli` for the Settings tab. Default
    // interface `wlan0`, overridable via `WIFI_IFACE`.
    let wifi_client = wifi::Wifi::from_env();
    // Bluetooth controller — wraps `bluetoothctl` (BlueZ) for the
    // Settings tab. Scan window overridable via `BT_SCAN_SECS`.
    let bt_client = bluetooth::Bluetooth::from_env();
    // Tracks the id of the last activity we surfaced as a banner; used
    // to detect "new event" deltas across state fetches.
    let last_activity_id: Arc<Mutex<i64>> = Arc::new(Mutex::new(0));
    // Track last-seen doorbell event so we only raise the overlay once
    // per new event.
    let last_doorbell_id: Arc<Mutex<i64>> = Arc::new(Mutex::new(0));
    // Track last user-interaction instant for idle detection.
    let last_interaction: Arc<Mutex<Instant>> = Arc::new(Mutex::new(Instant::now()));
    // Latest snapshot cache — lets room-selected re-derive current-devices
    // instantly without waiting for the next backend push.
    let last_state: Arc<Mutex<Option<models::State>>> = Arc::new(Mutex::new(None));
    // MJPEG task slots — one per stream consumer. Each `MjpegTask`
    // bundles the task's cancel flag with its `JoinHandle` so a new
    // task can only ever start after the previous one for that slot is
    // cancelled AND aborted (see `MjpegTask`). The three slots are kept
    // separate so opening/closing one stream never disturbs another.
    //   • doorbell_cam — the doorbell-overlay stream
    //   • security_cam — the security-tab embedded camera view
    //   • camera_dialog — the full-screen camera dialog
    let doorbell_cam: Arc<Mutex<MjpegTask>> = Arc::new(Mutex::new(MjpegTask::idle()));
    let security_cam: Arc<Mutex<MjpegTask>> = Arc::new(Mutex::new(MjpegTask::idle()));
    // Idle-secs threshold — overridable via env.
    let idle_secs: u64 = std::env::var("IDLE_SECS")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(60);

    // ---- tokio runtime (declared early so callbacks can capture handle) ----
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()?;
    let rt_handle = rt.handle().clone();

    // ---- UI callbacks (use runtime handle — callbacks fire on UI thread) ----
    // Every user-originating callback bumps `last_interaction` so the
    // idle timer resets whenever the user is actively using the app.
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let last_interaction = last_interaction.clone();
        ui.on_device_toggled(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            let api = api.clone();
            let id = id.to_string();
            h.spawn(async move {
                if let Err(e) = api.toggle_device(&id).await {
                    tracing::warn!("toggle {}: {}", id, e);
                }
            });
        });
    }
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let last_interaction = last_interaction.clone();
        ui.on_scene_activated(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            let api = api.clone();
            let id = id.to_string();
            h.spawn(async move {
                if let Err(e) = api.activate_scene(&id).await {
                    tracing::warn!("scene {}: {}", id, e);
                }
            });
        });
    }
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_music_toggle(move || {
            let api = api.clone();
            h.spawn(async move {
                if let Err(e) = api.music_cmd("toggle").await {
                    tracing::warn!("music: {}", e);
                }
            });
        });
    }
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_family_toggle(move |id| {
            let api = api.clone();
            let id = id.to_string();
            h.spawn(async move {
                if let Ok(state) = api.fetch_state().await {
                    if let Some(m) = state.family.iter().find(|m| m.id == id) {
                        let _ = api.set_family_presence(&id, !m.present).await;
                    }
                }
            });
        });
    }
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        // Tab-aware MJPEG lifecycle: start the embedded security-tab
        // camera stream on entry, cancel it on exit. Uses the same
        // `camera_frame` / `camera_online` properties as the camera
        // dialog; if both are active simultaneously they share the
        // property with last-writer-wins semantics (acceptable — each
        // task reads from the same `/stream` endpoint).
        let api_cb = api.clone();
        let h_cb = rt_handle.clone();
        let sec_task = security_cam.clone();
        ui.on_tab_changed(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let id_str = id.to_string();
                ui.set_active_tab(id);
                if id_str == "security" {
                    // Restart the security-tab MJPEG slot: this aborts
                    // any still-running task (e.g. from a previous
                    // rapid enter/leave) before spawning a fresh one,
                    // so tasks can never stack up.
                    let url = api_cb.cam_url().to_string();
                    let ui_weak_t = ui_weak.clone();
                    let h_inner = h_cb.clone();
                    sec_task.lock().unwrap().restart(move |cancel| {
                        h_inner.spawn(async move {
                            camera::run_mjpeg(url, ui_weak_t, cancel).await;
                        })
                    });
                } else {
                    // Leaving the security tab — stop the task (cancel
                    // flag + abort) and flip the online flag off so a
                    // re-entry paints "offline" until the first frame.
                    sec_task.lock().unwrap().stop();
                    ui.set_camera_online(false);
                }
            }
        });
    }

    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        let last_state_cb = last_state.clone();
        ui.on_room_selected(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let id_str = id.to_string();
                ui.set_active_room_id(id);
                // Re-derive current-devices / name / counts from the
                // cached snapshot immediately — without this, the home
                // tab wouldn't update until the next /api/state push.
                if let Some(s) = last_state_cb.lock().unwrap().as_ref() {
                    update_current_room_ui(&ui, s, &id_str);
                }
            }
        });
    }

    // Batch 1: automation toggle — optimistic; server response shows up
    // on next state push.
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_automation_toggled(move |id| {
            // Flip the enabled flag locally for instant feedback, and
            // capture the post-flip value right here. The callback runs
            // on the UI thread and already holds the model, so the new
            // value is known synchronously — there is no need to round-
            // trip back through `invoke_from_event_loop` (which the old
            // code did via a blocking `std::sync::mpsc::recv()` inside
            // the async block, parking one of only 2 tokio workers).
            let mut new_enabled = false;
            let mut found = false;
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_automations()
                    .as_any()
                    .downcast_ref::<VecModel<AutomationData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.id.as_str() == id.as_str() {
                                row.enabled = !row.enabled;
                                new_enabled = row.enabled;
                                found = true;
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            // If the row vanished (model swapped mid-tap) there is
            // nothing meaningful to push.
            if !found {
                return;
            }
            // Fire the PUT with the value we already know; the next
            // state push corrects any drift.
            let api = api.clone();
            let id_str = id.to_string();
            h.spawn(async move {
                if let Err(e) = api.set_automation_enabled(&id_str, new_enabled).await {
                    tracing::warn!("automation {}: {}", id_str, e);
                }
            });
        });
    }

    // Batch 1: schedule timer (one-shot auto-on / auto-off).
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_schedule_timer(move |device_id, action, seconds| {
            let api = api.clone();
            let device_id = device_id.to_string();
            let action = action.to_string();
            let seconds = seconds as f64;
            let label = format!("{} 分钟", (seconds / 60.0) as i64);
            h.spawn(async move {
                if let Err(e) = api
                    .schedule_timer(&device_id, &action, seconds, &label)
                    .await
                {
                    tracing::warn!("timer {}: {}", device_id, e);
                }
            });
        });
    }

    // 米家: toggle a Xiaomi device on/off. Optimistic — the next poll
    // (`spawn_xiaomi_poll`) corrects any drift in ~5s.
    {
        let mi = xiaomi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_xiaomi_toggled(move |did| {
            *last_interaction.lock().unwrap() = Instant::now();
            // Flip the UI row immediately for instant feedback.
            let mut want_on = true;
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_xiaomi_devices()
                    .as_any()
                    .downcast_ref::<VecModel<XiaomiDeviceData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.did.as_str() == did.as_str() {
                                row.is_on = !row.is_on;
                                want_on = row.is_on;
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            let mi = mi.clone();
            let did = did.to_string();
            h.spawn(async move {
                if let Err(e) = mi.toggle(&did, want_on).await {
                    tracing::warn!("xiaomi toggle {}: {}", did, e);
                }
            });
        });
    }
    // 米家: TV-remote-style key for a remote-capable Xiaomi device.
    {
        let mi = xiaomi_client.clone();
        let h = rt_handle.clone();
        let last_interaction = last_interaction.clone();
        ui.on_xiaomi_remote_key(move |did, key| {
            *last_interaction.lock().unwrap() = Instant::now();
            let mi = mi.clone();
            let did = did.to_string();
            let key = key.to_string();
            h.spawn(async move {
                if let Err(e) = mi.action(&did, &key).await {
                    tracing::warn!("xiaomi remote {} {}: {}", did, key, e);
                }
            });
        });
    }

    // ---- MQTT / DSLamp callbacks (Team 4) ----
    // All four mirror the 米家 toggle pattern: flip the UI row
    // optimistically for instant feedback, then publish the command.
    // The device's retained state echo reconciles any drift on the
    // next `lamp/+/state` push.

    // MQTT: toggle a DSLamp on/off.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_lamp_toggled(move |suffix| {
            *last_interaction.lock().unwrap() = Instant::now();
            let mut want_on = true;
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_mqtt_lamps()
                    .as_any()
                    .downcast_ref::<VecModel<MqttLampData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.suffix.as_str() == suffix.as_str() {
                                row.power = !row.power;
                                want_on = row.power;
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if let Err(e) = mc.set_power(&suffix, want_on).await {
                    tracing::warn!("mqtt lamp {} power: {}", suffix, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's brightness (0..1).
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_lamp_brightness(move |suffix, b| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_mqtt_lamps()
                    .as_any()
                    .downcast_ref::<VecModel<MqttLampData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.suffix.as_str() == suffix.as_str() {
                                row.brightness = b;
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if let Err(e) = mc.set_brightness(&suffix, b as f64).await {
                    tracing::warn!("mqtt lamp {} brightness: {}", suffix, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's light effect.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_lamp_effect(move |suffix, effect| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_mqtt_lamps()
                    .as_any()
                    .downcast_ref::<VecModel<MqttLampData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.suffix.as_str() == suffix.as_str() {
                                row.effect = effect.clone();
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            let effect = effect.to_string();
            h.spawn(async move {
                if let Err(e) = mc.set_effect(&suffix, &effect).await {
                    tracing::warn!("mqtt lamp {} effect {}: {}", suffix, effect, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's static colour.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_lamp_color(move |suffix, r, g, b| {
            *last_interaction.lock().unwrap() = Instant::now();
            // Clamp the int channels into the 0..=255 u8 range.
            let rgb: [u8; 3] = [
                r.clamp(0, 255) as u8,
                g.clamp(0, 255) as u8,
                b.clamp(0, 255) as u8,
            ];
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_mqtt_lamps()
                    .as_any()
                    .downcast_ref::<VecModel<MqttLampData>>()
                {
                    for i in 0..model.row_count() {
                        if let Some(mut row) = model.row_data(i) {
                            if row.suffix.as_str() == suffix.as_str() {
                                row.color_r = rgb[0] as i32;
                                row.color_g = rgb[1] as i32;
                                row.color_b = rgb[2] as i32;
                                row.effect = SharedString::from("static");
                                model.set_row_data(i, row);
                                break;
                            }
                        }
                    }
                }
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if let Err(e) = mc.set_color(&suffix, rgb).await {
                    tracing::warn!("mqtt lamp {} color: {}", suffix, e);
                }
            });
        });
    }

    // MQTT: open the per-strip control dialog for a lamp. Locates the
    // tapped lamp in the current `mqtt-lamps` model, copies its row
    // (which already carries the 5-entry `strips` array) into the
    // dialog-lamp property, then flips the dialog visible. Mirrors the
    // `open-device-detail` pattern.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_open_strip_dialog(move |suffix| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let lamps = ui.get_mqtt_lamps();
                for i in 0..lamps.row_count() {
                    if let Some(row) = lamps.row_data(i) {
                        if row.suffix.as_str() == suffix.as_str() {
                            ui.set_mqtt_strip_dialog_lamp(row);
                            ui.set_show_mqtt_strip_dialog(true);
                            break;
                        }
                    }
                }
            }
        });
    }

    // ---- MQTT per-strip callbacks ----
    // Each mirrors the whole-lamp pattern: flip the matching strip in
    // BOTH the `mqtt-lamps` model row and the open dialog-lamp copy for
    // instant optimistic feedback, then publish the per-strip command
    // (carrying the `"strip"` integer). The retained state echo —
    // including the `strips` array — reconciles any drift.

    // Helper-free inline mutation: applies `f` to strip `idx` of the
    // lamp `suffix`, in the lamps model and the dialog-lamp copy.
    // (Implemented per-callback below to avoid a closure-capturing
    // helper that would fight the borrow checker.)

    // MQTT per-strip: toggle one strip on/off.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_strip_toggled(move |suffix, idx| {
            *last_interaction.lock().unwrap() = Instant::now();
            let mut want_on = true;
            if let Some(ui) = ui_weak.upgrade() {
                want_on = mqtt_mutate_strip(&ui, &suffix, idx, |s| {
                    s.power = !s.power;
                    s.power
                })
                .unwrap_or(true);
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if idx >= 0 && idx <= 4 {
                    if let Err(e) =
                        mc.set_strip_power(&suffix, idx as u8, want_on).await
                    {
                        tracing::warn!(
                            "mqtt strip {}/{} power: {}",
                            suffix, idx, e
                        );
                    }
                }
            });
        });
    }
    // MQTT per-strip: set one strip's brightness.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_strip_brightness(move |suffix, idx, b| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                mqtt_mutate_strip(&ui, &suffix, idx, |s| {
                    s.brightness = b;
                });
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if idx >= 0 && idx <= 4 {
                    if let Err(e) = mc
                        .set_strip_brightness(&suffix, idx as u8, b as f64)
                        .await
                    {
                        tracing::warn!(
                            "mqtt strip {}/{} brightness: {}",
                            suffix, idx, e
                        );
                    }
                }
            });
        });
    }
    // MQTT per-strip: set one strip's light effect.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_strip_effect(move |suffix, idx, effect| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let eff = effect.clone();
                mqtt_mutate_strip(&ui, &suffix, idx, |s| {
                    s.effect = eff.clone();
                });
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            let effect = effect.to_string();
            h.spawn(async move {
                if idx >= 0 && idx <= 4 {
                    if let Err(e) =
                        mc.set_strip_effect(&suffix, idx as u8, &effect).await
                    {
                        tracing::warn!(
                            "mqtt strip {}/{} effect {}: {}",
                            suffix, idx, effect, e
                        );
                    }
                }
            });
        });
    }
    // MQTT per-strip: set one strip's static colour.
    {
        let mc = mqtt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_mqtt_strip_color(move |suffix, idx, r, g, b| {
            *last_interaction.lock().unwrap() = Instant::now();
            let rgb: [u8; 3] = [
                r.clamp(0, 255) as u8,
                g.clamp(0, 255) as u8,
                b.clamp(0, 255) as u8,
            ];
            if let Some(ui) = ui_weak.upgrade() {
                mqtt_mutate_strip(&ui, &suffix, idx, |s| {
                    s.color_r = rgb[0] as i32;
                    s.color_g = rgb[1] as i32;
                    s.color_b = rgb[2] as i32;
                    s.effect = SharedString::from("static");
                });
            }
            let mc = mc.clone();
            let suffix = suffix.to_string();
            h.spawn(async move {
                if idx >= 0 && idx <= 4 {
                    if let Err(e) =
                        mc.set_strip_color(&suffix, idx as u8, rgb).await
                    {
                        tracing::warn!(
                            "mqtt strip {}/{} color: {}",
                            suffix, idx, e
                        );
                    }
                }
            });
        });
    }

    // ---- Settings / WiFi callbacks ----
    // Each spawns one `nmcli` invocation on the tokio runtime, then
    // refreshes the `wifi-*` model with the result. Like the MQTT
    // callbacks they only touch the `wifi-*` model — never the nav.

    // WiFi: scan for networks (from the Settings row tap or the
    // dialog's rescan button).
    {
        let wc = wifi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_scan_requested(move || {
            refresh_wifi_scan(&h, &wc, ui_weak.clone());
        });
    }
    // WiFi: turn the radio on/off.
    {
        let wc = wifi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_radio_toggled(move |on| {
            // Optimistic UI flip — the poll reconciles.
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_wifi_radio_on(on);
            }
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                if let Err(e) = wc.set_radio(on).await {
                    tracing::warn!("wifi radio {}: {}", on, e);
                }
                refresh_wifi_status(&h2, &wc, ui_weak);
            });
        });
    }
    // WiFi: connect to an open (un-secured) network.
    {
        let wc = wifi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_connect_open(move |ssid| {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let ssid = ssid.to_string();
            h.spawn(async move {
                if let Err(e) = wc.connect_open(&ssid).await {
                    tracing::warn!("wifi connect (open) {}: {}", ssid, e);
                }
                refresh_wifi_status(&h2, &wc, ui_weak);
            });
        });
    }
    // WiFi: connect to a secured network with the passphrase entered
    // through the on-screen keyboard.
    {
        let wc = wifi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_connect_secured(move |ssid, password| {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let ssid = ssid.to_string();
            let password = password.to_string();
            h.spawn(async move {
                if let Err(e) = wc.connect(&ssid, &password).await {
                    tracing::warn!("wifi connect {}: {}", ssid, e);
                }
                refresh_wifi_status(&h2, &wc, ui_weak);
            });
        });
    }
    // WiFi: disconnect the active connection.
    {
        let wc = wifi_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_disconnect_requested(move || {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                if let Err(e) = wc.disconnect().await {
                    tracing::warn!("wifi disconnect: {}", e);
                }
                refresh_wifi_status(&h2, &wc, ui_weak);
            });
        });
    }

    // ---- Settings / Bluetooth callbacks ----
    // Each spawns one `bluetoothctl` invocation on the tokio runtime,
    // then refreshes the `bt-*` model with the result. Like the WiFi
    // callbacks they only touch the `bt-*` model — never the nav.

    // Bluetooth: scan for devices (from the Settings row tap or the
    // dialog's rescan button).
    {
        let bc = bt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_scan_requested(move || {
            refresh_bt_scan(&h, &bc, ui_weak.clone());
        });
    }
    // Bluetooth: turn the controller power on/off.
    {
        let bc = bt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_power_toggled(move |on| {
            // Optimistic UI flip — the poll reconciles.
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_bt_powered(on);
            }
            let bc = bc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                if let Err(e) = bc.set_power(on).await {
                    tracing::warn!("bluetooth power {}: {}", on, e);
                }
                refresh_bt_status(&h2, &bc, ui_weak);
            });
        });
    }
    // Bluetooth: pair with an un-paired device (BlueZ auto-connects
    // after a successful pair).
    {
        let bc = bt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_device_pair(move |mac| {
            let bc = bc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let mac = mac.to_string();
            h.spawn(async move {
                if let Err(e) = bc.pair(&mac).await {
                    tracing::warn!("bluetooth pair {}: {}", mac, e);
                }
                // Best-effort connect — harmless if pair already
                // auto-connected.
                let _ = bc.connect(&mac).await;
                refresh_bt_scan(&h2, &bc, ui_weak.clone());
                refresh_bt_status(&h2, &bc, ui_weak);
            });
        });
    }
    // Bluetooth: connect to an already-paired device.
    {
        let bc = bt_client.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_device_connect(move |mac| {
            let bc = bc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let mac = mac.to_string();
            h.spawn(async move {
                if let Err(e) = bc.connect(&mac).await {
                    tracing::warn!("bluetooth connect {}: {}", mac, e);
                }
                refresh_bt_scan(&h2, &bc, ui_weak.clone());
                refresh_bt_status(&h2, &bc, ui_weak);
            });
        });
    }

    // Batch 1: long-press / clock-icon opens timer sheet for a device.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_open_timer_sheet(move |device_id| {
            if let Some(ui) = ui_weak.upgrade() {
                // Locate device in current-devices to get name + is_on.
                let devs = ui.get_current_devices();
                let mut name = SharedString::from("");
                let mut is_on = false;
                for i in 0..devs.row_count() {
                    if let Some(d) = devs.row_data(i) {
                        if d.id.as_str() == device_id.as_str() {
                            name = d.name.clone();
                            is_on = d.is_on;
                            break;
                        }
                    }
                }
                ui.set_timer_device_id(device_id);
                ui.set_timer_device_name(name);
                ui.set_timer_device_is_on(is_on);
                ui.set_show_timer_sheet(true);
            }
        });
    }

    // Batch 1: tap a scene tile opens detail dialog.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_open_scene_detail(move |scene_id| {
            if let Some(ui) = ui_weak.upgrade() {
                // Look up scene by id in current scenes model.
                let scenes = ui.get_scenes();
                let mut name = SharedString::from("");
                let mut icon = SharedString::from("✨");
                for i in 0..scenes.row_count() {
                    if let Some(s) = scenes.row_data(i) {
                        if s.id.as_str() == scene_id.as_str() {
                            name = s.name.clone();
                            icon = s.icon.clone();
                            break;
                        }
                    }
                }
                let sid = scene_id.to_string();
                let actions: Vec<SceneActionData> = scene_actions_for(&sid)
                    .into_iter()
                    .map(|(dev_id, summary)| {
                        // Resolve device + room names from rooms model.
                        let (dev_name, room_name) = resolve_device_room(&ui, dev_id);
                        SceneActionData {
                            device_name: SharedString::from(dev_name),
                            room_name: SharedString::from(room_name),
                            summary: SharedString::from(summary),
                        }
                    })
                    .collect();
                ui.set_scene_dialog_id(scene_id);
                ui.set_scene_dialog_name(name);
                ui.set_scene_dialog_icon(icon);
                ui.set_scene_dialog_description(SharedString::from(""));
                ui.set_scene_dialog_actions(ModelRc::new(VecModel::from(actions)));
                ui.set_show_scene_dialog(true);
            }
        });
    }

    // Batch 1: banner dismiss — just hide immediately.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_banner_dismissed(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_banner_visible(false);
            }
        });
    }

    // ================== Batch 2 callbacks ==================

    // Find the full Device + Room data for a device id. Returns
    // (device_type, value, value_unit, room_name) plus a bool for
    // whether it was found. Scans the current state via the rooms
    // model. Kept private so callbacks can reach into state cheaply.
    fn find_device_full(
        ui: &AppWindow,
        device_id: &str,
    ) -> Option<(String, String, String, bool, f32, String, String)> {
        // Returns: (name, icon, type_str, is_on, value, unit, room_name)
        let rooms = ui.get_rooms();
        for i in 0..rooms.row_count() {
            let room = rooms.row_data(i)?;
            let devs = room.devices.clone();
            for j in 0..devs.row_count() {
                let d = devs.row_data(j)?;
                if d.id.as_str() == device_id {
                    return Some((
                        d.name.to_string(),
                        d.icon.to_string(),
                        // Raw backend device type, carried directly on
                        // DeviceData.type_key — no more icon-glyph
                        // reverse-mapping.
                        d.type_key.to_string(),
                        d.is_on,
                        d.value,
                        d.unit.to_string(),
                        room.name.to_string(),
                    ));
                }
            }
        }
        None
    }

    // Open device detail: populate all fields from the current state
    // then flip `show-device-dialog = true`. For TV/AC devices, the
    // advanced-label is set so the dialog's "open-advanced" button
    // routes to the right modal.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_open_device_detail(move |device_id| {
            if let Some(ui) = ui_weak.upgrade() {
                if let Some((name, icon, ty_str, is_on, value, unit, room_name)) =
                    find_device_full(&ui, device_id.as_str())
                {
                    // Use the raw backend type carried on DeviceData
                    // directly — no fragile icon-glyph reverse-mapping.
                    // An empty type_key (older snapshot) falls back to
                    // the generic "device" label, same as before.
                    let ty: &str = if ty_str.is_empty() {
                        "device"
                    } else {
                        ty_str.as_str()
                    };
                    ui.set_device_dialog_id(device_id.clone());
                    ui.set_device_dialog_name(SharedString::from(name));
                    ui.set_device_dialog_icon(SharedString::from(icon));
                    ui.set_device_dialog_type_label(SharedString::from(
                        device_type_label(ty),
                    ));
                    ui.set_device_dialog_room(SharedString::from(room_name));
                    ui.set_device_dialog_is_on(is_on);
                    ui.set_device_dialog_value(value);
                    ui.set_device_dialog_value_label(SharedString::from(
                        device_value_label_ui(ty),
                    ));
                    ui.set_device_dialog_value_unit(SharedString::from(unit));
                    ui.set_device_dialog_has_range(device_has_range(ty));
                    let show_adv = ty == "tv" || ty == "ac";
                    ui.set_device_dialog_show_advanced(show_adv);
                    ui.set_device_dialog_advanced_label(SharedString::from(
                        match ty {
                            "tv" => "遥控器",
                            "ac" => "高级面板",
                            _ => "高级面板",
                        },
                    ));
                    ui.set_show_device_dialog(true);
                }
            }
        });
    }

    // Set a device continuous value (slider release / temp step).
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_device_value_set(move |device_id, value| {
            let api = api.clone();
            let id = device_id.to_string();
            let v = value as f64;
            h.spawn(async move {
                if let Err(e) = api.set_device_value(&id, v).await {
                    tracing::warn!("set_value {}: {}", id, e);
                }
            });
        });
    }

    // Generic device command (TV key, AC mode/fan).
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_device_command(move |device_id, cmd| {
            let api = api.clone();
            let id = device_id.to_string();
            let c = cmd.to_string();
            h.spawn(async move {
                if let Err(e) = api.set_device_command(&id, &c).await {
                    tracing::warn!("cmd {} {}: {}", id, c, e);
                }
            });
        });
    }

    // Open TV remote dialog.
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_open_tv_remote(move |device_id| {
            if let Some(ui) = ui_weak.upgrade() {
                if let Some((name, _icon, _ty, is_on, value, _unit, _room)) =
                    find_device_full(&ui, device_id.as_str())
                {
                    ui.set_tv_device_id(device_id);
                    ui.set_tv_device_name(SharedString::from(name));
                    ui.set_tv_device_is_on(is_on);
                    ui.set_tv_volume(value);
                    ui.set_show_tv_dialog(true);
                }
            }
        });
    }

    // Open AC panel dialog. Also pulls room temp/humidity from the
    // aggregate sensors (Slint does not expose per-room telemetry
    // at the moment; easy to add later if needed).
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_open_ac_panel(move |device_id| {
            if let Some(ui) = ui_weak.upgrade() {
                if let Some((name, _icon, _ty, is_on, value, _unit, _room)) =
                    find_device_full(&ui, device_id.as_str())
                {
                    ui.set_ac_device_id(device_id);
                    ui.set_ac_device_name(SharedString::from(name));
                    ui.set_ac_device_is_on(is_on);
                    // Device.value is 0..100 from the backend; AC uses
                    // 16..30. Fall back to 24 if out of range.
                    let temp = if (16.0..=30.0).contains(&value) {
                        value
                    } else {
                        24.0
                    };
                    ui.set_ac_set_temp(temp);
                    let sensors = ui.get_sensors();
                    ui.set_ac_room_temp(sensors.temperature);
                    ui.set_ac_room_humidity(sensors.humidity);
                    ui.set_show_ac_dialog(true);
                }
            }
        });
    }

    // Security mode: optimistic — UI updates on next push.
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_security_mode_set(move |mode| {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_security_mode(mode.clone());
            }
            let api = api.clone();
            let m = mode.to_string();
            h.spawn(async move {
                if let Err(e) = api.set_security_mode(&m).await {
                    tracing::warn!("security_mode {}: {}", m, e);
                }
            });
        });
    }

    // BLE: open detail dialog + poll status while visible.
    let ble_poll_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(false));
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let cancel = ble_poll_cancel.clone();
        ui.on_open_ble_detail(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_ble_dialog(true);
            }
            // Reset cancel + spawn a 2s poll loop. The loop watches
            // show-ble-dialog via a cheap flag read on the UI thread.
            cancel.store(false, Ordering::Relaxed);
            let ui_weak_t = ui_weak.clone();
            let api = api.clone();
            let cancel = cancel.clone();
            h.spawn(async move {
                while !cancel.load(Ordering::Relaxed) {
                    match api.get_ble_status().await {
                        Ok(st) => {
                            let msgs: Vec<BleMessageData> = st
                                .messages
                                .iter()
                                .rev()
                                .take(100)
                                .map(|m| BleMessageData {
                                    // Flutter stores direction inside msg.direction too,
                                    // but the Python bridge doesn't — treat all as rx
                                    // unless the message body is echoed from a tx.
                                    direction: SharedString::from("rx"),
                                    data: SharedString::from(m.data.as_str()),
                                    time_label: SharedString::from(format_hms(m.ts)),
                                })
                                .collect();
                            let ui_weak_inner = ui_weak_t.clone();
                            let last = st.last_data.clone().unwrap_or_default();
                            let connected = st.connected;
                            let rx = st.rx_count;
                            let tx = st.tx_count;
                            // Push the status AND read back the dialog
                            // visibility in ONE event-loop hop, handing
                            // the answer back through a `tokio::sync::
                            // oneshot`. The old code used a blocking
                            // `std::sync::mpsc::recv()` here, which
                            // parked one of only 2 tokio workers until
                            // the UI thread replied. `oneshot`'s
                            // receiver is awaited, so the worker stays
                            // free to drive other tasks.
                            let (vis_tx, vis_rx) =
                                tokio::sync::oneshot::channel::<bool>();
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak_inner.upgrade() {
                                    ui.set_ble_detail_connected(connected);
                                    ui.set_ble_rx_count(rx as i32);
                                    ui.set_ble_tx_count(tx as i32);
                                    ui.set_ble_last_rx_hex(SharedString::from(last.as_str()));
                                    ui.set_ble_messages(ModelRc::new(VecModel::from(msgs)));
                                    let _ = vis_tx.send(ui.get_show_ble_dialog());
                                } else {
                                    let _ = vis_tx.send(false);
                                }
                            });
                            // If the dialog was closed (flag false, or
                            // the closure was dropped), stop the loop.
                            match vis_rx.await {
                                Ok(true) => {}
                                _ => break,
                            }
                        }
                        Err(e) => {
                            tracing::debug!("ble_status: {}", e);
                            let ui_weak_inner = ui_weak_t.clone();
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak_inner.upgrade() {
                                    ui.set_ble_detail_connected(false);
                                }
                            });
                        }
                    }
                    tokio::time::sleep(Duration::from_secs(2)).await;
                }
            });
        });
    }

    // BLE send — raw command string, mirrors Flutter sendBleCommand.
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_ble_send(move |cmd| {
            let api = api.clone();
            let c = cmd.to_string();
            h.spawn(async move {
                if let Err(e) = api.ble_send(&c).await {
                    tracing::warn!("ble_send: {}", e);
                }
            });
        });
    }

    // Camera dialog open / close + MJPEG task lifecycle.
    let camera_dialog_task: Arc<Mutex<MjpegTask>> =
        Arc::new(Mutex::new(MjpegTask::idle()));
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let api = api.clone();
        let h = rt_handle.clone();
        let cam_task = camera_dialog_task.clone();
        ui.on_open_camera(move |room_id| {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_camera_name(SharedString::from("客厅摄像头"));
                ui.set_camera_room(SharedString::from(match room_id.as_str() {
                    "living" => "客厅",
                    "bedroom" | "master" => "卧室",
                    "kitchen" => "厨房",
                    _ => room_id.as_str(),
                }));
                ui.set_camera_online(false);
                ui.set_show_camera_dialog(true);
            }
            // Restart the camera-dialog MJPEG slot: aborts any task
            // still running from a previous open before spawning the
            // new one, so re-opening the dialog never stacks tasks.
            let url = api.cam_url().to_string();
            let ui_weak_t = ui_weak.clone();
            let h_inner = h.clone();
            cam_task.lock().unwrap().restart(move |cancel| {
                h_inner.spawn(async move {
                    camera::run_mjpeg(url, ui_weak_t, cancel).await;
                })
            });
        });
    }
    {
        let cam_task = camera_dialog_task.clone();
        ui.on_close_camera(move || {
            cam_task.lock().unwrap().stop();
        });
    }

    // ================== Batch 3 callbacks ==================

    // Generic "user interacted" hook (reserved for future fullscreen
    // detectors). Right now, idle reset is piggy-backed onto the
    // concrete callbacks above.
    {
        let last_interaction = last_interaction.clone();
        ui.on_user_interacted(move || {
            *last_interaction.lock().unwrap() = Instant::now();
        });
    }

    // Lock screen dismissed (tap anywhere).
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let last_interaction = last_interaction.clone();
        ui.on_lock_screen_dismissed(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_lock_screen(false);
            }
        });
    }

    // Doorbell "接听" — just dismiss (there's no backend answer endpoint;
    // the Flutter version does the same).
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let db_task = doorbell_cam.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_answered(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            db_task.lock().unwrap().stop();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_doorbell_overlay(false);
            }
        });
    }

    // Doorbell "开门" — find a lock device and set value=1 to unlock.
    // Mirrors Flutter onUnlock (main.dart ~357).
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let db_task = doorbell_cam.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_unlocked(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            // Find the first lock device in the current rooms model.
            // `type_key` carries the raw backend type now, so match on
            // that instead of comparing icon glyphs.
            let mut lock_id: Option<String> = None;
            if let Some(ui) = ui_weak.upgrade() {
                let rooms = ui.get_rooms();
                'outer: for i in 0..rooms.row_count() {
                    if let Some(room) = rooms.row_data(i) {
                        let devs = room.devices.clone();
                        for j in 0..devs.row_count() {
                            if let Some(d) = devs.row_data(j) {
                                let ty = d.type_key.as_str();
                                if ty == "lock" || ty == "door" {
                                    lock_id = Some(d.id.to_string());
                                    break 'outer;
                                }
                            }
                        }
                    }
                }
            }
            db_task.lock().unwrap().stop();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_doorbell_overlay(false);
            }
            if let Some(id) = lock_id {
                let api = api.clone();
                h.spawn(async move {
                    if let Err(e) = api.set_device_value(&id, 1.0).await {
                        tracing::warn!("doorbell unlock {}: {}", id, e);
                    }
                });
            } else {
                tracing::info!("doorbell unlock: no lock device found");
            }
        });
    }

    // Doorbell dismissed (挂断 / auto-15s).
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let db_task = doorbell_cam.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_dismissed(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            db_task.lock().unwrap().stop();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_doorbell_overlay(false);
            }
        });
    }

    // (tokio runtime already set up above as `rt`)
    let (tx, mut rx) = mpsc::channel::<()>(16);

    // WS listener
    {
        let api = api.clone();
        let tx = tx.clone();
        rt.spawn(async move { api.ws_loop(tx).await });
    }

    // 米家 device-refresh loop. Updates only the `xiaomi-devices` model
    // — never the bottom-nav (the 米家 tab is fixed in init_bottom_nav).
    spawn_xiaomi_poll(&rt, xiaomi_client.clone(), ui.as_weak());

    // MQTT/DSLamp listener loop. Updates only the `mqtt-lamps` /
    // `mqtt-broker-status` model — never the bottom-nav (the MQTT tab
    // is fixed in init_bottom_nav).
    spawn_mqtt_listener(&rt, mqtt_client.clone(), ui.as_weak());

    // WiFi status poll (Settings tab). Updates only the `wifi-*` model
    // — never the bottom-nav (the Settings tab is fixed in
    // init_bottom_nav).
    spawn_wifi_poll(&rt, wifi_client.clone(), ui.as_weak());

    // Bluetooth status poll (Settings tab). Updates only the `bt-*`
    // model — never the bottom-nav.
    spawn_bt_poll(&rt, bt_client.clone(), ui.as_weak());

    // Main state fetch loop (triggered by WS pushes)
    {
        let api = api.clone();
        let ui_weak = ui.as_weak();
        let last_activity_id = last_activity_id.clone();
        let last_doorbell_id = last_doorbell_id.clone();
        let doorbell_task = doorbell_cam.clone();
        let cam_url = api.cam_url().to_string();
        let rt_handle_inner = rt_handle.clone();
        let last_state_inner = last_state.clone();
        rt.spawn(async move {
            let _ = tx.send(()).await;
            while rx.recv().await.is_some() {
                match api.fetch_state().await {
                    Ok(state) => {
                        let ui_weak_outer = ui_weak.clone();
                        let last_activity_id = last_activity_id.clone();
                        let last_doorbell_id = last_doorbell_id.clone();
                        let doorbell_task_inner = doorbell_task.clone();
                        let cam_url_inner = cam_url.clone();
                        let rt_handle_cb = rt_handle_inner.clone();
                        let last_state_cb = last_state_inner.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak_outer.upgrade() {
                                let ui_weak_for_cb = ui.as_weak();
                                let on_new_doorbell = |ev: &models::MotionEvent| {
                                    // Populate overlay fields + show it.
                                    let zone = if ev.zone.is_empty() {
                                        ev.room.clone()
                                    } else {
                                        ev.zone.clone()
                                    };
                                    ui.set_doorbell_zone(SharedString::from(zone));
                                    ui.set_doorbell_time(SharedString::from(relative_time(
                                        ev.timestamp,
                                    )));
                                    ui.set_doorbell_camera_online(false);
                                    ui.set_show_doorbell_overlay(true);
                                    // If lock screen was up, drop it so the
                                    // user can see the doorbell.
                                    ui.set_show_lock_screen(false);
                                    // Kick off the MJPEG stream feeding the
                                    // doorbell overlay's frame property.
                                    // `restart` aborts any task still
                                    // running from a previous doorbell
                                    // event before spawning the new one,
                                    // so back-to-back doorbell rings never
                                    // stack streaming tasks.
                                    let url = cam_url_inner.clone();
                                    let ui_weak_mjpeg = ui_weak_for_cb.clone();
                                    let rt_handle_spawn = rt_handle_cb.clone();
                                    let c_auto = {
                                        let mut slot = doorbell_task_inner.lock().unwrap();
                                        slot.restart(move |cancel| {
                                            rt_handle_spawn.spawn(async move {
                                                camera::run_mjpeg_doorbell(
                                                    url, ui_weak_mjpeg, cancel,
                                                )
                                                .await;
                                            })
                                        });
                                        // Grab the fresh cancel flag so the
                                        // 15s auto-dismiss can stop exactly
                                        // this task.
                                        slot.cancel.clone()
                                    };
                                    // 15s auto-dismiss.
                                    let ui_auto = ui_weak_for_cb.clone();
                                    slint::Timer::single_shot(
                                        Duration::from_secs(15),
                                        move || {
                                            if let Some(ui) = ui_auto.upgrade() {
                                                if ui.get_show_doorbell_overlay() {
                                                    c_auto.store(true, Ordering::Relaxed);
                                                    ui.set_show_doorbell_overlay(false);
                                                }
                                            }
                                        },
                                    );
                                };
                                apply_state(
                                    &ui,
                                    &state,
                                    &last_activity_id,
                                    &last_doorbell_id,
                                    &on_new_doorbell,
                                );
                                // Cache for room-selected callback to
                                // re-derive current-devices instantly.
                                *last_state_cb.lock().unwrap() = Some(state);
                            }
                        });
                    }
                    Err(e) => {
                        tracing::warn!("fetch /api/state: {}", e);
                        let ui_weak = ui_weak.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                ui.set_online(false);
                            }
                        });
                        tokio::time::sleep(Duration::from_secs(2)).await;
                    }
                }
            }
        });
    }

    // EC200U sensor + ASR polling
    {
        let ui_weak = ui.as_weak();
        let sensor_base = sensor_base.clone();
        rt.spawn(async move {
            let client = reqwest::Client::new();
            let mut last_asr = String::new();
            loop {
                // /data/latest
                if let Ok(r) = client.get(format!("{}/data/latest", sensor_base)).send().await {
                    if let Ok(v) = r.json::<serde_json::Value>().await {
                        let has_data = v.get("ts").and_then(|t| t.as_f64()).unwrap_or(0.0) > 0.0;
                        let metrics = ec_metrics_from_sensor(&v);
                        let ui_weak = ui_weak.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                ui.set_ec_has_data(has_data);
                                ui.set_ec_metrics(ModelRc::new(VecModel::from(metrics)));
                            }
                        });
                    }
                }
                // /latest (ASR)
                if let Ok(r) = client.get(format!("{}/latest", sensor_base)).send().await {
                    if let Ok(v) = r.json::<serde_json::Value>().await {
                        let txt = v
                            .get("text")
                            .and_then(|t| t.as_str())
                            .unwrap_or("")
                            .to_string();
                        if !txt.is_empty() && txt != last_asr {
                            last_asr = txt.clone();
                            let ui_weak = ui_weak.clone();
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak.upgrade() {
                                    ui.set_asr_text(SharedString::from(txt.as_str()));
                                }
                            });
                        }
                    }
                }
                tokio::time::sleep(Duration::from_secs(2)).await;
            }
        });
    }

    // Clock tick every 30s — also refreshes the lock-screen ambient
    // palette so the background follows hour-of-day.
    let ui_weak_clock = ui.as_weak();
    let clock_timer = slint::Timer::default();
    clock_timer.start(
        slint::TimerMode::Repeated,
        Duration::from_secs(30),
        move || {
            if let Some(ui) = ui_weak_clock.upgrade() {
                update_clock(&ui);
                update_lock_palette(&ui);
            }
        },
    );
    update_clock(&ui);

    // Idle-detection timer — ticks every 5s. When last_interaction is
    // older than idle_secs, flip show-lock-screen = true (no-op if
    // already shown). Lock screen tap dismisses via callback + resets.
    let ui_weak_idle = ui.as_weak();
    let last_interaction_idle = last_interaction.clone();
    let idle_timer = slint::Timer::default();
    idle_timer.start(
        slint::TimerMode::Repeated,
        Duration::from_secs(5),
        move || {
            let elapsed = last_interaction_idle.lock().unwrap().elapsed().as_secs();
            if elapsed >= idle_secs {
                if let Some(ui) = ui_weak_idle.upgrade() {
                    if !ui.get_show_lock_screen() {
                        ui.set_show_lock_screen(true);
                    }
                }
            }
        },
    );

    ui.run()?;
    // Keep the timers alive until `run` returns.
    drop(clock_timer);
    drop(idle_timer);
    Ok(())
}
