//! AR HUD — Slint entry point.
//!
//! V2 wiring:
//!   demo::run(tx)  →  mpsc channel  →  slint::Timer (100 ms)
//!     → MainWindow.* properties (legacy + V2 spec fields)
//!
//! The Slint event loop runs on the main thread; a Timer polls the receiver
//! and pushes HudData into the window properties via Weak upgrade.

mod ble;
mod ble_multi;
mod ctl_bridge;
mod ctl_input;
mod data;
#[allow(dead_code)] // legacy --demo fallback for headless smoke tests
mod demo;
mod gateway_client;
mod gateway_data;
mod gps_sim;
mod mbtiles_map;
mod projection;
mod radar_udp;
mod wifi_provision;

slint::include_modules!();

use std::sync::mpsc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use slint::{ComponentHandle, Rgba8Pixel, SharedPixelBuffer, SharedString, Timer, TimerMode};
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
    // Optional omnidirectional radar source (UDP, ar-network-spec/40 Mode A).
    // Additive: no-op unless AR_RADAR_UDP=1 + AR_RADAR_HOST set, so --demo and
    // the default BLE/helmet paths are unaffected. Uses its own tx clone.
    radar_udp::spawn(tx.clone());
    if std::env::var("AR_HELMET_SOCK").as_deref() == Ok("1") {
        // bike-hci0-unify: helmet telemetry arrives from ar-glove over a unix
        // socket (ar-hud no longer owns hci0). Takes priority over --demo so the
        // real HR/SPD render. Falls back gracefully if the hub isn't up yet.
        info!("HUD source: helmet unix socket (/run/ar-helmet.sock via ar-glove)");
        ble::run_socket(tx);
    } else if use_demo {
        info!("HUD source: demo (synthetic V2)");
        demo::run(tx);
    } else if std::env::var("AR_BLE_MULTI").ok().as_deref() == Some("1") {
        // Item 1 prototype: multi-source scan-once→connect-N→subscribe-N over
        // real hardware (helmet + gloves), logging merged frames. It does not
        // parse into HudData yet, so keep the UI alive with the demo source.
        // See ar-network-spec/10-ble-connection-scheme.md and src/ble_multi.rs.
        info!("HUD source: demo + BLE MULTI-SOURCE prototype (AR_BLE_MULTI=1)");
        demo::run(tx);
        ble_multi::run_demo();
    } else {
        info!("HUD source: BLE (200helmet / XR_HUD_ESP32 over BlueZ)");
        ble::run(tx);
    }

    // Phase 9 — optional smart-home gateway link. Enabled when
    // GATEWAY_URL is set (e.g. http://192.168.3.199:8765); GATEWAY_TOKEN
    // is forwarded as Bearer (HTTP) / ?token= (WS). With no GATEWAY_URL
    // the eyewear keeps running as a pure bike HUD, so this layer is
    // strictly additive and cannot break existing deploys.
    let (gw_tx, gw_rx) = mpsc::channel::<gateway_data::GatewayMsg>();
    let (ctl_tx, ctl_rx) = mpsc::channel::<gateway_data::CtlCmd>();
    // Stage 4 — BLE side-channel scanner. The scanner is fire-and-forget
    // (single 30 s scan at startup); we keep the rx end to ingest the
    // final BleProvState into the UI and stop polling after.
    let (ble_tx, ble_rx) = mpsc::channel::<wifi_provision::BleProvState>();
    match read_gateway_config() {
        Some(cfg) => {
            info!(
                url = %cfg.base_url,
                has_token = !cfg.token.is_empty(),
                "gateway client enabled"
            );
            gateway_client::spawn(cfg.clone(), gw_tx);
            ctl_bridge::spawn(cfg.clone(), ctl_rx);
            // Stage 4 — BLE provision scanner; runs once for SCAN_WINDOW
            // (30 s) then the thread exits and the adapter is free for
            // ble.rs to (re)connect to the bike sensor.
            // AR_HUD_NO_BLE=1: skip it — when ar-glove owns hci0 via raw L2CAP,
            // this scan would pull up bluetoothd and trip ar-glove's conflict,
            // tearing down bike mode (the black-screen bug). See bike-hci0-unify.
            if std::env::var("AR_HUD_NO_BLE").as_deref() == Ok("1") {
                info!("AR_HUD_NO_BLE=1 — skipping wifi_provision BLE scan (ar-glove owns hci0)");
                drop(ble_tx);
            } else {
                wifi_provision::spawn(ble_tx);
            }
            // Stage 3 — auto-demo loop emits one CtlCmd every 6 s so the
            // closed-loop control path can be validated without a keyboard
            // or touch surface. Disable for production by unsetting the env.
            if std::env::var("CTL_AUTO_DEMO").ok().as_deref() == Some("1") {
                info!("ctl_input auto-demo enabled (set CTL_AUTO_DEMO=0 to disable)");
                ctl_input::spawn_demo(ctl_tx.clone());
            }
            // Wire Slint callbacks → ctl_bridge. focus-next / focus-prev
            // are local-only nudges (Stage 4 will own them once a real
            // input surface lands); declared in the .slint file so the
            // generated binding compiles, but not connected here.
            {
                let tx = ctl_tx.clone();
                window.on_gw_on_device_toggle(move |id| {
                    if let Err(e) = tx.send(gateway_data::CtlCmd::DeviceToggle(id.to_string())) {
                        warn!("ctl_tx send (device_toggle) failed: {e}");
                    }
                });
            }
            {
                let tx = ctl_tx.clone();
                window.on_gw_on_scene_activate(move |id| {
                    if let Err(e) = tx.send(gateway_data::CtlCmd::Scene(id.to_string())) {
                        warn!("ctl_tx send (scene) failed: {e}");
                    }
                });
            }
            {
                let tx = ctl_tx.clone();
                window.on_gw_on_security_mode(move |mode| {
                    if let Err(e) = tx.send(gateway_data::CtlCmd::SecurityMode(mode.to_string())) {
                        warn!("ctl_tx send (security_mode) failed: {e}");
                    }
                });
            }
            {
                let tx = ctl_tx.clone();
                window.on_gw_on_alert_ack(move || {
                    if let Err(e) = tx.send(gateway_data::CtlCmd::AlertAck) {
                        warn!("ctl_tx send (alert_ack) failed: {e}");
                    }
                });
            }
        }
        None => info!("gateway disabled (set GATEWAY_URL=http://host:8765 to enable)"),
    }
    // Keep ctl_tx alive past this match arm so future stages (UART /
    // ASR command source) can still send through it. Drop the sentinel
    // by using `let _ = ctl_tx;`.
    let _ = ctl_tx;

    let t0 = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64();

    let weak = window.as_weak();
    // Local mirror of the latest gateway state — kept on the timer
    // closure so we can re-render the status line after each delta
    // without re-snapshotting the whole UI.
    let mut gw_state = GwState::default();
    let mut ble_state = wifi_provision::BleProvState::Idle;
    // Latest radar threats, cached so the border glow can be regenerated every
    // tick (keeps the CRITICAL blink animating between radar frames).
    let mut last_threats: Vec<data::RadarThreat> = Vec::new();
    let mut last_pos = (f64::NAN, f64::NAN);
    // GPS 航向推算状态:200U 遥测没有航向字段,用相邻定位点的位移方向近似
    // (Behavior.md §2 heading=GPS course)。静止时保持上次航向。
    let mut course_deg: f32 = 0.0;
    let mut last_fix: Option<(f64, f64)> = None;
    // T+ 计时起点 = 本次骑行首次拿到 GPS 定位的时刻(demo 自带时长时让位)。
    let mut ride_start: Option<std::time::Instant> = None;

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

        // Border threat glow — regenerated every tick (using the most recent
        // threats) so the CRITICAL blink keeps animating between radar frames.
        ui.set_glow(border_glow(&last_threats, anim_t));

        // Clock — UTC+8
        let secs = now as i64 + 8 * 3600;
        let tod = secs.rem_euclid(86400);
        let hh = tod / 3600;
        let mm = (tod % 3600) / 60;
        ui.set_clock_time(SharedString::from(format!("{:02}:{:02}", hh, mm)));

        if let Some(d) = latest {
            if (d.lat, d.lon) != last_pos {
                last_pos = (d.lat, d.lon);
                info!(lat = d.lat, lon = d.lon, "render pos changed");
            }
            // 位移 ≥5 m 才更新航向(GPS 抖动/静止不转地图)。demo/网关已带
            // heading 时优先;真实模式 d.heading_deg 恒 0 → 用推算值。
            match last_fix {
                Some((la, lo)) if projection::distance_m(la, lo, d.lat, d.lon) >= 5.0 => {
                    course_deg = projection::bearing(la, lo, d.lat, d.lon);
                    last_fix = Some((d.lat, d.lon));
                }
                None => last_fix = Some((d.lat, d.lon)),
                _ => {}
            }
            let heading = if d.heading_deg != 0.0 { d.heading_deg } else { course_deg };

            // 右下道路模块数据(mbtiles 同一次解码顺带产出)
            let mut cur_road: Option<String> = None;
            let mut next_road: Option<(String, f32)> = None;

            // ----- Vector map (mbtiles, single-colour, heading-up) -----
            if let Some(m) = &mbtiles {
                let f = m.project_frame(
                    d.lat, d.lon, heading,
                    MAP_VIEWPORT_W, MAP_VIEWPORT_H, MAP_RIDER_BOTTOM_MARGIN,
                );
                cur_road = f.cur_road;
                next_road = f.next_road;
                // 单色：主干 + 次要道路合并送 roads_d，水/建筑/铁路全跳过
                let mut all_roads = f.roads_major_d;
                all_roads.push_str(&f.roads_d);
                ui.set_map_roads_d(SharedString::from(all_roads));
                // 引导线:真实模式没有导航路线 → 不画(演示航线是假数据,
                // 2026-07-03 按用户"全部真实化"指示移除)。--demo 时仍投影
                // gps_sim::WAYPOINTS,演示保有蓝色引导线。
                let route_d = if use_demo {
                    mbtiles_map::project_polyline(
                        gps_sim::WAYPOINTS,
                        d.lat, d.lon, heading,
                        MAP_VIEWPORT_W, MAP_VIEWPORT_H, MAP_RIDER_BOTTOM_MARGIN,
                    )
                } else {
                    String::new()
                };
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

            // ----- 右下道路模块:当前道路 + 沿当前方向将到达的下一条路 -----
            // 覆盖在 legacy setter 之后;导航(demo/网关)真的下发 LOC/DEST 时
            // 让位不覆盖。占位判断必须用 HudData::default 的 "--"(双连字符,
            // 不是 em-dash——2026-07-03 就栽在这个字符上)。
            if d.current_location == "--" || d.current_location.is_empty() {
                ui.set_current_location(SharedString::from(
                    cur_road.as_deref().unwrap_or("--"),
                ));
            }
            if d.destination == "--" || d.destination.is_empty() {
                match &next_road {
                    Some((nm, dist_m)) => {
                        ui.set_destination(SharedString::from(nm.as_str()));
                        ui.set_turn_distance(SharedString::from(fmt_road_dist(*dist_m)));
                        ui.set_turn_direction_code(3); // 直行即达
                    }
                    None => {
                        ui.set_destination(SharedString::from("--"));
                        ui.set_turn_distance(SharedString::from("--"));
                        ui.set_turn_direction_code(0);
                    }
                }
            }

            // ----- V2 fields -----
            ui.set_speed_kmh(d.speed_kmh);
            ui.set_heading_deg(heading);
            ui.set_satellites(d.satellites as i32);
            ui.set_battery_pct(d.battery_pct as i32);

            // T+ 骑行时长:demo/网关给了就用;真实模式从首次定位起计时
            // (中途丢定位不清零——信号中断不等于骑行结束)。
            if d.gps_ok && ride_start.is_none() {
                ride_start = Some(std::time::Instant::now());
            }
            let dur = if d.ride_duration_s > 0 {
                d.ride_duration_s
            } else {
                ride_start.map(|t| t.elapsed().as_secs() as u32).unwrap_or(0)
            };
            let dh = dur / 3600;
            let dm = (dur % 3600) / 60;
            let ds = dur % 60;
            ui.set_ride_duration(SharedString::from(format!("{:02}:{:02}:{:02}", dh, dm, ds)));

            ui.set_bt_connected(d.bt_connected);
            ui.set_ant_connected(d.ant_connected);
            ui.set_gps_ok(d.gps_ok);
            ui.set_radar_ok(d.radar_ok);

            // OmniThreatRingV2: cache the latest threats; the border glow image is
            // rebuilt every tick above (border_glow) from the EXACT bearings —
            // exponential angular falloff (peak on the precise bearing) + inward
            // feather, colour = distance.
            last_threats = d.radar_threats.clone();

            // Threat banner: nearest threat under 40 m (CRITICAL). Pass a
            // bearing/clock label instead of a lane number (Components.md
            // ThreatBannerV2 — raised by the omni ring).
            let critical = d
                .radar_threats
                .iter()
                .filter(|t| t.dist_m < 40.0 && t.dist_m >= 0.0)
                .min_by(|a, b| a.dist_m.partial_cmp(&b.dist_m).unwrap())
                // Radar offline ⇒ suppress the banner so a stale frame can't show
                // a phantom threat (the ring already dims to 0.3 via radar-ok).
                .filter(|_| d.radar_ok);
            if let Some(t) = critical {
                ui.set_threat_active(true);
                ui.set_threat_clock_text(SharedString::from(clock_label(t.bearing_deg)));
                ui.set_threat_dist(t.dist_m);
                ui.set_threat_closing(t.closing_kmh);
            } else {
                ui.set_threat_active(false);
            }
        }

        // ----- Phase 9: drain gateway messages -----
        let mut gw_dirty = false;
        while let Ok(msg) = gw_rx.try_recv() {
            apply_gateway_msg(&mut gw_state, msg);
            gw_dirty = true;
        }
        // Drain BLE provision-scan state transitions (Idle→Scanning→Found/Timeout).
        while let Ok(state) = ble_rx.try_recv() {
            ble_state = state;
            gw_dirty = true;
        }
        if gw_dirty {
            ui.set_gw_link_state(gw_state.link.code());
            ui.set_gw_security_mode(SharedString::from(gw_state.security_mode.clone()));
            ui.set_gw_rooms_text(render_rooms_text(&gw_state));
            ui.set_gw_devices_text(render_devices_text(&gw_state));
            ui.set_gw_scenes_text(render_scenes_text(&gw_state));
            ui.set_gw_revision_text(render_revision_text(&gw_state));
            ui.set_gw_alert_active(gw_state.alert.is_some());
            if let Some(a) = gw_state.alert.as_ref() {
                ui.set_gw_alert_severity(SharedString::from(a.severity.clone()));
                ui.set_gw_alert_text(SharedString::from(a.text.clone()));
            }
            ui.set_gw_asr_text(SharedString::from(gw_state.last_asr.clone()));
            ui.set_gw_ble_state(ble_state.code());
        }
    });

    window.run()?;
    drop(timer); // explicit ordering — timer holds the weak handle
    Ok(())
}


