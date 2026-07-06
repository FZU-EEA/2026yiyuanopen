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
#![allow(dead_code)]

mod api;
mod camera;
mod icons;
mod models;

use api::{Api, WsEvent};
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

// Backend runs on the board itself now — the Slint UI and the FastAPI
// backend share the board, so they talk over loopback. The Raspberry
// Pi is no longer part of the deployment. Override with BACKEND_URL.
const DEFAULT_BACKEND: &str = "http://127.0.0.1:8765";
const DEFAULT_SENSOR: &str = "http://106.126.2.127:5000"; // cloud upload_server

/// Convert a Material Icon char into a SharedString for Slint.
fn glyph(c: char) -> SharedString {
    let mut buf = [0u8; 4];
    SharedString::from(c.encode_utf8(&mut buf) as &str)
}

/// Device-type → color hue index (0-7), mapped to Theme color family in
/// the .slint side (device-tile / favorite-tile `dev-accent`). Gives each
/// device family its own color so the home grid reads as multi-color
/// rather than a single accent. 0=accent 1=warm 2=teal 3=purple 4=green
/// 5=mint 6=rose 7=gold.
fn dev_hue(ty: &str) -> i32 {
    match ty {
        "light" | "lamp" => 1,                       // warm (amber)
        "ac" | "aircon" | "fan" => 2,                // teal (cool)
        "curtain" | "blind" | "robot" => 3,          // purple
        "lock" | "door" | "sensor" => 4,             // green
        "humi" | "humidifier" | "water" => 5,        // mint
        "heater" | "kettle" => 6,                    // rose (warm/hot)
        _ => 0,                                       // tv/speaker/plug/camera → accent blue
    }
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
                hue: dev_hue(&d.r#type),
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
                    hue: dev_hue(&d.r#type),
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
                hue: dev_hue(&d.r#type),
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
// ---- 毫米波雷达: 米坐标 -> 640x480 图内像素 + 调色 + 静态网格 ----
const MMW_OX: f32 = 320.0;
const MMW_OY: f32 = 24.0;
const MMW_PPM: f32 = 42.0;

fn mm_to_px(x: f32, y: f32) -> (f32, f32) {
    (MMW_OX + x * MMW_PPM, MMW_OY + y * MMW_PPM)
}

fn mmw_color(id: i64, inside: bool) -> (u8, u8, u8) {
    if !inside {
        return (0x88, 0x88, 0x88);
    }
    const C: [(u8, u8, u8); 6] = [
        (0xE7, 0x4C, 0x3C), (0x2E, 0xCC, 0x71), (0x34, 0x98, 0xDB),
        (0xF3, 0x9C, 0x12), (0x9B, 0x59, 0xB6), (0x1A, 0xBC, 0x9C),
    ];
    C[(id - 1).rem_euclid(6) as usize]
}

/// 静态网格(距离环 ±60° + 角度线 + 手册有效范围多边形)的 SVG path commands(360x270)。
fn mmw_grid() -> String {
    let d2r = std::f32::consts::PI / 180.0;
    let mut s = String::new();
    for r in 1..=8 {
        let mut first = true;
        let mut d = -60.0_f32;
        while d <= 60.001 {
            let a = d * d2r;
            let (px, py) = mm_to_px((r as f32) * a.sin(), (r as f32) * a.cos());
            s.push_str(if first { "M " } else { "L " });
            first = false;
            s.push_str(&format!("{:.1} {:.1} ", px, py));
            d += 5.0;
        }
    }
    let (ox, oy) = mm_to_px(0.0, 0.0);
    let mut d = -60.0_f32;
    while d <= 60.001 {
        let a = d * d2r;
        let (px, py) = mm_to_px(8.0 * a.sin(), 8.0 * a.cos());
        s.push_str(&format!("M {:.1} {:.1} L {:.1} {:.1} ", ox, oy, px, py));
        d += 20.0;
    }
    let cov = [(-60.0_f32, 3.3_f32), (-45.0, 4.7), (-30.0, 5.8), (-15.0, 7.0),
               (0.0, 7.6), (15.0, 7.0), (30.0, 5.8), (45.0, 4.7), (60.0, 3.3)];
    s.push_str(&format!("M {:.1} {:.1} ", ox, oy));
    for (ang, r) in cov.iter() {
        let a = ang * d2r;
        let (px, py) = mm_to_px(r * a.sin(), r * a.cos());
        s.push_str(&format!("L {:.1} {:.1} ", px, py));
    }
    s.push_str("Z ");
    s
}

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
            id: SharedString::from("lidar"),
            name: SharedString::from("雷达"),
            icon_char: glyph(icon_char("blur_on")),
        },
        BottomNavItem {
            id: SharedString::from("mmwave"),
            name: SharedString::from("毫米波"),
            icon_char: glyph(icon_char("wifi_tethering")),
        },
        BottomNavItem {
            id: SharedString::from("presence"),
            name: SharedString::from("在场"),
            icon_char: glyph(icon_char("person")),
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

/// Convert backend device list into the Slint model rows.
fn xiaomi_rows(devices: &[models::XiaomiDevice]) -> Vec<XiaomiDeviceData> {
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

/// Pull the latest 米家 device list from the backend and push it into
/// the UI model.  Called from the WS dispatch loop on
/// `WsEvent::XiaomiChanged` (was a separate poll loop pre-Phase 8).
fn refresh_xiaomi_ui(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        match api.list_xiaomi().await {
            Ok(env) => {
                tracing::debug!("xiaomi: {} device(s)", env.devices.len());
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = ui_weak.upgrade() {
                        let rows = xiaomi_rows(&env.devices);
                        ui.set_xiaomi_devices(ModelRc::new(VecModel::from(rows)));
                        ui.set_xiaomi_bridge_online(true);
                    }
                });
            }
            Err(e) => {
                tracing::warn!("xiaomi /api/xiaomi/devices: {}", e);
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = ui_weak.upgrade() {
                        ui.set_xiaomi_bridge_online(false);
                    }
                });
            }
        }
    });
}

