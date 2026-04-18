//! Smart Home — Slint port entry point.
//!
//! Architecture:
//!   Rust (tokio)                    Slint UI (GL ES)
//!   ─────────────                   ───────────────
//!   Api::fetch_state  ──────────▶   AppWindow.rooms / scenes / sensors
//!   Api::ws_loop      ──────────▶   (signals refetch on push)
//!   Api::toggle_device ◀──────────  device-toggled callback
//!   Api::activate_scene ◀──────────  scene-activated callback
//!
//! The Slint event loop owns the UI thread.  A tokio multi-thread
//! runtime handles all HTTP + WebSocket I/O off the UI thread.
//! State deltas land in the UI via `slint::invoke_from_event_loop`.

mod api;
mod models;

use api::Api;
use models::State;
use slint::{ComponentHandle, ModelRc, SharedString, VecModel, Weak};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::mpsc;

slint::include_modules!();

const DEFAULT_BACKEND: &str = "http://192.168.6.187:8765";

// Rough icon picker — ports Flutter DEV_ICONS map.
fn dev_icon(ty: &str, id: &str) -> &'static str {
    let suffix = id.split('.').next_back().unwrap_or("");
    match ty {
        "light" | "lamp" => "💡",
        "ac" | "aircon" => "❄️",
        "fan" => "🌀",
        "curtain" | "blind" => "🪟",
        "tv" => "📺",
        "speaker" | "music" => "🔊",
        "lock" | "door" => "🔒",
        "camera" => "📷",
        "plug" | "outlet" => "🔌",
        _ => match suffix {
            "kettle" => "☕",
            "heater" => "🔥",
            "pendant" | "bedside" | "desklamp" | "main_light" => "💡",
            _ => "◉",
        },
    }
}

fn room_icon(id: &str) -> &'static str {
    match id {
        "living" => "🛋",
        "bedroom" | "master" => "🛏",
        "kitchen" => "🍳",
        "bathroom" => "🛁",
        "study" => "📚",
        "balcony" => "🌿",
        "entrance" => "🚪",
        "dining" => "🍽",
        _ => "📍",
    }
}

fn scene_icon(id: &str) -> &'static str {
    match id {
        "home" => "🏠",
        "away" => "🚪",
        "night" => "🌙",
        "morning" => "☀️",
        "movie" => "🎬",
        "sleep" => "😴",
        "work" => "💼",
        "party" => "🎉",
        "reading" => "📖",
        _ => "✨",
    }
}

/// Apply a freshly-fetched backend snapshot to the Slint UI.
/// Runs on the UI thread via `invoke_from_event_loop`.
fn apply_state(ui: &AppWindow, s: &State) {
    // Rooms + nested device lists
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
                    icon: SharedString::from(dev_icon(&d.r#type, &d.id)),
                    is_on: d.on,
                    value: d.value as f32,
                    unit: SharedString::from(d.unit.as_str()),
                    value_label: SharedString::from(match &d.value_label {
                        Some(label) if !label.is_empty() => {
                            if d.value > 0.0 {
                                format!("{} · {}{}", label, d.value.round() as i64, d.unit)
                            } else {
                                label.clone()
                            }
                        }
                        _ => {
                            if d.on {
                                "已开启".to_string()
                            } else {
                                "关闭".to_string()
                            }
                        }
                    }),
                })
                .collect();
            let on_count = r.devices.iter().filter(|d| d.on).count() as i32;
            let total = r.devices.len() as i32;
            RoomData {
                id: SharedString::from(r.id.as_str()),
                name: SharedString::from(r.name.as_str()),
                icon: SharedString::from(room_icon(&r.id)),
                on_count,
                total_count: total,
                devices: ModelRc::new(VecModel::from(devs)),
            }
        })
        .collect();
    ui.set_rooms(ModelRc::new(VecModel::from(rooms_model)));

    // Scenes
    let scenes: Vec<SceneData> = s
        .scenes
        .iter()
        .map(|sc| SceneData {
            id: SharedString::from(sc.id.as_str()),
            name: SharedString::from(sc.name.as_str()),
            icon: SharedString::from(scene_icon(&sc.id)),
            active: sc.active,
        })
        .collect();
    ui.set_scenes(ModelRc::new(VecModel::from(scenes)));

    // Aggregate sensor telemetry across all rooms
    let per_room: Vec<&models::RoomTelemetry> = s.telemetry.rooms.values().collect();
    let n = per_room.len().max(1) as f64;
    let sensors = SensorData {
        temperature: (per_room.iter().map(|r| r.temperature).sum::<f64>() / n) as f32,
        humidity: (per_room.iter().map(|r| r.humidity).sum::<f64>() / n) as f32,
        power_w: per_room.iter().map(|r| r.power_w).sum::<f64>() as f32,
        comfort: (per_room.iter().map(|r| r.comfort_score).sum::<f64>() / n) as f32,
    };
    ui.set_sensors(sensors);

    ui.set_online(true);

    // Initial active room pick
    if ui.get_active_room_id().is_empty() {
        if let Some(first) = s.rooms.first() {
            ui.set_active_room_id(SharedString::from(first.id.as_str()));
        }
    }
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