// ---------------------------------------------------------------------------
// Phase 9: smart-home gateway helpers
// ---------------------------------------------------------------------------

#[derive(Default)]
struct GwState {
    snapshot: Option<gateway_data::ArSnapshot>,
    link: gateway_data::LinkState,
    security_mode: String,
    last_asr: String,
    alert: Option<UiAlert>,
    focused_device_idx: usize,
    focused_scene_idx: i32, // -1 = none
}

struct UiAlert {
    severity: String,
    text: String,
}

/// Cap on rows shown in the panel — keeps the rectangle bounded so
/// long device lists don't overflow into the lane bars.
const PANEL_MAX_DEVICES: usize = 5;
const PANEL_MAX_SCENES: usize = 3;

fn read_gateway_config() -> Option<gateway_client::GatewayConfig> {
    let url = std::env::var("GATEWAY_URL").ok()?.trim().to_string();
    if url.is_empty() {
        return None;
    }
    let token = std::env::var("GATEWAY_TOKEN").unwrap_or_default().trim().to_string();
    Some(gateway_client::GatewayConfig { base_url: url, token })
}

/// Fold one inbound gateway message into the local cache.
///
/// Stage 1 only renders a single status line, so most variants just
/// update the snapshot in place (Alert / SecurityMode / SceneActivated
/// land here for future stages). `Link` updates the link-state badge.
fn apply_gateway_msg(s: &mut GwState, msg: gateway_data::GatewayMsg) {
    use gateway_data::GatewayMsg::*;
    match msg {
        Snapshot(snap) => {
            s.snapshot = Some(snap);
        }
        Device(d) => {
            if let Some(snap) = s.snapshot.as_mut() {
                if let Some(slot) = snap.devices.iter_mut().find(|x| x.id == d.id) {
                    *slot = d;
                } else {
                    snap.devices.push(d);
                }
            }
        }
        Telemetry(rooms) => {
            if let Some(snap) = s.snapshot.as_mut() {
                for new_r in rooms {
                    if let Some(slot) =
                        snap.rooms.iter_mut().find(|x| x.room_id == new_r.room_id)
                    {
                        *slot = new_r;
                    } else {
                        snap.rooms.push(new_r);
                    }
                }
            }
        }
        Alert(a) => {
            s.alert = Some(UiAlert {
                severity: a.severity.clone(),
                text: if a.subtitle.is_empty() {
                    a.title.clone()
                } else {
                    format!("{} · {}", a.title, a.subtitle)
                },
            });
        }
        SecurityMode(mode) => {
            s.security_mode = mode.clone();
            if let Some(snap) = s.snapshot.as_mut() {
                snap.security_mode = mode;
            }
        }
        SceneActivated(_id) => {
            // Stage 3 — clear pending highlight on the focused scene tile.
            // For Stage 2 the snapshot rehydrate also carries the new
            // activation state, so no extra book-keeping needed.
        }
        Asr(text) => {
            s.last_asr = text;
        }
        Link(state) => {
            s.link = state;
        }
    }
    // Keep the displayed security mode in sync with any snapshot updates.
    if let Some(snap) = s.snapshot.as_ref() {
        if s.security_mode.is_empty() {
            s.security_mode = snap.security_mode.clone();
        }
    }
}

