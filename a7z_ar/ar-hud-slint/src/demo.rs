//! Demo data source — V2.
//!
//! Drives the synthetic feed used in `--demo` mode. Two parallel storylines:
//!   1. **Route progression**: cycles 8 waypoints from the original
//!      `ar_hud_linux/demo_source.py` so the legacy navigation panel
//!      (destination / ETA / location / turn arrow) keeps moving.
//!   2. **Radar state-machine cycle**: synthesises one approaching vehicle
//!      that walks through EMPTY → TRACKED → CLOSING → CRITICAL → CLEAR
//!      over roughly 28 s on lane 1 (centre), then repeats on a different
//!      lane. This is the only way a reviewer can verify all four bar
//!      states + the threat banner without a real radar.
//!
//! Frame rate: 10 Hz (100 ms tick) — matches the spec's sensor ingest rate
//! (Behavior.md §8). The Slint side interpolates between frames for 90 Hz.

use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};

use crate::data::{HudData, RadarThreat, TurnDirection};
use crate::gps_sim::GpsWalker;

struct Step {
    dest: &'static str,
    time: &'static str,
    dist: &'static str,
    spd_kmh: f32,
    loc: &'static str,
    turn: &'static str,
    tdist: &'static str,
    ls: bool,
    rs: bool,
    hr: i32,
    lat: f64,
    lon: f64,
    /// True heading at this waypoint, in degrees (0 = North).
    heading: f32,
}

// 8 demo waypoints — kept short for fast cycle visibility.
// dest = NEXT road (shown in TurnCue), loc = current road (under compass).
static STEPS: &[Step] = &[
    Step { dest: "科教园南路", time: "00:12", dist: "4.8km", spd_kmh: 15.4, loc: "福大科教园", turn: "S",  tdist: "200m",  ls: false, rs: false, hr: 70,  lat: 24.5235, lon: 118.6090, heading: 178.0 },
    Step { dest: "围头路",     time: "00:11", dist: "4.5km", spd_kmh: 28.7, loc: "科教园南门", turn: "R",  tdist: "100m",  ls: false, rs: true,  hr: 72,  lat: 24.5202, lon: 118.6132, heading: 095.0 },
    Step { dest: "金井大道",   time: "00:06", dist: "2.8km", spd_kmh: 34.6, loc: "围头路",     turn: "L",  tdist: "300m",  ls: true,  rs: false, hr: 138, lat: 24.4860, lon: 118.6380, heading: 047.0 },
    Step { dest: "围头大道",   time: "00:04", dist: "1.7km", spd_kmh: 38.2, loc: "金井大道",   turn: "SR", tdist: "200m",  ls: false, rs: false, hr: 154, lat: 24.4660, lon: 118.6540, heading: 132.0 },
    Step { dest: "围头湾",     time: "00:00", dist: "0.0km", spd_kmh: 0.0,  loc: "围头大道",   turn: "N",  tdist: "到达",  ls: false, rs: false, hr: 142, lat: 24.4452, lon: 118.6700, heading: 132.0 },
    Step { dest: "围头大道",   time: "00:08", dist: "3.2km", spd_kmh: 12.1, loc: "围头湾",     turn: "U",  tdist: "50m",   ls: false, rs: false, hr: 117, lat: 24.4452, lon: 118.6700, heading: 312.0 },
    Step { dest: "塘东沙堤",   time: "00:01", dist: "0.5km", spd_kmh: 25.4, loc: "围头大道",   turn: "SL", tdist: "200m",  ls: false, rs: false, hr: 132, lat: 24.4892, lon: 118.6360, heading: 224.0 },
    Step { dest: "福大东门",   time: "00:07", dist: "2.8km", spd_kmh: 45.8, loc: "围头路",     turn: "S",  tdist: "1.2km", ls: false, rs: false, hr: 158, lat: 24.5070, lon: 118.6200, heading: 010.0 },
];