/// Build the Slint per-strip model rows for one lamp.
///
/// The per-strip dialog expects exactly 5 rows. If the device echoed
/// fewer (older firmware, or a partial payload) the list is left empty
/// so the dialog shows its "firmware unsupported" note rather than a
/// half-populated UI.
fn mqtt_strip_rows(strips: &[models::StripState]) -> Vec<MqttStripData> {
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
/// and the open per-strip dialog instantly.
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
fn mqtt_rows(lamps: &[models::Lamp]) -> Vec<MqttLampData> {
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

/// Pull the latest DSLamp set + broker status from the backend and
/// push them into the MQTT-tab model.  Called from the WS dispatch
/// loop on `WsEvent::LampsChanged`.
fn refresh_mqtt_ui(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        let env = match api.list_lamps().await {
            Ok(env) => env,
            Err(e) => {
                tracing::warn!("/api/lamps: {}", e);
                return;
            }
        };
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_mqtt_broker_address(SharedString::from(env.broker.as_str()));
                ui.set_mqtt_broker_status(SharedString::from(env.status.as_str()));
                let rows = mqtt_rows(&env.lamps);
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
    });
}

/// Build the Slint scan-list model rows from a backend WiFi list.
fn wifi_rows(nets: &[models::WifiNetwork]) -> Vec<WifiNetworkData> {
    nets.iter()
        .map(|n| WifiNetworkData {
            ssid: SharedString::from(n.ssid.as_str()),
            signal: n.signal as i32,
            secured: n.secured,
            active: n.active,
        })
        .collect()
}

/// Push the current WiFi status into the Settings-tab model.  Called
/// from the WS dispatch loop on `WsEvent::WifiChanged`.
fn refresh_wifi_status(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        let status = api.wifi_status().await.unwrap_or_default();
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_wifi_radio_on(status.radio_on);
                ui.set_wifi_ssid(SharedString::from(status.ssid.as_str()));
                ui.set_wifi_ip(SharedString::from(status.ip.as_str()));
            }
        });
    });
}