fn render_rooms_text(s: &GwState) -> SharedString {
    let Some(snap) = s.snapshot.as_ref() else {
        return SharedString::from(match s.link {
            gateway_data::LinkState::Up => "网关已连接(等待快照)",
            gateway_data::LinkState::Connecting => "正在连接网关…",
            gateway_data::LinkState::Down => "网关离线",
        });
    };
    if snap.rooms.is_empty() {
        return SharedString::from("(无房间数据)");
    }
    let lines: Vec<String> = snap
        .rooms
        .iter()
        .map(|r| {
            format!(
                "  {:<6}  {:>5.1}°C   {:>4.0}%",
                truncate_cjk(&r.name, 6),
                r.temperature,
                r.humidity
            )
        })
        .collect();
    SharedString::from(lines.join("\n"))
}

fn render_devices_text(s: &GwState) -> SharedString {
    let Some(snap) = s.snapshot.as_ref() else {
        return SharedString::from(" ");
    };
    if snap.devices.is_empty() {
        return SharedString::from("(无设备)");
    }
    let focus = s.focused_device_idx.min(snap.devices.len().saturating_sub(1));
    let lines: Vec<String> = snap
        .devices
        .iter()
        .take(PANEL_MAX_DEVICES)
        .enumerate()
        .map(|(i, d)| {
            let cursor = if i == focus { "▶ " } else { "  " };
            let mark = if d.on { "●" } else { "○" };
            let state = if d.on { "ON " } else { "OFF" };
            format!(
                "{}{} {:<10} {}",
                cursor,
                mark,
                truncate_cjk(&d.name, 10),
                state
            )
        })
        .collect();
    let extra = snap.devices.len().saturating_sub(PANEL_MAX_DEVICES);
    let mut joined = lines.join("\n");
    if extra > 0 {
        joined.push_str(&format!("\n   … 还有 {extra} 个"));
    }
    SharedString::from(joined)
}

