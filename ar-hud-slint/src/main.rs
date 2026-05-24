//! AR HUD — Slint entry point.
//!
//! V2 wiring:
//!   demo::run(tx)  →  mpsc channel  →  slint::Timer (100 ms)
//!     → MainWindow.* properties (legacy + V2 spec fields)
//!
//! The Slint event loop runs on the main thread; a Timer polls the receiver
//! and pushes HudData into the window properties via Weak upgrade.

mod ble;
mod data;
#[allow(dead_code)] // legacy --demo fallback for headless smoke tests
mod demo;
mod gps_sim;
mod mbtiles_map;
mod projection;

slint::include_modules!();

use std::sync::mpsc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use slint::{ComponentHandle, ModelRc, SharedString, Timer, TimerMode, VecModel};
use tracing::{info, warn};

/// Path to the MVT mbtiles file on the board (alternative vector backend).
#[allow(dead_code)]
const MBTILES_PATH: &str = "/usr/share/ar-hud/jinjing.mbtiles";

/// Fallback: legacy GeoJSON path (kept for degraded-mode comparison).
#[allow(dead_code)]
const VECTOR_MAP_PATH: &str = "/usr/share/ar-hud/roads.json";

/// Heading-up map viewport size (matches ui/main.slint HeadingUpMap.width/height
/// minus chrome). Kept in code so the projection knows the pixel canvas.
const MAP_VIEWPORT_W: f32 = 434.0 - 28.0; // -14px L/R inset, see slint
const MAP_VIEWPORT_H: f32 = 280.0 - 56.0 - 50.0; // -header -footer
/// Distance from viewport bottom edge to the rider arrow tip (matches the
/// hard-coded `parent.height - 36px` in heading-up-map.slint).
const MAP_RIDER_BOTTOM_MARGIN: f32 = 36.0;