/// Run one WiFi scan (backend-side) and push the result into the
/// `wifi-networks` model, toggling `wifi-scanning` around the call.
fn refresh_wifi_scan(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        {
            let ui_weak = ui_weak.clone();
            let _ = slint::invoke_from_event_loop(move || {
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_wifi_scanning(true);
                }
            });
        }
        let nets = api.wifi_scan().await;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_wifi_scanning(false);
                match nets {
                    Ok(env) => {
                        let rows = wifi_rows(&env.networks);
                        ui.set_wifi_networks(ModelRc::new(VecModel::from(rows)));
                    }
                    Err(e) => tracing::warn!("wifi scan: {}", e),
                }
            }
        });
    });
}

/// Build the Slint scan-list model rows from a backend Bluetooth list.
fn bt_rows(devs: &[models::BluetoothDevice]) -> Vec<BtDeviceData> {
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
/// model.  Called from the WS dispatch loop on
/// `WsEvent::BluetoothChanged`.  Also fetches the paired list once to
/// populate the "N paired" summary row.
fn refresh_bt_status(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        let status = api.bt_status().await.unwrap_or_default();
        let paired = api.bt_paired().await
            .map(|e| e.devices.len() as i32)
            .unwrap_or(0);
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_bt_powered(status.powered);
                ui.set_bt_controller_name(SharedString::from(status.name.as_str()));
                ui.set_bt_paired_count(paired);
            }
        });
    });
}

/// Run one Bluetooth scan (backend-side) and push the result into the
/// `bt-devices` model, toggling `bt-scanning` around the call.
fn refresh_bt_scan(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        {
            let ui_weak = ui_weak.clone();
            let _ = slint::invoke_from_event_loop(move || {
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_bt_scanning(true);
                }
            });
        }
        let devs = api.bt_scan().await;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_bt_scanning(false);
                match devs {
                    Ok(env) => {
                        let rows = bt_rows(&env.devices);
                        ui.set_bt_devices(ModelRc::new(VecModel::from(rows)));
                    }
                    Err(e) => tracing::warn!("bluetooth scan: {}", e),
                }
            }
        });
    });
}

/// Build the Slint scan-list model rows from a backend BLE lamp list.
fn ble_rows(devs: &[models::BleProvDevice]) -> Vec<BleLampData> {
    devs.iter()
        .map(|d| BleLampData {
            addr: SharedString::from(d.addr.as_str()),
            name: SharedString::from(d.name.as_str()),
            rssi: d.rssi,
            suffix: SharedString::from(d.suffix.as_str()),
        })
        .collect()
}

/// Run one BLE scan (board-side, bleak) and push the discovered DSLamps
/// into the `ble-lamps` model, toggling `ble-scanning` around the call.
fn refresh_ble_scan(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        {
            let ui_weak = ui_weak.clone();
            let _ = slint::invoke_from_event_loop(move || {
                if let Some(ui) = ui_weak.upgrade() {
                    ui.set_ble_scanning(true);
                }
            });
        }
        let devs = api.ble_scan().await;
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_ble_scanning(false);
                match devs {
                    Ok(env) => {
                        let rows = ble_rows(&env.devices);
                        ui.set_ble_lamps(ModelRc::new(VecModel::from(rows)));
                    }
                    Err(e) => tracing::warn!("ble scan: {}", e),
                }
            }
        });
    });
}

/// Pull /api/sensor/ec200u and push the result into the EC card +
/// ASR text model.  Called from the WS dispatch loop on
/// `WsEvent::EcMetricsChanged` and `WsEvent::AsrChanged`.
fn refresh_ec200u(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        let reading = match api.sensor_ec200u().await {
            Ok(r) => r,
            Err(e) => {
                tracing::debug!("/api/sensor/ec200u: {}", e);
                return;
            }
        };
        let metrics = ec_metrics_from_sensor(&reading.latest);
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_ec_has_data(reading.has_data);
                ui.set_ec_metrics(ModelRc::new(VecModel::from(metrics)));
                if !reading.asr.is_empty() {
                    ui.set_asr_text(SharedString::from(reading.asr.as_str()));
                }
            }
        });
    });
}