fn render_scenes_text(s: &GwState) -> SharedString {
    let Some(snap) = s.snapshot.as_ref() else {
        return SharedString::from(" ");
    };
    if snap.scenes.is_empty() {
        return SharedString::from("(无场景)");
    }
    let lines: Vec<String> = snap
        .scenes
        .iter()
        .take(PANEL_MAX_SCENES)
        .enumerate()
        .map(|(i, sc)| {
            let cursor = if i as i32 == s.focused_scene_idx { "▶ " } else { "  " };
            format!("{}{}", cursor, truncate_cjk(&sc.name, 14))
        })
        .collect();
    SharedString::from(lines.join("\n"))
}

fn render_revision_text(s: &GwState) -> SharedString {
    match s.snapshot.as_ref() {
        Some(snap) => SharedString::from(format!("rev={}", snap.revision)),
        None => SharedString::from("rev=—"),
    }
}

/// Truncate a string to `max_chars` *characters* (not bytes), padding
/// with spaces if shorter. Used for column alignment in the panel —
/// `format!("{:<6}")` counts bytes, which mangles CJK.
fn truncate_cjk(s: &str, max_chars: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() >= max_chars {
        chars[..max_chars].iter().collect()
    } else {
        let mut out: String = chars.iter().collect();
        for _ in chars.len()..max_chars {
            out.push(' ');
        }
        out
    }
}