/// Spawn the demo thread. Pushes a fresh HudData every 100 ms.
pub fn run(tx: Sender<HudData>) {
    std::thread::Builder::new()
        .name("demo-source-v2".into())
        .spawn(move || {
            let t0 = Instant::now();
            let mut last_step_idx: usize = usize::MAX;
            let mut last_tick = Instant::now();
            let mut walker = GpsWalker::default();
            loop {
                let elapsed = t0.elapsed().as_secs_f32();
                let now = Instant::now();
                let dt = now.duration_since(last_tick).as_secs_f64();
                last_tick = now;
                let gps = walker.tick(dt);
                // Step every 4 s
                let step_idx = ((elapsed / 4.0) as usize) % STEPS.len();
                let s = &STEPS[step_idx];

                // Per-step small jitter (deterministic, not RNG — repeatable)
                let phase = (elapsed * 1.7).sin();
                let hr = (s.hr as f32 + phase * 3.0).max(0.0) as i32;
                // Speed/heading now come from the GPS simulator so the map
                // viewport and on-screen telemetry stay in sync.
                let speed_kmh = gps.speed_kmh;
                let heading_deg = gps.heading_deg;

                // OmniThreatRingV2 demo: 4 threats spread around the bearing
                // circle, each oscillating in distance so the ring shows arcs
                // in several directions cycling through TRACKED/CLOSING/CRITICAL
                // bands without waiting for a state-machine. `bearing_deg` is
                // heading-relative (0 = ahead, CW): the ring bins these into
                // its 12 sectors.
                let mut threats: Vec<RadarThreat> = Vec::new();
                let osc = |freq_hz: f32, phase: f32| {
                    ((elapsed * freq_hz * std::f32::consts::TAU + phase).sin() + 1.0) * 0.5
                };
                // A — "tour" threat: orbits the full 360° at ~18°/s while its
                // distance sweeps the whole 20..140 m range (all three states).
                threats.push(RadarThreat {
                    bearing_deg: (elapsed * 18.0).rem_euclid(360.0),
                    dist_m: 20.0 + osc(0.07, 0.0) * 120.0,        // 20 .. 140
                    closing_kmh: 10.0 + osc(0.30, 1.0) * 12.0,
                });
                // B — right-rear, dithers CRITICAL ↔ CLOSING.
                threats.push(RadarThreat {
                    bearing_deg: 135.0 + osc(0.13, 2.0) * 20.0 - 10.0, // ~125..145
                    dist_m: 30.0 + osc(0.22, 2.0) * 35.0,         // 30 .. 65
                    closing_kmh: 22.0 + osc(0.32, 0.5) * 10.0,
                });
                // C — left side, dithers CLOSING ↔ TRACKED.
                threats.push(RadarThreat {
                    bearing_deg: 270.0 + osc(0.10, 1.0) * 30.0 - 15.0, // ~255..285
                    dist_m: 60.0 + osc(0.18, 4.0) * 45.0,         // 60 .. 105
                    closing_kmh: 8.0 + osc(0.25, 1.5) * 6.0,
                });
                // D — dead ahead, mostly TRACKED green dipping toward CLOSING.
                threats.push(RadarThreat {
                    bearing_deg: 0.0,
                    dist_m: 85.0 + osc(0.15, 3.0) * 50.0,         // 85 .. 135
                    closing_kmh: 4.0 + osc(0.20, 0.0) * 4.0,
                });

                // Battery slow-drains then resets — 100 → 18 over 60 s
                let bat_cycle = elapsed.rem_euclid(60.0);
                let battery_pct = (100.0 - bat_cycle * 1.35).clamp(8.0, 100.0) as u8;

                let data = HudData {
                    heart_rate: hr,
                    speed: speed_kmh as i32,
                    destination: s.dest.to_string(),
                    remaining_time: s.time.to_string(),
                    remaining_distance: s.dist.to_string(),
                    current_location: s.loc.to_string(),
                    next_turn_direction: TurnDirection::parse(s.turn),
                    next_turn_distance: s.tdist.to_string(),
                    left_signal: s.ls,
                    right_signal: s.rs,
                    lat: gps.lat,
                    lon: gps.lon,

                    speed_kmh,
                    heading_deg,
                    satellites: 9,
                    battery_pct,
                    ride_duration_s: elapsed as u32,
                    radar_threats: threats,
                    bt_connected: true,
                    ant_connected: true,
                    gps_ok: true,
                    radar_ok: true,
                };

                // Log first arrival into each new step for verification
                if step_idx != last_step_idx {
                    last_step_idx = step_idx;
                }

                if tx.send(data).is_err() { break; }
                std::thread::sleep(Duration::from_millis(100));
            }
        })
        .expect("demo thread spawn failed");
}