/// 拉 EC200U 碰撞报警配置(enabled/threshold/emergency)→ 采集页控制卡。
fn refresh_ec_alarm(h: tokio::runtime::Handle, api: Arc<Api>, ui_weak: Weak<AppWindow>) {
    h.spawn(async move {
        let (enabled, threshold, number) = match api.fetch_ec_alert().await {
            Ok(t) => t,
            Err(e) => {
                tracing::debug!("/api/ec/alert: {}", e);
                return;
            }
        };
        let _ = slint::invoke_from_event_loop(move || {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_ec_alarm_on(enabled);
                ui.set_ec_threshold(threshold as f32);
                ui.set_ec_emergency(SharedString::from(number.as_str()));
            }
        });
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
    // SENSOR_URL is now consumed by the Python backend
    // (drivers/ec200u_sensor.py); kept here only for the launch log so
    // operators can sanity-check what the backend is configured for.
    let sensor_base =
        std::env::var("SENSOR_URL").unwrap_or_else(|_| DEFAULT_SENSOR.to_string());
    tracing::info!("Backend: {}, Sensor (proxied via backend): {}", base, sensor_base);

    // Material Icons font is bundled via `import "../assets/
    // MaterialIcons-Regular.otf";` in ui/main.slint, so the Slint
    // compiler embeds it at build time — no runtime registration
    // needed (the public `register_font_*` API was removed in 1.16
    // in favor of the bundle path + fontique collection).

    let ui = AppWindow::new()?;
    init_bottom_nav(&ui);
    ui.set_mmwave_grid_commands(SharedString::from(mmw_grid()));   // 毫米波静态网格算一次
    update_lock_palette(&ui);
    let api = Arc::new(Api::new(&base));
    // Phase 8 — the four UI-side integration clients (xiaomi/mqtt/wifi/
    // bluetooth) have been folded into the FastAPI backend.  The UI now
    // talks to a single endpoint via `api`; every callback that used to
    // grab `api.clone()` / `api.clone()` etc. clones
    // `api` instead.  The MQTT broker address + status are pulled from
    // /api/lamps and rendered by refresh_mqtt_ui on each WS push.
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
    // MJPEG cancel flag for the doorbell overlay — separate from the
    // camera-dialog one so opening/closing one doesn't kill the other.
    let doorbell_cam_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(false));
    // MJPEG cancel flag for the security-tab embedded camera. Starts
    // when the user flips to the security tab; stops when they flip
    // away. Separate from camera_cancel (camera-dialog) and
    // doorbell_cam_cancel (overlay) so their lifecycles don't interfere.
    let security_cam_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(true));
    // MJPEG cancel flag for the LiDAR point-cloud (雷达) tab — same
    // start-on-enter / stop-on-leave lifecycle as the security camera.
    let lidar_cancel: Arc<AtomicBool> = Arc::new(AtomicBool::new(true));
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
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak = ui.as_weak();
        ui.on_ec_toggle_alarm(move |on| {
            let api = api.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                let _ = api.ec_set_alert_enabled(on).await;
                refresh_ec_alarm(h2, api, ui_weak);
            });
        });
    }
    {
        let api = api.clone();
        let h = rt_handle.clone();
        let ui_weak = ui.as_weak();
        ui.on_ec_set_threshold(move |v| {
            let api = api.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                let _ = api.ec_set_threshold(v as f64).await;
                refresh_ec_alarm(h2, api, ui_weak);
            });
        });
    }
    {
        let api = api.clone();
        let h = rt_handle.clone();
        ui.on_ec_tts(move |text| {
            let api = api.clone();
            let text = text.to_string();
            h.spawn(async move {
                let _ = api.ec_tts(&text).await;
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
        let lid_cancel = lidar_cancel.clone();
        ui.on_tab_changed(move |id| {
            *last_interaction.lock().unwrap() = Instant::now();
            if let Some(ui) = ui_weak.upgrade() {
                let id_str = id.to_string();
                ui.set_active_tab(id);
                if id_str == "security" {
                    // Only spawn a task if the previous one has
                    // already been cancelled (or was never started).
                    // `load(Relaxed) == true` means cancelled/idle.
                    if sec_cancel.load(Ordering::Relaxed) {
                        sec_cancel.store(false, Ordering::Relaxed);
                        let url = api_cb.cam_url().to_string();
                        let ui_weak_t = ui_weak.clone();
                        let c = sec_cancel.clone();
                        h_cb.spawn(async move {
                            camera::run_mjpeg(url, ui_weak_t, c).await;
                        });
                    }
                } else {
                    // Leaving the security tab — tell the task to
                    // stop at its next cancel-check and flip the
                    // online flag off so a re-entry paints "offline"
                    // until the first frame lands.
                    sec_cancel.store(true, Ordering::Relaxed);
                    ui.set_camera_online(false);
                }
                // LiDAR (雷达) tab — start the BEV MJPEG task on entry,
                // cancel on exit. Mirrors the security-camera lifecycle.
                if id_str == "lidar" {
                    if lid_cancel.load(Ordering::Relaxed) {
                        lid_cancel.store(false, Ordering::Relaxed);
                        let ui_weak_t = ui_weak.clone();
                        let c = lid_cancel.clone();
                        h_cb.spawn(async move {
                            camera::run_mjpeg_lidar(
                                "http://127.0.0.1:8091/stream".to_string(),
                                ui_weak_t,
                                c,
                            )
                            .await;
                        });
                    }
                } else {
                    lid_cancel.store(true, Ordering::Relaxed);
                    ui.set_lidar_online(false);
                }
            }
        });
    }

    // LiDAR BEV pan/zoom/reset: send tiny UDP datagrams to the BEV server's
    // control port (127.0.0.1:6690), NOT HTTP. A fast drag fires ~30 msgs/sec;
    // per-request HTTP threads on the Python side starved its render loop under
    // the GIL, whereas a UDP recv in the worker's own select loop is free. The
    // server re-projects the cloud (true zoom/pan, not raster scaling).
    // Fire-and-forget — a dropped datagram just skips one pan increment.
    {
        use std::net::UdpSocket;
        let sock = UdpSocket::bind("0.0.0.0:0").ok();
        if let Some(ref s) = sock {
            let _ = s.connect("127.0.0.1:6690");
        }
        let sock = std::rc::Rc::new(sock);
        let s_pan = sock.clone();
        ui.on_lidar_pan(move |fx, fy| {
            if let Some(s) = &*s_pan {
                let _ = s.send(format!("p {:.5} {:.5}", fx, fy).as_bytes());
            }
        });
        let s_zoom = sock.clone();
        ui.on_lidar_zoom(move |f| {
            if let Some(s) = &*s_zoom {
                let _ = s.send(format!("z {:.4}", f).as_bytes());
            }
        });
        let s_reset = sock.clone();
        ui.on_lidar_reset(move || {
            if let Some(s) = &*s_reset {
                let _ = s.send(b"r");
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

    // 米家: toggle a Xiaomi device on/off. Optimistic — the next poll
    // (`spawn_xiaomi_poll`) corrects any drift in ~5s.
    {
        let mi = api.clone();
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
                if let Err(e) = mi.xiaomi_toggle(&did, want_on).await {
                    tracing::warn!("xiaomi toggle {}: {}", did, e);
                }
            });
        });
    }
    // 米家: TV-remote-style key for a remote-capable Xiaomi device.
    {
        let mi = api.clone();
        let h = rt_handle.clone();
        let last_interaction = last_interaction.clone();
        ui.on_xiaomi_remote_key(move |did, key| {
            *last_interaction.lock().unwrap() = Instant::now();
            let mi = mi.clone();
            let did = did.to_string();
            let key = key.to_string();
            h.spawn(async move {
                if let Err(e) = mi.xiaomi_action(&did, &key).await {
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
        let mc = api.clone();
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
                if let Err(e) = mc.lamp_set_power(&suffix, want_on).await {
                    tracing::warn!("mqtt lamp {} power: {}", suffix, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's brightness (0..1).
    {
        let mc = api.clone();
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
                if let Err(e) = mc.lamp_set_brightness(&suffix, b as f64).await {
                    tracing::warn!("mqtt lamp {} brightness: {}", suffix, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's light effect.
    {
        let mc = api.clone();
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
                if let Err(e) = mc.lamp_set_effect(&suffix, &effect).await {
                    tracing::warn!("mqtt lamp {} effect {}: {}", suffix, effect, e);
                }
            });
        });
    }
    // MQTT: set a DSLamp's static colour.
    {
        let mc = api.clone();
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
                if let Err(e) = mc.lamp_set_color(&suffix, rgb).await {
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
        let mc = api.clone();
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
                        mc.lamp_strip_power(&suffix, idx as u8, want_on).await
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
        let mc = api.clone();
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
                        .lamp_strip_brightness(&suffix, idx as u8, b as f64)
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
        let mc = api.clone();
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
                        mc.lamp_strip_effect(&suffix, idx as u8, &effect).await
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
        let mc = api.clone();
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
                        mc.lamp_strip_color(&suffix, idx as u8, rgb).await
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
        let wc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_scan_requested(move || {
            refresh_wifi_scan(h.clone(), wc.clone(), ui_weak.clone());
        });
    }
    // WiFi: turn the radio on/off.
    {
        let wc = api.clone();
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
                if let Err(e) = wc.wifi_set_radio(on).await {
                    tracing::warn!("wifi radio {}: {}", on, e);
                }
                refresh_wifi_status(h2.clone(), wc.clone(), ui_weak);
            });
        });
    }
    // WiFi: connect to an open (un-secured) network.
    {
        let wc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_connect_open(move |ssid| {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let ssid = ssid.to_string();
            h.spawn(async move {
                if let Err(e) = wc.wifi_connect(&ssid, "").await {
                    tracing::warn!("wifi connect (open) {}: {}", ssid, e);
                }
                refresh_wifi_status(h2.clone(), wc.clone(), ui_weak);
            });
        });
    }
    // WiFi: connect to a secured network with the passphrase entered
    // through the on-screen keyboard.
    {
        let wc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_connect_secured(move |ssid, password| {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let ssid = ssid.to_string();
            let password = password.to_string();
            h.spawn(async move {
                if let Err(e) = wc.wifi_connect(&ssid, &password).await {
                    tracing::warn!("wifi connect {}: {}", ssid, e);
                }
                refresh_wifi_status(h2.clone(), wc.clone(), ui_weak);
            });
        });
    }
    // WiFi: disconnect the active connection.
    {
        let wc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_wifi_disconnect_requested(move || {
            let wc = wc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                if let Err(e) = wc.wifi_disconnect().await {
                    tracing::warn!("wifi disconnect: {}", e);
                }
                refresh_wifi_status(h2.clone(), wc.clone(), ui_weak);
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
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_scan_requested(move || {
            refresh_bt_scan(h.clone(), bc.clone(), ui_weak.clone());
        });
    }
    // Bluetooth: turn the controller power on/off.
    {
        let bc = api.clone();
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
                if let Err(e) = bc.bt_set_power(on).await {
                    tracing::warn!("bluetooth power {}: {}", on, e);
                }
                refresh_bt_status(h2.clone(), bc.clone(), ui_weak);
            });
        });
    }
    // Bluetooth: pair with an un-paired device (BlueZ auto-connects
    // after a successful pair).
    {
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_device_pair(move |mac| {
            let bc = bc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let mac = mac.to_string();
            h.spawn(async move {
                if let Err(e) = bc.bt_pair(&mac).await {
                    tracing::warn!("bluetooth pair {}: {}", mac, e);
                }
                // Best-effort connect — harmless if pair already
                // auto-connected.
                let _ = bc.bt_connect(&mac).await;
                refresh_bt_scan(h2.clone(), bc.clone(), ui_weak.clone());
                refresh_bt_status(h2.clone(), bc.clone(), ui_weak);
            });
        });
    }
    // Bluetooth: connect to an already-paired device.
    {
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_bt_device_connect(move |mac| {
            let bc = bc.clone();
            let h2 = h.clone();
            let ui_weak = ui_weak.clone();
            let mac = mac.to_string();
            h.spawn(async move {
                if let Err(e) = bc.bt_connect(&mac).await {
                    tracing::warn!("bluetooth connect {}: {}", mac, e);
                }
                refresh_bt_scan(h2.clone(), bc.clone(), ui_weak.clone());
                refresh_bt_status(h2.clone(), bc.clone(), ui_weak);
            });
        });
    }

    // ---- Settings / DSLamp BLE provisioning callbacks ----
    // The board is the BLE central (bleak, via /api/ble/*). Scan/connect/
    // provision each block server-side, so these spawn on the runtime and
    // push results into the `ble-*` model — never touching the nav.

    // BLE: scan for DSLamp-* lamps (from the section tap or dialog rescan).
    {
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_ble_scan_requested(move || {
            refresh_ble_scan(h.clone(), bc.clone(), ui_weak.clone());
        });
    }
    // BLE: pick a lamp → mark selected + GATT-connect to read wifi/mqtt.
    {
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_ble_lamp_picked(move |addr, name| {
            let addr = addr.to_string();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_ble_selected_addr(SharedString::from(addr.as_str()));
                ui.set_ble_selected_name(name);
                ui.set_ble_lamp_wifi(false);
                ui.set_ble_lamp_mqtt(false);
                ui.set_ble_status(SharedString::from("连接中…"));
            }
            let bc = bc.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                let st = bc.ble_connect(&addr).await;
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = ui_weak.upgrade() {
                        match st {
                            Ok(s) => {
                                ui.set_ble_lamp_wifi(s.wifi);
                                ui.set_ble_lamp_mqtt(s.mqtt);
                                ui.set_ble_status(SharedString::from(""));
                            }
                            Err(e) => {
                                tracing::warn!("ble connect: {}", e);
                                ui.set_ble_status(SharedString::from("连接失败,请重试"));
                            }
                        }
                    }
                });
            });
        });
    }
    // BLE: provision — write (ssid, password) to the selected lamp over BLE.
    {
        let bc = api.clone();
        let h = rt_handle.clone();
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_ble_provision(move |addr, ssid, password| {
            let addr = addr.to_string();
            let ssid = ssid.to_string();
            let password = password.to_string();
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_ble_provisioning(true);
                ui.set_ble_status(SharedString::from("写入 Wi-Fi 凭据,请稍候…"));
            }
            let bc = bc.clone();
            let ui_weak = ui_weak.clone();
            h.spawn(async move {
                let res = bc.ble_provision(&addr, &ssid, &password).await;
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = ui_weak.upgrade() {
                        ui.set_ble_provisioning(false);
                        match res {
                            Ok(s) => {
                                ui.set_ble_lamp_wifi(s.wifi);
                                ui.set_ble_lamp_mqtt(s.mqtt);
                                ui.set_ble_status(SharedString::from(if s.wifi {
                                    "配网成功,台灯已连上 Wi-Fi"
                                } else {
                                    "配网超时,请检查 SSID/密码(需 2.4G)"
                                }));
                            }
                            Err(e) => {
                                tracing::warn!("ble provision: {}", e);
                                ui.set_ble_status(SharedString::from("配网失败,请重试"));
                            }
                        }
                    }
                });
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
    // Phase 8 — the channel now carries WsEvent tags so we can route
    // each backend push into the right slice refresh instead of
    // re-fetching everything on every signal.
    let (tx, mut rx) = mpsc::channel::<WsEvent>(32);

    // WS listener
    {
        let api = api.clone();
        let tx = tx.clone();
        rt.spawn(async move { api.ws_loop(tx).await });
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
        rt.spawn(async move {
            let _ = tx.send(WsEvent::Generic).await;
            // 毫米波雷达轨迹缓存(跨帧, 按稳定 id 攒像素点)
            let mut mmwave_trails: std::collections::HashMap<i64, std::collections::VecDeque<(f32, f32)>>
                = std::collections::HashMap::new();
            while let Some(ev) = rx.recv().await {
                // Route non-Generic events to the matching slice
                // refresh and keep going — only WsEvent::Generic
                // triggers the (more expensive) /api/state hydrate.
                match ev {
                    WsEvent::LampsChanged => {
                        refresh_mqtt_ui(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        continue;
                    }
                    WsEvent::XiaomiChanged => {
                        refresh_xiaomi_ui(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        continue;
                    }
                    WsEvent::WifiChanged => {
                        refresh_wifi_status(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        continue;
                    }
                    WsEvent::BluetoothChanged => {
                        refresh_bt_status(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        continue;
                    }
                    WsEvent::EcMetricsChanged | WsEvent::AsrChanged => {
                        refresh_ec200u(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        refresh_ec_alarm(rt_handle_inner.clone(), api.clone(), ui_weak.clone());
                        continue;
                    }
                    WsEvent::Mmwave(targets) => {
                        // 更新轨迹(移除消失目标, 追加当前点, 限长)
                        let ids: std::collections::HashSet<i64> = targets.iter().map(|t| t.id).collect();
                        mmwave_trails.retain(|id, _| ids.contains(id));
                        for t in &targets {
                            let (px, py) = mm_to_px(t.x as f32, t.y as f32);
                            let dq = mmwave_trails.entry(t.id).or_default();
                            dq.push_back((px, py));
                            while dq.len() > 24 {
                                dq.pop_front();
                            }
                        }
                        let rows: Vec<MmwaveTargetData> = targets.iter().map(|t| {
                            let (px, py) = mm_to_px(t.x as f32, t.y as f32);
                            let (r, g, b) = mmw_color(t.id, t.inside);
                            let trail = mmwave_trails.get(&t.id).map(|dq| {
                                let mut s = String::new();
                                for (i, (x, y)) in dq.iter().enumerate() {
                                    s.push_str(if i == 0 { "M " } else { "L " });
                                    s.push_str(&format!("{:.1} {:.1} ", x, y));
                                }
                                s
                            }).unwrap_or_default();
                            MmwaveTargetData {
                                id: t.id as i32,
                                px,
                                py,
                                col: slint::Color::from_rgb_u8(r, g, b),
                                label: SharedString::from(format!("#{}", t.id)),
                                inside: t.inside,
                                trail_commands: SharedString::from(trail),
                            }
                        }).collect();
                        let ui_weak2 = ui_weak.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak2.upgrade() {
                                ui.set_mmwave_targets(ModelRc::new(VecModel::from(rows)));
                                ui.set_mmwave_online(true);
                            }
                        });
                        continue;
                    }
                    WsEvent::Presence(sensors) => {
                        let rows: Vec<PresenceData> = sensors.iter().map(|s| {
                            let label = match s.state {
                                1 => "运动",
                                2 => "静止",
                                3 => "运动 + 静止",
                                _ => "无人",
                            };
                            PresenceData {
                                id: SharedString::from(s.id.as_str()),
                                present: s.present,
                                state_label: SharedString::from(label),
                                mv_cm: s.mv_cm as i32,
                                mv_e: s.mv_e as i32,
                                st_cm: s.st_cm as i32,
                                st_e: s.st_e as i32,
                                mv_frac: (s.mv_cm as f32 / 450.0).clamp(0.0, 1.0),
                                st_frac: (s.st_cm as f32 / 450.0).clamp(0.0, 1.0),
                            }
                        }).collect();
                        let ui_weak2 = ui_weak.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak2.upgrade() {
                                ui.set_presence_sensors(ModelRc::new(VecModel::from(rows)));
                                ui.set_presence_online(true);
                            }
                        });
                        continue;
                    }
                    WsEvent::TelemetryOnly => {
                        // Telemetry / music / time-series / cost /
                        // activity / timer pushes used to fall through
                        // to /api/state — that was the home-page jank
                        // source (full 30-row rehydrate every 5 s on
                        // the UI thread).  We deliberately skip the
                        // refetch here; the next genuine state change
                        // (user toggles a device, scene activates, …)
                        // will pull a fresh snapshot via the Generic
                        // path.  If real-time telemetry on the home
                        // page becomes important, add a dedicated
                        // `refresh_telemetry` that calls
                        // /api/telemetry (small) instead of /api/state.
                        continue;
                    }
                    WsEvent::Generic => {}
                }
                match api.fetch_state().await {
                    Ok(state) => {
                        let ui_weak_outer = ui_weak.clone();
                        let last_activity_id = last_activity_id.clone();
                        let last_doorbell_id = last_doorbell_id.clone();
                        let doorbell_cancel_inner = doorbell_cancel.clone();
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

    // Phase 8 — EC200U cloud polling moved into the backend
    // (drivers/ec200u_sensor.py).  The UI now receives
    // `ec_metrics_update` / `asr_update` frames over /api/ws and
    // refreshes via `refresh_ec200u`, called from the WS dispatch
    // loop above on WsEvent::EcMetricsChanged / WsEvent::AsrChanged.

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
