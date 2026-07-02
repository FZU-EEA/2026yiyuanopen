//! Smart Home — Slint port entry point.
//!
//! Rust (tokio) <→ Slint UI bridge. WebSocket listens for backend
//! pushes; REST POSTs drive state mutations from UI callbacks.

// allow(dead_code), crate-wide: radial_enabled() is hard-true now (the
// tile-grid system was removed 2026-07-03), which turns the TileGrid/Detail
// gesture arms and their helpers across v2_nav/ring/models into dead code —
// rustc 1.95's deathness pass ICEs on those modules without the allow
// (same compiler bug ar-hud hit in gateway_data).
#![allow(dead_code)]

mod api;
mod camera;
mod gesture_source;
mod icons;
mod models;
mod ring;
mod v2_nav;
mod xiaomi;

use api::Api;
use xiaomi::{XiaomiBridge, DEFAULT_BRIDGE as DEFAULT_XIAOMI_BRIDGE};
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

const DEFAULT_BACKEND: &str = "http://192.168.3.199:8765";
const DEFAULT_SENSOR: &str = "http://106.126.2.127:5000"; // cloud upload_server

/// Convert a Material Icon char into a SharedString for Slint.
fn glyph(c: char) -> SharedString {
    let mut buf = [0u8; 4];
    SharedString::from(c.encode_utf8(&mut buf) as &str)
}

/// Same as `glyph` but returns an owned `String` — convenient for the
/// v2_nav module which holds tile entries as plain strings until it
/// builds the Slint model.
pub fn glyph_str(c: char) -> String {
    let mut buf = [0u8; 4];
    c.encode_utf8(&mut buf).to_string()
}

// dev_icon, scene_icon, glyph_str are visible to sibling modules via
// the implicit `crate::` path on a binary target — no explicit re-export
// required. v2_nav.rs calls `crate::dev_icon(...)` directly.