fn main() -> anyhow::Result<()> {
    // SLINT_BACKEND fallback — production systemd unit sets `winit` explicitly
    // (X11 on lightdm, see systemd/ar-hud.service). Only fall back on bare run.
    #[cfg(target_os = "linux")]
    if std::env::var("SLINT_BACKEND").is_err() {
        // SAFETY: single-threaded at this point; no other thread reads env.
        unsafe { std::env::set_var("SLINT_BACKEND", "winit") };
    }

    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    info!("AR HUD V2 starting");

    let window = MainWindow::new()?;

    // HUD data source — `--demo` for synthetic loop, default for real BLE.
    let use_demo = std::env::args().any(|a| a == "--demo");
    let (tx, rx) = mpsc::channel::<data::HudData>();
    if use_demo {
        info!("HUD source: demo (synthetic V2)");
        demo::run(tx);
    } else {
        info!("HUD source: BLE (XR_HUD_ESP32 over BlueZ)");
        ble::run(tx);
    }

    let t0 = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64();

    let weak = window.as_weak();

    // Vector mbtiles (single-colour tactical, heading-up rotation).
    let mbtiles = mbtiles_map::MbtilesMap::open(std::path::Path::new(MBTILES_PATH))
        .map_err(|e| {
            warn!(error = ?e, "mbtiles open failed; map will be blank");
            e
        })
        .ok();

    let timer = Timer::default();
    timer.start(TimerMode::Repeated, Duration::from_millis(50), move || {
        let Some(ui) = weak.upgrade() else { return };

        // Drain pending HUD frames; keep only the latest
        let mut latest: Option<data::HudData> = None;
        while let Ok(d) = rx.try_recv() {
            latest = Some(d);
        }

        // anim-t (monotonic seconds since start) drives blink/scan animations
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs_f64();
        let anim_t = (now - t0) as f32;
        ui.set_anim_t(anim_t);

        // Clock — UTC+8
        let secs = now as i64 + 8 * 3600;
        let tod = secs.rem_euclid(86400);
        let hh = tod / 3600;
        let mm = (tod % 3600) / 60;
        ui.set_clock_time(SharedString::from(format!("{:02}:{:02}", hh, mm)));

        if let Some(d) = latest {
            // ----- Vector map (mbtiles, single-colour, heading-up) -----
            if let Some(m) = &mbtiles {
                let f = m.project_frame(
                    d.lat, d.lon, d.heading_deg,
                    MAP_VIEWPORT_W, MAP_VIEWPORT_H, MAP_RIDER_BOTTOM_MARGIN,
                );
                // 单色：主干 + 次要道路合并送 roads_d，水/建筑/铁路全跳过
                let mut all_roads = f.roads_major_d;
                all_roads.push_str(&f.roads_d);
                ui.set_map_roads_d(SharedString::from(all_roads));
                // mbtiles 里没有 "route" 图层 → f.route_d 一直为空。
                // 用 gps_sim::WAYPOINTS 现场投影成 polyline，给地图蓝色引导线。
                let route_d = mbtiles_map::project_polyline(
                    gps_sim::WAYPOINTS,
                    d.lat, d.lon, d.heading_deg,
                    MAP_VIEWPORT_W, MAP_VIEWPORT_H, MAP_RIDER_BOTTOM_MARGIN,
                );
                ui.set_map_route_d(SharedString::from(route_d));
            } else {
                ui.set_map_roads_d(SharedString::default());
                ui.set_map_route_d(SharedString::default());
            }

            // ----- Legacy fields -----
            ui.set_heart_rate(d.heart_rate);
            ui.set_speed(d.speed);
            ui.set_destination(SharedString::from(d.destination.as_str()));
            ui.set_remaining_time(SharedString::from(d.remaining_time.as_str()));
            ui.set_remaining_distance(SharedString::from(d.remaining_distance.as_str()));
            ui.set_current_location(SharedString::from(d.current_location.as_str()));
            ui.set_turn_direction_code(d.next_turn_direction.code());
            ui.set_turn_distance(SharedString::from(d.next_turn_distance.as_str()));
            ui.set_left_signal(d.left_signal);
            ui.set_right_signal(d.right_signal);

            // ----- V2 fields -----
            ui.set_speed_kmh(d.speed_kmh);
            ui.set_heading_deg(d.heading_deg);
            ui.set_satellites(d.satellites as i32);
            ui.set_battery_pct(d.battery_pct as i32);

            let dur = d.ride_duration_s;
            let dh = dur / 3600;
            let dm = (dur % 3600) / 60;
            let ds = dur % 60;
            ui.set_ride_duration(SharedString::from(format!("{:02}:{:02}:{:02}", dh, dm, ds)));

            ui.set_bt_connected(d.bt_connected);
            ui.set_ant_connected(d.ant_connected);
            ui.set_gps_ok(d.gps_ok);
            ui.set_radar_ok(d.radar_ok);

            // Per-lane state for the 3 lane bars. Pick the closest threat in
            // each lane; if none, lane is EMPTY. Lane indices 0/1/2.
            let mut per_lane: [Option<(f32, f32)>; 3] = [None, None, None];
            for t in &d.radar_threats {
                let idx = t.lane.min(2) as usize;
                let new_pair = (t.dist_m, t.closing_kmh);
                per_lane[idx] = match per_lane[idx] {
                    None => Some(new_pair),
                    Some((dist, _)) if t.dist_m < dist => Some(new_pair),
                    other => other,
                };
            }
            let (l0_dist, l0_close) = per_lane[0].unwrap_or((-1.0, 0.0));
            let (l1_dist, l1_close) = per_lane[1].unwrap_or((-1.0, 0.0));
            let (l2_dist, l2_close) = per_lane[2].unwrap_or((-1.0, 0.0));
            ui.set_lane0_dist(l0_dist);
            ui.set_lane0_closing(l0_close);
            ui.set_lane1_dist(l1_dist);
            ui.set_lane1_closing(l1_close);
            ui.set_lane2_dist(l2_dist);
            ui.set_lane2_closing(l2_close);

            // Threat banner: select most-critical lane (smallest dist < 40).
            let critical = d
                .radar_threats
                .iter()
                .filter(|t| t.dist_m < 40.0 && t.dist_m >= 0.0)
                .min_by(|a, b| a.dist_m.partial_cmp(&b.dist_m).unwrap());
            if let Some(t) = critical {
                ui.set_threat_active(true);
                ui.set_threat_lane((t.lane + 1) as i32); // 1-indexed for display
                ui.set_threat_dist(t.dist_m);
                ui.set_threat_closing(t.closing_kmh);
            } else {
                ui.set_threat_active(false);
            }

            // Bind radar-threats as a Slint Model so the lane bars can flatten
            // arbitrary detections — currently unused by the 3-fixed-lane UI,
            // kept for future per-vehicle stacking (Requirements §4 E1).
            let _empty: ModelRc<i32> = ModelRc::new(VecModel::from(Vec::<i32>::new()));
        }
    });

    window.run()?;
    drop(timer); // explicit ordering — timer holds the weak handle
    Ok(())
}