// ---------------------------------------------------------------------------
// OmniThreatRingV2 — bearing → sector binding helpers
// ---------------------------------------------------------------------------

/// Continuous rectangular-border directional warning glow — the rendering source
/// for `OmniThreatRingV2`. Earlier this was a row of discrete edge tiles, which
/// read as a grid of cells. Instead the WHOLE border is drawn per-frame into a
/// single RGBA image: for every pixel in the border band we take the EXPONENTIAL
/// angular falloff from the nearest threat (peak == its precise bearing,
/// τ=`GLOW_TAU`), an exponential feather inward (τ=`GLOW_PFADE`), and a colour
/// from that threat's distance. One image, no tiles → a single unified glow.
const GLOW_W: usize = 1920; // full-res so no upscale (crisp regardless of Image scaler)
const GLOW_H: usize = 1080;
const GLOW_BAND: usize = 40; // border band depth (px)
const GLOW_TAU: f32 = 18.0; // along-perimeter exp falloff τ (deg): bright = exp(-Δdeg/τ)
const GLOW_PFADE: f32 = 14.0; // perpendicular feather τ (px): fade = exp(-depth/τ)

/// Distance band → (r,g,b), matching the Slint theme (primary / warn / danger).
fn glow_rgb(dist: f32) -> (u8, u8, u8) {
    if dist < 0.0 {
        (0x7B, 0xFF, 0x59) // baseline frame — primary green
    } else if dist < 40.0 {
        (0xFF, 0x3B, 0x30) // danger red (CRITICAL)
    } else if dist < 90.0 {
        (0xFF, 0xB0, 0x20) // warn amber (CLOSING)
    } else {
        (0x7B, 0xFF, 0x59) // primary green (TRACKED)
    }
}