/// Material Icon glyph char for a device type + id. Mirrors Flutter
/// _DeviceIcon._iconFor (main.dart ~line 1802). Special-cased ids
/// (kettle/heater/pendant) fall back to the generic lightbulb.
pub fn dev_icon(ty: &str, id: &str) -> char {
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

pub fn scene_icon(id: &str) -> char {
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

/// Rebuild the v2 tile list from a state snapshot and push to UI.
/// Called from the apply_state path (via apply_state_v2 wrapper).
///
/// Phase G — also refreshes the bottom-right corner-pill summary
/// ("主灯 80% · 已开启 3 设备") used in ambient mode. The summary
/// picks the first ON device (post-sort) and counts all ON devices
/// across all rooms.
fn rebuild_v2_tiles(
    ui: &AppWindow,
    s: &State,
    nav: &Mutex<v2_nav::NavState>,
) {
    let ec_has_data = ui.get_ec_has_data();
    let asr_text = ui.get_asr_text().to_string();
    let music_title = ui.get_music_title().to_string();
    let entries = v2_nav::build_tiles_from_state(s, ec_has_data, &asr_text, &music_title);

    // Active-summary for the bottom-right corner pill.
    let all_devs: Vec<&models::Device> =
        s.rooms.iter().flat_map(|r| r.devices.iter()).collect();
    let on_count = all_devs.iter().filter(|d| d.on).count();
    let top_on = all_devs.iter().find(|d| d.on);
    let active_summary = if let Some(d) = top_on {
        let val = d.value_label.clone().unwrap_or_default();
        let val_str = if !val.is_empty() {
            val
        } else if d.value > 0.0 && !d.unit.is_empty() {
            format!("{}{}", d.value.round() as i64, d.unit)
        } else {
            String::new()
        };
        if val_str.is_empty() {
            format!("{} · 已开启 {} 设备", d.name, on_count)
        } else {
            format!("{} {} · 已开启 {} 设备", d.name, val_str, on_count)
        }
    } else {
        String::new()
    };
    ui.set_active_summary(SharedString::from(active_summary.as_str()));

    if let Ok(mut state) = nav.lock() {
        v2_nav::replace_tiles(&mut state, entries);
        v2_nav::rebuild_ring(&mut state, s); // real rooms/devices/overview
        v2_nav::push_to_ui(ui, &state);
        v2_nav::push_tiles_to_ui(ui, &state);
    }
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

/// Populate the bottom-nav items model once (contents are static).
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
        BottomNavItem {
            id: SharedString::from("settings"),
            name: SharedString::from("设置"),
            icon_char: glyph(icon_char("settings_outlined")),
        },
    ];
    ui.set_bottom_nav_items(ModelRc::new(VecModel::from(items)));
}

fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info,reqwest=warn,hyper=warn".into()),
        )
        .init();

    let base = std::env::var("BACKEND_URL").unwrap_or_else(|_| DEFAULT_BACKEND.to_string());
    // Phase B — Bearer token for the gateway (qsm368zp) backend gate.
    // Loopback callers (BACKEND_URL=127.0.0.1) don't need it; the backend
    // exempts them. LAN callers MUST send it or get 401.
    let token = std::env::var("BACKEND_TOKEN").unwrap_or_default();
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

    // ---- v2 Big Picture nav state (lives outside the tokio runtime
    // because all reads/writes happen on the Slint UI thread). ----
    let nav: Arc<Mutex<v2_nav::NavState>> =
        Arc::new(Mutex::new(v2_nav::NavState::default()));

    // Ring device commands (toggle / set-value) flow from the sync gesture
    // handler to an async consumer that holds the Api — gestures are wired
    // here, before `api` is constructed further down.
    let (ring_cmd_tx, ring_cmd_rx) =
        tokio::sync::mpsc::unbounded_channel::<ring::RingCmd>();

    // Push initial empty state so the UI renders the empty-grid
    // placeholder rather than a blank window.
    v2_nav::push_to_ui(&ui, &nav.lock().unwrap());
    v2_nav::push_tiles_to_ui(&ui, &nav.lock().unwrap());

    // ---- Wire v2 gesture callbacks (dispatch through NavState). ----
    macro_rules! wire_gesture {
        ($cb:ident, $gesture:expr) => {{
            let nav = nav.clone();
            let ring_cmd_tx = ring_cmd_tx.clone();
            let ui_weak: Weak<AppWindow> = ui.as_weak();
            ui.$cb(move || {
                let mut state = match nav.lock() { Ok(s) => s, Err(_) => return };
                let changed = v2_nav::dispatch(&mut state, $gesture);
                let ring_cmd = state.ring_cmd.take();
                let context = state.context;
                let device_id = state
                    .focused_entry()
                    .map(|t| t.device_id.clone())
                    .unwrap_or_default();
                let locked_dur = if state.input_locked {
                    // Pick the per-event lock duration.
                    match $gesture {
                        gesture_source::Gesture::PageNext | gesture_source::Gesture::PagePrev => Some(Duration::from_millis(550)),
                        gesture_source::Gesture::Select => Some(Duration::from_millis(450)),
                        gesture_source::Gesture::Back => Some(Duration::from_millis(400)),
                        _ => None,
                    }
                } else { None };
                if let Some(d) = locked_dur {
                    v2_nav::schedule_unlock(nav.clone(), d);
                }
                drop(state);
                // Forward any ring device command to the async executor.
                if let Some(cmd) = ring_cmd {
                    let _ = ring_cmd_tx.send(cmd);
                }
                if changed {
                    if let Some(ui) = ui_weak.upgrade() {
                        let s = nav.lock().unwrap();
                        v2_nav::push_to_ui(&ui, &s);
                        // On Select transitioning to Detail, populate detail fields.
                        if context == v2_nav::NavContext::Detail
                            && matches!($gesture, gesture_source::Gesture::Select) {
                            v2_nav::populate_detail_for_focused(&ui, &s);
                            // If detail is for a device, prefill device-dialog-*
                            // properties using the existing detail flow.
                            if !device_id.is_empty() {
                                drop(s);
                                ui.invoke_open_device_detail(SharedString::from(device_id.as_str()));
                                // Re-push detail properties after open_device_detail populated them.
                                let s2 = nav.lock().unwrap();
                                v2_nav::populate_detail_for_focused(&ui, &s2);
                            }
                        }
                    }
                }
            });
        }};
    }
    wire_gesture!(on_on_gesture_focus_up, gesture_source::Gesture::Up);
    wire_gesture!(on_on_gesture_focus_down, gesture_source::Gesture::Down);
    wire_gesture!(on_on_gesture_focus_left, gesture_source::Gesture::Left);
    wire_gesture!(on_on_gesture_focus_right, gesture_source::Gesture::Right);
    wire_gesture!(on_on_gesture_select, gesture_source::Gesture::Select);
    wire_gesture!(on_on_gesture_back, gesture_source::Gesture::Back);
    wire_gesture!(on_on_gesture_page_next, gesture_source::Gesture::PageNext);
    wire_gesture!(on_on_gesture_page_prev, gesture_source::Gesture::PagePrev);
    // Phase G — Summon (Space/H or mock loop) toggles ambient ↔ conjured.
    wire_gesture!(on_on_gesture_summon, gesture_source::Gesture::Summon);

    // ---- Mock gesture demo (opt-in via env). ----
    if std::env::var("GESTURE_AUTO_DEMO").as_deref() == Ok("1") {
        let (mock_tx, mock_rx) = std::sync::mpsc::channel::<gesture_source::Gesture>();
        gesture_source::spawn_mock(mock_tx);
        let nav = nav.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        // Poll the mock channel on the UI thread every 100ms.
        let mock_timer = slint::Timer::default();
        mock_timer.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(100),
            move || {
                while let Ok(g) = mock_rx.try_recv() {
                    let mut state = nav.lock().unwrap();
                    let _ = v2_nav::dispatch(&mut state, g);
                    drop(state);
                    if let Some(ui) = ui_weak.upgrade() {
                        let s = nav.lock().unwrap();
                        v2_nav::push_to_ui(&ui, &s);
                    }
                }
            },
        );
        // Leak the timer — it must outlive `main` to keep firing.
        Box::leak(Box::new(mock_timer));
    }

    // ---- Phase G — Option C idle tick (200ms cadence). ----
    // Calls nav.tick(5s); when it returns true the mode dropped to
    // Ambient and the grid fades out. Always re-pushes mode +
    // idle-progress so the countdown bar shrinks in real time.
    {
        let nav = nav.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let idle_timer = slint::Timer::default();
        idle_timer.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(200),
            move || {
                let mut s = match nav.lock() { Ok(s) => s, Err(_) => return };
                let _dismissed = s.tick(v2_nav::IDLE_THRESHOLD_SECS);
                let mode_i = s.mode.as_i32();
                let progress = s.idle_progress(v2_nav::IDLE_THRESHOLD_SECS);
                drop(s);
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_mode(mode_i);
                    ui.set_idle_progress(progress);
                }
            },
        );
        Box::leak(Box::new(idle_timer));
    }

    // ---- tile-selected callback (mouse click on a tile = Select) ----
    {
        let nav = nav.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_tile_selected(move |abs_idx| {
            let mut state = match nav.lock() { Ok(s) => s, Err(_) => return };
            // The Slint side emits an ABSOLUTE tile index (0..tiles.length).
            // Convert to (page, flat-in-page) before flipping context.
            let abs = abs_idx as usize;
            if abs >= state.tiles.len() {
                return;
            }
            state.current_page = (abs / v2_nav::PER_PAGE) as u32;
            state.focused_index_in_page = (abs % v2_nav::PER_PAGE) as u32;
            let _ = v2_nav::dispatch(&mut state, gesture_source::Gesture::Select);
            let device_id = state
                .focused_entry()
                .map(|t| t.device_id.clone())
                .unwrap_or_default();
            drop(state);
            if let Some(ui) = ui_weak.upgrade() {
                let s = nav.lock().unwrap();
                v2_nav::push_to_ui(&ui, &s);
                v2_nav::populate_detail_for_focused(&ui, &s);
                if !device_id.is_empty() {
                    drop(s);
                    ui.invoke_open_device_detail(SharedString::from(device_id.as_str()));
                    let s2 = nav.lock().unwrap();
                    v2_nav::populate_detail_for_focused(&ui, &s2);
                }
            }
            v2_nav::schedule_unlock(nav.clone(), Duration::from_millis(450));
        });
    }
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_tile_toggled(move |_idx| {
            // Quick-toggle from a tile click — wired through to device-toggled
            // when the tile is a Device kind.
            if let Some(_ui) = ui_weak.upgrade() {
                // TODO(spec §12 Q2): hook this to device-toggled when caller wants
                // tap-to-toggle without entering Detail.
            }
        });
    }

    let api = Arc::new(Api::new(&base, &token));
    let xiaomi_base = std::env::var("XIAOMI_BRIDGE_URL")
        .unwrap_or_else(|_| DEFAULT_XIAOMI_BRIDGE.to_string());
    let xiaomi = Arc::new(XiaomiBridge::new(&xiaomi_base));
    tracing::info!("Xiaomi bridge: {}", xiaomi_base);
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
    // Persisted state path — loaded on boot, updated after each
    // successful fetch. Lets the UI show the last-known device state
    // when the backend is offline.
    const LAST_STATE_PATH: &str = "/var/lib/smart_home/last_state.json";
    let _ = std::fs::create_dir_all("/var/lib/smart_home");
    let initial_state = std::fs::read_to_string(LAST_STATE_PATH)
        .ok()
        .and_then(|s| serde_json::from_str::<models::State>(&s).ok());
    let last_state: Arc<Mutex<Option<models::State>>> = Arc::new(Mutex::new(initial_state));
    // MJPEG cancel flag for the doorbell overlay — separate from the
    // camera-dialog one so opening/closing one doesn't kill the other.
    let doorbell_cam_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(false));
    // MJPEG cancel flag for the security-tab embedded camera. Starts
    // when the user flips to the security tab; stops when they flip
    // away. Separate from camera_cancel (camera-dialog) and
    // doorbell_cam_cancel (overlay) so their lifecycles don't interfere.
    let security_cam_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(true));
    // Second MJPEG cancel flag — MaixCam relay (localhost:8091) for the
    // secondary camera tile on the security tab. Lifecycle mirrors the
    // primary (`security_cam_cancel`): spawn on tab-enter, cancel on exit.
    let security_cam2_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(true));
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

    // ---- Ring device-command executor ----
    // Drains toggle / set-value commands the radial ring emits (the gesture
    // handler already applied the optimistic UI flip) and pushes them to the
    // backend gateway. Runs for the life of the process.
    {
        let api = api.clone();
        rt.spawn(async move {
            let mut rx = ring_cmd_rx;
            while let Some(cmd) = rx.recv().await {
                match cmd {
                    ring::RingCmd::Toggle(id) => {
                        if let Err(e) = api.toggle_device(&id).await {
                            tracing::warn!("ring toggle {}: {}", id, e);
                        }
                    }
                    ring::RingCmd::SetValue(id, v) => {
                        if let Err(e) = api.set_device_value(&id, v as f64).await {
                            tracing::warn!("ring set_value {} {}: {}", id, v, e);
                        }
                    }
                    ring::RingCmd::Collapse => {}
                }
            }
        });
    }

    // ---- UI callbacks (use runtime handle — callbacks fire on UI thread) ----
    // Every user-originating callback bumps `last_interaction` so the
    // idle timer resets whenever the user is actively using the app.
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let last_interaction = last_interaction.clone();
        let xiaomi_cb = xiaomi.clone();
        let ui_weak_toggle: Weak<AppWindow> = ui.as_weak();
        ui.on_device_toggled(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            let id = id.to_string();
            tracing::debug!("CLICK on_device_toggled id={}", id);
            if let Some(did) = id.strip_prefix("xiaomi:") {
                // Display devices (TV/monitor) have no remote power-on
                // via cloud and piid=1 is read-only, so tapping the
                // card should open the remote dialog instead of
                // firing a (likely unwanted) turn-off.
                if XiaomiBridge::is_display(did) {
                    if let Some(ui) = ui_weak_toggle.upgrade() {
                        if let Some((name, _icon, _ty, is_on, value, _unit, _room)) =
                            find_device_full(&ui, &id)
                        {
                            ui.set_tv_device_id(SharedString::from(id.clone()));
                            ui.set_tv_device_name(SharedString::from(name));
                            ui.set_tv_device_is_on(is_on);
                            ui.set_tv_volume(value);
                            ui.set_show_tv_dialog(true);
                        }
                    }
                    return;
                }
                let xi = xiaomi_cb.clone();
                let did = did.to_string();
                h.spawn(async move {
                    if let Err(e) = xi.toggle(&did).await {
                        tracing::warn!("xiaomi toggle {}: {}", did, e);
                    }
                });
                return;
            }
            let api = api.clone();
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
                if let Ok((state, _)) = api.fetch_state().await {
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
        let sec_cancel = security_cam_cancel.clone();
        let sec2_cancel = security_cam2_cancel.clone();
        // MaixCam relay URL — defaults to the local transcoder on :8091
        // (see /etc/systemd/system/maixcam-relay.service on board).
        // Env var lets you point at a different relay if you run one.
        let cam2_url: String = std::env::var("CAM2_URL")
            .unwrap_or_else(|_| "http://127.0.0.1:8091/stream".to_string());
        ui.on_tab_changed(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let id_str = id.to_string();
                ui.set_active_tab(id);
                if id_str == "security" {
                    // Primary camera — local CSI via cam-mjpeg on :8090.
                    if sec_cancel.load(Ordering::Relaxed) {
                        sec_cancel.store(false, Ordering::Relaxed);
                        let url = api_cb.cam_url().to_string();
                        let ui_weak_t = ui_weak.clone();
                        let c = sec_cancel.clone();
                        h_cb.spawn(async move {
                            camera::run_mjpeg(url, ui_weak_t, c).await;
                        });
                    }
                    // Secondary camera — MaixCam RTSP via local relay.
                    if sec2_cancel.load(Ordering::Relaxed) {
                        sec2_cancel.store(false, Ordering::Relaxed);
                        let url = cam2_url.clone();
                        let ui_weak_t = ui_weak.clone();
                        let c = sec2_cancel.clone();
                        h_cb.spawn(async move {
                            camera::run_mjpeg_cam2(url, ui_weak_t, c).await;
                        });
                    }
                } else {
                    // Leaving the security tab — cancel both cameras
                    // and reset online flags so a re-entry paints
                    // "OFFLINE" until the first frame lands.
                    sec_cancel.store(true, Ordering::Relaxed);
                    sec2_cancel.store(true, Ordering::Relaxed);
                    ui.set_camera_online(false);
                    ui.set_camera2_online(false);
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
            // Flip the enabled flag locally for instant feedback.
            if let Some(ui) = ui_weak.upgrade() {
                if let Some(model) = ui
                    .get_automations()
                    .as_any()
                    .downcast_ref::<VecModel<AutomationData>>()
                {
                    let mut target: Option<(usize, AutomationData)> = None;
                    for i in 0..model.row_count() {
                        if let Some(row) = model.row_data(i) {
                            if row.id.as_str() == id.as_str() {
                                target = Some((i, row));
                                break;
                            }
                        }
                    }
                    if let Some((i, mut row)) = target {
                        row.enabled = !row.enabled;
                        model.set_row_data(i, row);
                    }
                }
            }
            // Fire the PUT; next state push corrects any drift.
            let api = api.clone();
            let ui_weak_async = ui_weak.clone();
            let id_str = id.to_string();
            h.spawn(async move {
                // Read current enabled from UI (post-flip).
                let mut new_enabled = false;
                {
                    let ui_weak_async = ui_weak_async.clone();
                    let (tx, rx) = std::sync::mpsc::channel::<bool>();
                    let id_clone = id_str.clone();
                    let _ = slint::invoke_from_event_loop(move || {
                        if let Some(ui) = ui_weak_async.upgrade() {
                            if let Some(model) = ui
                                .get_automations()
                                .as_any()
                                .downcast_ref::<VecModel<AutomationData>>()
                            {
                                for i in 0..model.row_count() {
                                    if let Some(row) = model.row_data(i) {
                                        if row.id.as_str() == id_clone.as_str() {
                                            let _ = tx.send(row.enabled);
                                            return;
                                        }
                                    }
                                }
                            }
                            let _ = tx.send(false);
                        } else {
                            let _ = tx.send(false);
                        }
                    });
                    if let Ok(v) = rx.recv() {
                        new_enabled = v;
                    }
                }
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
                        // We don't have the raw type stored in DeviceData;
                        // infer from icon for the label. Fall back to "".
                        String::new(),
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
            tracing::debug!("CLICK on_open_device_detail id={}", device_id);
            if let Some(ui) = ui_weak.upgrade() {
                if let Some((name, icon, _ty_unused, is_on, value, unit, room_name)) =
                    find_device_full(&ui, device_id.as_str())
                {
                    // Infer type from Material Icon glyph char since
                    // DeviceData doesn't carry the raw backend type.
                    let ty = match icon.chars().next() {
                        Some(c) if c == icon_char("lightbulb_outline") => "light",
                        Some(c) if c == icon_char("ac_unit") => "ac",
                        Some(c) if c == icon_char("tv") => "tv",
                        Some(c) if c == icon_char("blinds") => "curtain",
                        Some(c) if c == icon_char("air") => "fan",
                        Some(c) if c == icon_char("speaker") => "speaker",
                        Some(c) if c == icon_char("lock_outline") => "lock",
                        Some(c) if c == icon_char("videocam_outlined") => "camera",
                        Some(c) if c == icon_char("bolt_outlined") => "plug",
                        Some(c) if c == icon_char("smart_toy_outlined") => "robot",
                        Some(c) if c == icon_char("water_drop_outlined") => "humi",
                        Some(c) if c == icon_char("opacity") => "water",
                        _ => "device",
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
        let xiaomi_cb = xiaomi.clone();
        let h = rt_handle.clone();
        ui.on_device_value_set(move |device_id, value| {
            let id = device_id.to_string();
            let v = value as f64;
            if let Some(did) = id.strip_prefix("xiaomi:") {
                let xi = xiaomi_cb.clone();
                let did = did.to_string();
                h.spawn(async move {
                    if let Err(e) = xi.set_value(&did, v as i64).await {
                        tracing::warn!("xiaomi set_value {} = {}: {}", did, v, e);
                    }
                });
                return;
            }
            let api = api.clone();
            h.spawn(async move {
                if let Err(e) = api.set_device_value(&id, v).await {
                    tracing::warn!("set_value {}: {}", id, e);
                }
            });
        });
    }

    // Generic device command (TV key, AC mode/fan). Xiaomi TV/monitor
    // IDs (`xiaomi:<did>`) route to the cloud bridge; everything else
    // falls through to the Pi5 backend.
    {
        let api = api.clone();
        let xiaomi_cb = xiaomi.clone();
        let h = rt_handle.clone();
        ui.on_device_command(move |device_id, cmd| {
            let id = device_id.to_string();
            let c = cmd.to_string();
            tracing::debug!("CLICK on_device_command id={} cmd={}", id, c);
            if let Some(did) = id.strip_prefix("xiaomi:") {
                let xi = xiaomi_cb.clone();
                let did = did.to_string();
                h.spawn(async move {
                    if let Err(e) = xi.remote_key(&did, &c).await {
                        tracing::warn!("xiaomi remote {} {}: {}", did, c, e);
                    }
                });
                return;
            }
            let api = api.clone();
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
            tracing::debug!("CLICK on_open_tv_remote id={}", device_id);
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
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak_inner.upgrade() {
                                    ui.set_ble_detail_connected(connected);
                                    ui.set_ble_rx_count(rx as i32);
                                    ui.set_ble_tx_count(tx as i32);
                                    ui.set_ble_last_rx_hex(SharedString::from(last.as_str()));
                                    ui.set_ble_messages(ModelRc::new(VecModel::from(msgs)));
                                    // If the user closed the dialog, stop the loop.
                                    if !ui.get_show_ble_dialog() {
                                        // Signal the async loop.
                                    }
                                }
                            });
                            // Check the visibility flag from the UI thread via a quick
                            // synchronous channel. Simpler: check the cancel arc.
                            // We break when the UI flag is false.
                            let ui_weak_check = ui_weak_t.clone();
                            let (tx_c, rx_c) = std::sync::mpsc::channel::<bool>();
                            let _ = slint::invoke_from_event_loop(move || {
                                if let Some(ui) = ui_weak_check.upgrade() {
                                    let _ = tx_c.send(ui.get_show_ble_dialog());
                                } else {
                                    let _ = tx_c.send(false);
                                }
                            });
                            if let Ok(false) = rx_c.recv() {
                                break;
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
    let camera_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(false));
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        let api = api.clone();
        let h = rt_handle.clone();
        let cancel = camera_cancel.clone();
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
            // Spawn the MJPEG task; set cancel=false first.
            cancel.store(false, Ordering::Relaxed);
            let url = api.cam_url().to_string();
            let ui_weak_t = ui_weak.clone();
            let c = cancel.clone();
            h.spawn(async move {
                camera::run_mjpeg(url, ui_weak_t, c).await;
            });
        });
    }
    {
        let cancel = camera_cancel.clone();
        ui.on_close_camera(move || {
            cancel.store(true, Ordering::Relaxed);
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
        let cancel = doorbell_cam_cancel.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_answered(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            cancel.store(true, Ordering::Relaxed);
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
        let cancel = doorbell_cam_cancel.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_unlocked(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            // Find the first lock device (icon is 🔒) in the current
            // rooms model.
            let mut lock_id: Option<String> = None;
            if let Some(ui) = ui_weak.upgrade() {
                let rooms = ui.get_rooms();
                'outer: for i in 0..rooms.row_count() {
                    if let Some(room) = rooms.row_data(i) {
                        let devs = room.devices.clone();
                        for j in 0..devs.row_count() {
                            if let Some(d) = devs.row_data(j) {
                                if d.icon.chars().next() == Some(icon_char("lock_outline")) {
                                    lock_id = Some(d.id.to_string());
                                    break 'outer;
                                }
                            }
                        }
                    }
                }
            }
            cancel.store(true, Ordering::Relaxed);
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
        let cancel = doorbell_cam_cancel.clone();
        let last_interaction = last_interaction.clone();
        ui.on_doorbell_dismissed(move || {
            *last_interaction.lock().unwrap() = Instant::now();
            cancel.store(true, Ordering::Relaxed);
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_show_doorbell_overlay(false);
            }
        });
    }

    // (tokio runtime already set up above as `rt`)
    let (tx, mut rx) = mpsc::channel::<()>(16);

    // WS listener (Phase 10 — also drains dynamic-protocol frames).
    let (frame_tx, mut frame_rx) = mpsc::channel::<api::DynamicFrame>(64);
    {
        let api = api.clone();
        let tx = tx.clone();
        let frame_tx = frame_tx.clone();
        rt.spawn(async move { api.ws_loop_v2(tx, Some(frame_tx)).await });
    }

    // Dynamic-protocol consumer — applies inventory / added / removed /
    // changed events directly to the v2 NavState. Runs on a tokio task
    // and dispatches UI updates via invoke_from_event_loop.
    {
        let nav = nav.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        rt.spawn(async move {
            while let Some(frame) = frame_rx.recv().await {
                match frame {
                    api::DynamicFrame::Inventory(devs) => {
                        // Phase 10 backend emits an inventory frame at WS
                        // connect time BEFORE the hello frame populates the
                        // store-derived ArSnapshot — but _project_inventory()
                        // returns devices=[] at that instant. Treat an empty
                        // inventory as a noop so we don't blow away the real
                        // 17-device list that apply_state() builds from
                        // /api/state. Future inventory frames carrying a real
                        // device list (e.g. after a mass MQTT join) still go
                        // through the replace path.
                        if devs.is_empty() {
                            tracing::debug!("dynamic: skip empty inventory frame");
                            continue;
                        }
                        let ui_weak = ui_weak.clone();
                        let nav = nav.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                // Inventory replace: rebuild device portion only.
                                // Easier path: nudge a state refresh via the apply_state
                                // pipeline — the dynamic protocol's roster will match.
                                // Here we directly synthesize TileEntry rows so the
                                // grid updates instantly without waiting for /api/state.
                                let mut state = nav.lock().unwrap();
                                let mut tiles: Vec<v2_nav::TileEntry> = devs
                                    .iter()
                                    .map(|d| v2_nav::TileEntry {
                                        kind: v2_nav::TileKind::Device,
                                        device_id: d.id.clone(),
                                        name: d.name.clone(),
                                        icon_glyph: glyph_str(dev_icon(&d.ty, &d.id)),
                                        state_text: if d.on { "已开启" } else { "已关闭" }.to_string(),
                                        value_text: if !d.value_label.is_empty() {
                                            d.value_label.clone()
                                        } else if d.value > 0.0 {
                                            format!("{}{}", d.value.round() as i64, d.unit)
                                        } else { String::new() },
                                        room_hint: d.room_id.clone(),
                                        is_on: d.on,
                                        is_unreachable: false,
                                        is_loading: false,
                                        is_scene: false,
                                        is_special: false,
                                        is_wide: false,
                                        type_chip: d.ty.clone(),
                                    })
                                    .collect();
                                // Preserve non-device tiles (special tiles).
                                tiles.extend(
                                    state.tiles.iter()
                                        .filter(|t| t.kind != v2_nav::TileKind::Device)
                                        .cloned()
                                );
                                v2_nav::replace_tiles(&mut state, tiles);
                                v2_nav::push_to_ui(&ui, &state);
                                v2_nav::push_tiles_to_ui(&ui, &state);
                            }
                        });
                    }
                    api::DynamicFrame::DeviceAdded(d) => {
                        let ui_weak = ui_weak.clone();
                        let nav = nav.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                let mut state = nav.lock().unwrap();
                                let entry = v2_nav::TileEntry {
                                    kind: v2_nav::TileKind::Device,
                                    device_id: d.id.clone(),
                                    name: d.name.clone(),
                                    icon_glyph: glyph_str(dev_icon(&d.ty, &d.id)),
                                    state_text: if d.on { "已开启" } else { "已关闭" }.to_string(),
                                    value_text: if !d.value_label.is_empty() {
                                        d.value_label.clone()
                                    } else { String::new() },
                                    room_hint: d.room_id.clone(),
                                    is_on: d.on,
                                    is_unreachable: false,
                                    is_loading: false,
                                    is_scene: false,
                                    is_special: false,
                                    is_wide: false,
                                    type_chip: d.ty.clone(),
                                };
                                v2_nav::add_device(&mut state, entry);
                                v2_nav::push_to_ui(&ui, &state);
                                v2_nav::push_tiles_to_ui(&ui, &state);
                            }
                        });
                    }
                    api::DynamicFrame::DeviceRemoved(id) => {
                        let ui_weak = ui_weak.clone();
                        let nav = nav.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                let mut state = nav.lock().unwrap();
                                v2_nav::remove_device(&mut state, &id);
                                v2_nav::push_to_ui(&ui, &state);
                                v2_nav::push_tiles_to_ui(&ui, &state);
                            }
                        });
                    }
                    api::DynamicFrame::DeviceChanged { device_id, on, value, value_label } => {
                        let ui_weak = ui_weak.clone();
                        let nav = nav.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                let mut state = nav.lock().unwrap();
                                v2_nav::mutate_device(&mut state, &device_id, on, value, &value_label);
                                v2_nav::push_tiles_to_ui(&ui, &state);
                            }
                        });
                    }
                    api::DynamicFrame::Other => {}
                }
            }
        });
    }

    // Xiaomi bridge poll loop — prop snapshots every 10s.
    {
        let xi = xiaomi.clone();
        rt.spawn(async move { (*xi).clone().poll_loop().await });
    }

    // Safety tick: kick the state-refresh loop every 10s so the UI
    // still repaints (with xiaomi room injected, using last_state
    // fallback) even if the Pi5 backend is briefly unreachable or
    // the WS connection stalls.
    {
        let tx = tx.clone();
        rt.spawn(async move {
            let mut ticker = tokio::time::interval(Duration::from_secs(10));
            ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
            loop {
                ticker.tick().await;
                let _ = tx.send(()).await;
            }
        });
    }

    // Main state fetch loop (triggered by WS pushes)
    {
        let api = api.clone();
        let ui_weak = ui.as_weak();
        let last_activity_id = last_activity_id.clone();
        let last_doorbell_id = last_doorbell_id.clone();
        let doorbell_cancel = doorbell_cam_cancel.clone();
        let cam_url = api.cam_url().to_string();
        let rt_handle_inner = rt_handle.clone();
        let last_state_inner = last_state.clone();
        let xiaomi_inner = xiaomi.clone();
        let nav_inner = nav.clone();
        rt.spawn(async move {
            let _ = tx.send(()).await;
            while rx.recv().await.is_some() {
                // Try Pi5 fetch; if it fails, fall back to the last
                // cached state so the xiaomi room still gets injected
                // and the UI keeps working.
                let pi5_ok;
                let mut state: models::State = match api.fetch_state().await {
                    Ok((s, raw)) => {
                        pi5_ok = true;
                        // Persist the raw JSON so the UI has something
                        // to show after a reboot when the backend is offline.
                        let _ = std::fs::write(LAST_STATE_PATH, &raw);
                        s
                    }
                    Err(e) => {
                        tracing::warn!("fetch /api/state: {}", e);
                        pi5_ok = false;
                        last_state_inner
                            .lock()
                            .unwrap()
                            .clone()
                            .unwrap_or_default()
                    }
                };
                if let Some(room) = xiaomi_inner.room_snapshot().await {
                    tracing::debug!(
                        "xiaomi room injected: {} devices",
                        room.devices.len()
                    );
                    state.rooms.retain(|r| r.id != "room_xiaomi");
                    state.rooms.push(room);
                }
                {
                    let ui_weak_outer = ui_weak.clone();
                    let last_activity_id = last_activity_id.clone();
                    let last_doorbell_id = last_doorbell_id.clone();
                    let doorbell_cancel_inner = doorbell_cancel.clone();
                    let cam_url_inner = cam_url.clone();
                    let rt_handle_cb = rt_handle_inner.clone();
                    let last_state_cb = last_state_inner.clone();
                    let nav_cb = nav_inner.clone();
                    let _ = slint::invoke_from_event_loop(move || {
                        if let Some(ui) = ui_weak_outer.upgrade() {
                            ui.set_online(pi5_ok);
                            ui.set_gateway_online(pi5_ok);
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
                                    // Kick off MJPEG stream feeding the
                                    // doorbell overlay's frame property.
                                    doorbell_cancel_inner.store(false, Ordering::Relaxed);
                                    let url = cam_url_inner.clone();
                                    let ui_weak_mjpeg = ui_weak_for_cb.clone();
                                    let c = doorbell_cancel_inner.clone();
                                    rt_handle_cb.spawn(async move {
                                        camera::run_mjpeg_doorbell(url, ui_weak_mjpeg, c)
                                            .await;
                                    });
                                    // 15s auto-dismiss.
                                    let ui_auto = ui_weak_for_cb.clone();
                                    let c_auto = doorbell_cancel_inner.clone();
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
                                // v2 Big Picture: rebuild flat tile model
                                // (devices + scenes + special tiles + sensor)
                                // from the same state snapshot.
                                rebuild_v2_tiles(&ui, &state, &*nav_cb);
                                // Cache for room-selected callback to
                                // re-derive current-devices instantly.
                                *last_state_cb.lock().unwrap() = Some(state);
                        }
                    });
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