fn update_clock(ui: &AppWindow) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    // Local time via chrono-free math (assumes UTC+8 for China)
    let off = 8 * 3600;
    let local = secs + off as u64;
    let tod = local % 86400;
    let hh = tod / 3600;
    let mm = (tod % 3600) / 60;
    ui.set_clock_time(SharedString::from(format!("{:02}:{:02}", hh, mm)));
    // Date: compute from days since epoch
    let days_epoch = local / 86400;
    let wd = ((days_epoch + 4) % 7) as usize; // 1970-01-01 was Thursday (=4)
    let wk = ["日", "一", "二", "三", "四", "五", "六"];
    // Simple month/day — enough for display
    let (year, month, day) = ymd_from_days(days_epoch as i64);
    ui.set_clock_date(SharedString::from(format!(
        "{} 月 {} 日 · 周{}",
        month, day, wk[wd]
    )));
    let _ = year;
    ui.set_greeting(SharedString::from(format!(
        "{}，主人",
        greeting_for(hh as u32)
    )));
}

/// Convert days-since-1970-01-01 to (year, month, day).
/// Good enough for UI date display (no TZ acrobatics).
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

fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info,reqwest=warn,hyper=warn".into()),
        )
        .init();

    let base = std::env::var("BACKEND_URL").unwrap_or_else(|_| DEFAULT_BACKEND.to_string());
    tracing::info!("Backend: {}", base);

    let ui = AppWindow::new()?;
    let api = Arc::new(Api::new(&base));

    // Wire UI callbacks → async API calls
    {
        let api = api.clone();
        ui.on_device_toggled(move |id| {
            let api = api.clone();
            let id = id.to_string();
            tokio::spawn(async move {
                if let Err(e) = api.toggle_device(&id).await {
                    tracing::warn!("toggle {} failed: {}", id, e);
                }
            });
        });
    }
    {
        let api = api.clone();
        ui.on_scene_activated(move |id| {
            let api = api.clone();
            let id = id.to_string();
            tokio::spawn(async move {
                if let Err(e) = api.activate_scene(&id).await {
                    tracing::warn!("scene {} failed: {}", id, e);
                }
            });
        });
    }
    {
        let ui_weak: Weak<AppWindow> = ui.as_weak();
        ui.on_room_selected(move |id| {
            if let Some(ui) = ui_weak.upgrade() {
                ui.set_active_room_id(id);
            }
        });
    }

    // Bootstrap tokio runtime on a dedicated thread
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()?;
    let (tx, mut rx) = mpsc::channel::<()>(16);

    // WS listener
    {
        let api = api.clone();
        let tx = tx.clone();
        rt.spawn(async move { api.ws_loop(tx).await });
    }

    // Initial fetch + refetch on every WS frame
    {
        let api = api.clone();
        let ui_weak = ui.as_weak();
        rt.spawn(async move {
            // Immediate first fetch
            let _ = tx.send(()).await;
            while rx.recv().await.is_some() {
                match api.fetch_state().await {
                    Ok(state) => {
                        let ui_weak = ui_weak.clone();
                        let _ = slint::invoke_from_event_loop(move || {
                            if let Some(ui) = ui_weak.upgrade() {
                                apply_state(&ui, &state);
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

    // Clock tick — 1 s, via Slint's timer so we stay on UI thread
    let ui_weak = ui.as_weak();
    let clock_timer = slint::Timer::default();
    clock_timer.start(
        slint::TimerMode::Repeated,
        Duration::from_secs(30),
        move || {
            if let Some(ui) = ui_weak.upgrade() {
                update_clock(&ui);
            }
        },
    );
    update_clock(&ui);

    ui.run()?;

    Ok(())
}