/// Build the whole border glow as one RGBA image (non-premultiplied, drawn over
/// the black scene). Regenerated every UI tick so the CRITICAL blink animates
/// from `anim_t`. Perimeter walked clockwise from top-centre; P = 2·(W+H).
fn border_glow(threats: &[data::RadarThreat], anim_t: f32) -> slint::Image {
    let pn = 2 * (GLOW_W + GLOW_H); // perimeter length in px (= sample count)
    let p = pn as f32;
    let blink = if (anim_t / 0.7).rem_euclid(1.0) < 0.5 { 1.0 } else { 0.45 };

    // 1-D pass: per perimeter pixel resolve the dominant threat → (rgb, pre-fade level).
    // Done once (not per band pixel) so the 2-D fill below is just LUT lookups.
    let mut line: Vec<(u8, u8, u8, f32)> = Vec::with_capacity(pn);
    for d in 0..pn {
        let bearing = d as f32 / p * 360.0;
        let mut bright = 0.0f32;
        let mut dist = -1.0f32;
        for t in threats {
            if t.dist_m < 0.0 {
                continue;
            }
            let mut delta = (bearing - t.bearing_deg).rem_euclid(360.0);
            if delta > 180.0 {
                delta = 360.0 - delta;
            }
            let b = (-delta / GLOW_TAU).exp();
            if b > bright {
                bright = b;
                dist = t.dist_m;
            }
        }
        let level = if dist < 0.0 {
            0.05 // faint always-on frame (system alive)
        } else if dist < 40.0 {
            bright.max(0.12) * blink // CRITICAL: glow + blink
        } else {
            bright.max(0.10) // CLOSING / TRACKED: glow
        };
        let (r, g, b) = glow_rgb(dist);
        line.push((r, g, b, level));
    }

    // perpendicular feather LUT (alpha multiplier by depth from the outer edge)
    let mut fade = [0f32; GLOW_BAND];
    for (depth, f) in fade.iter_mut().enumerate() {
        *f = (-(depth as f32) / GLOW_PFADE).exp();
    }

    let mut buf = SharedPixelBuffer::<Rgba8Pixel>::new(GLOW_W as u32, GLOW_H as u32);
    {
        let px = buf.make_mut_slice(); // zero-initialised → interior stays transparent
        let (w, h, hw) = (GLOW_W, GLOW_H, GLOW_W / 2);
        let mut put = |x: usize, y: usize, di: usize, depth: usize| {
            let (r, g, b, level) = line[di];
            let a = (level * fade[depth] * 255.0) as u8;
            if a != 0 {
                px[y * w + x] = Rgba8Pixel { r, g, b, a };
            }
        };
        // Top edge (full width, incl. both corners): d wraps at top-centre.
        for x in 0..w {
            let di = ((x as isize - hw as isize).rem_euclid(pn as isize)) as usize;
            for y in 0..GLOW_BAND {
                put(x, y, di, y);
            }
        }
        // Bottom edge (full width): right→left.
        for x in 0..w {
            let di = (hw + h + (w - x)) % pn;
            for y in (h - GLOW_BAND)..h {
                put(x, y, di, h - 1 - y);
            }
        }
        // Left & right edges (middle rows only — corners already done above).
        let left0 = hw + h + w;
        for y in GLOW_BAND..(h - GLOW_BAND) {
            let dr = (hw + y) % pn; // right edge, top→bottom
            for x in (w - GLOW_BAND)..w {
                put(x, y, dr, w - 1 - x);
            }
            let dl = (left0 + (h - y)) % pn; // left edge, bottom→top
            for x in 0..GLOW_BAND {
                put(x, y, dl, x);
            }
        }
    }
    slint::Image::from_rgba8(buf)
}

/// Number of ring sectors (Design Tokens `ring.sectors` = 12 × 30°).
/// Superseded by the border-tile field for rendering; kept for the unit tests.
#[allow(dead_code)]
const RING_SECTORS: usize = 12;

/// Reduce the per-bearing threats to the NEAREST distance in each 30° sector.
/// Sector 0 is centred on bearing 0 (top of the ring); sector index is the
/// 30°-bin of the bearing offset by +15° so 0 lands mid-sector
/// (`((bearing+15)/30).floor() % 12`). Empty sectors return `-1`.
#[allow(dead_code)]
fn nearest_per_sector(threats: &[data::RadarThreat]) -> [f32; RING_SECTORS] {
    let mut sectors = [-1.0f32; RING_SECTORS];
    for t in threats {
        if t.dist_m < 0.0 {
            continue;
        }
        let b = t.bearing_deg.rem_euclid(360.0);
        let idx = (((b + 15.0) / 30.0).floor() as usize) % RING_SECTORS;
        if sectors[idx] < 0.0 || t.dist_m < sectors[idx] {
            sectors[idx] = t.dist_m;
        }
    }
    sectors
}

/// 道路模块的距离文案:<1 km 取整十米("240m"),≥1 km 一位小数("1.2km")。
fn fmt_road_dist(m: f32) -> String {
    if m < 1000.0 {
        format!("{}m", ((m / 10.0).round() as i32) * 10)
    } else {
        format!("{:.1}km", m / 1000.0)
    }
}

/// Map a heading-relative bearing to a clock-face label for the threat banner
/// (12 = dead ahead, 3 = right, 6 = rear, 9 = left). Used in place of the
/// legacy lane number (Components.md ThreatBannerV2).
fn clock_label(bearing_deg: f32) -> String {
    let b = bearing_deg.rem_euclid(360.0);
    let mut h = (b / 30.0).round() as i32 % 12;
    if h == 0 {
        h = 12;
    }
    format!("{h} O'CLOCK")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::data::RadarThreat as T;

    #[test]
    fn sector_binning_keeps_nearest_per_sector() {
        let threats = vec![
            T { bearing_deg: 0.0,   dist_m: 100.0, closing_kmh: 0.0 }, // sector 0
            T { bearing_deg: 5.0,   dist_m: 80.0,  closing_kmh: 0.0 }, // sector 0
            T { bearing_deg: 350.0, dist_m: 60.0,  closing_kmh: 0.0 }, // sector 0 (wrap)
            T { bearing_deg: 90.0,  dist_m: 50.0,  closing_kmh: 0.0 }, // sector 3
            T { bearing_deg: 180.0, dist_m: 30.0,  closing_kmh: 0.0 }, // sector 6
        ];
        let s = nearest_per_sector(&threats);
        assert_eq!(s[0], 60.0); // nearest of {100, 80, 60} incl. 350° wrap
        assert_eq!(s[3], 50.0);
        assert_eq!(s[6], 30.0);
        // Untouched sectors stay empty.
        assert_eq!(s[1], -1.0);
        assert_eq!(s[5], -1.0);
        assert_eq!(s[9], -1.0);
    }

    #[test]
    fn sector_boundaries() {
        // 0 → sector 0 (centred top); 15 → sector 1; 344 → sector 11; 345 → 0.
        assert_eq!(nearest_per_sector(&[T { bearing_deg: 0.0,   dist_m: 1.0, closing_kmh: 0.0 }])[0], 1.0);
        assert_eq!(nearest_per_sector(&[T { bearing_deg: 15.0,  dist_m: 1.0, closing_kmh: 0.0 }])[1], 1.0);
        assert_eq!(nearest_per_sector(&[T { bearing_deg: 344.0, dist_m: 1.0, closing_kmh: 0.0 }])[11], 1.0);
        assert_eq!(nearest_per_sector(&[T { bearing_deg: 345.0, dist_m: 1.0, closing_kmh: 0.0 }])[0], 1.0);
    }

    #[test]
    fn clock_labels() {
        assert_eq!(clock_label(0.0),   "12 O'CLOCK");
        assert_eq!(clock_label(90.0),  "3 O'CLOCK");
        assert_eq!(clock_label(180.0), "6 O'CLOCK");
        assert_eq!(clock_label(270.0), "9 O'CLOCK");
        assert_eq!(clock_label(120.0), "4 O'CLOCK");
        assert_eq!(clock_label(345.0), "12 O'CLOCK"); // rounds up into 12
    }
}
