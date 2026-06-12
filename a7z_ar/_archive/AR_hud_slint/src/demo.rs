//! Demo replay engine — cycles through a representative subset of the
//! Python `DEMO_STEPS` every ~3 s with small HR/speed jitter.
//!
//! The full Python list has 27 steps; we pick 6 that cover the key states:
//!   straight driving, right turn (signal on), left turn (signal on),
//!   slight-right, U-turn, and arrival.

use std::time::Duration;

use rand::Rng;
use slint::Weak;

use crate::data::{HudData, TurnDirection};

// Include the generated Slint module so we can name HudWindow.
// (The actual include_modules!() macro lives in main.rs; we reference the
// type alias here via the re-export.)
use crate::HudWindow;

/// One waypoint in the demo route.  Mirrors a single `DEMO_STEPS` dict.
struct Step {
    dest: &'static str,
    time: &'static str,
    dist: &'static str,
    spd: i32,
    loc: &'static str,
    turn: &'static str,
    tdist: &'static str,
    ls: bool,
    rs: bool,
    hr: i32,
    lat: f64,
    lon: f64,
}

/// 6 representative steps drawn from `demo_source.py`:
///   [0] straight at 42 km/h, [1] right-turn with RS signal,
///   [2] left-turn with LS signal, [4] slight-right,
///   [10] U-turn at destination start, [9] arrival / speed=0.
static DEMO_STEPS: &[Step] = &[
    // Straight cruise — 围头路
    Step {
        dest: "围头湾", time: "00:10", dist: "4.2km", spd: 42,
        loc: "围头路", turn: "S", tdist: "1.5km",
        ls: false, rs: false, hr: 74, lat: 24.5095, lon: 118.6235,
    },
    // Right turn approaching — 科教园南门
    Step {
        dest: "围头湾", time: "00:11", dist: "4.5km", spd: 28,
        loc: "科教园南门", turn: "R", tdist: "100m",
        ls: false, rs: true, hr: 72, lat: 24.5202, lon: 118.6132,
    },
    // Left turn — 金井大道
    Step {
        dest: "围头湾", time: "00:06", dist: "2.8km", spd: 35,
        loc: "围头路/金井大道", turn: "L", tdist: "300m",
        ls: true, rs: false, hr: 76, lat: 24.4860, lon: 118.6380,
    },
    // Slight-right — 塘东沙堤
    Step {
        dest: "塘东村", time: "00:01", dist: "0.5km", spd: 25,
        loc: "塘东沙堤", turn: "SR", tdist: "200m",
        ls: false, rs: false, hr: 80, lat: 24.4892, lon: 118.6360,
    },
    // U-turn — leaving 围头湾 towards 塘东村
    Step {
        dest: "塘东村", time: "00:08", dist: "3.2km", spd: 12,
        loc: "围头湾", turn: "U", tdist: "50m",
        ls: false, rs: false, hr: 82, lat: 24.4452, lon: 118.6700,
    },
    // Arrival — speed 0, turn = N (none)
    Step {
        dest: "围头湾", time: "00:00", dist: "0.0km", spd: 0,
        loc: "围头湾", turn: "N", tdist: "到达",
        ls: false, rs: false, hr: 80, lat: 24.4452, lon: 118.6700,
    },
];

/// Spawn the demo thread.  Calls `slint::invoke_from_event_loop` to push
/// every update safely onto the Slint event loop.
///
/// `step_secs`: nominal seconds per waypoint (default 3.0).
pub fn run(window: Weak<HudWindow>, step_secs: f64) {
    std::thread::Builder::new()
        .name("demo-source".into())
        .spawn(move || {
            let mut rng = rand::thread_rng();
            let n = DEMO_STEPS.len();
            let mut idx = 0usize;

            loop {
                let step = &DEMO_STEPS[idx];

                // Small jitter so HR/speed feel alive (same as Python demo)
                let hr  = (step.hr  + rng.gen_range(-3..=3)).max(0);
                let spd = if step.spd > 0 {
                    (step.spd + rng.gen_range(-2..=2)).max(0)
                } else {
                    0
                };

                let data = HudData {
                    heart_rate:           hr,
                    speed:                spd,
                    destination:          step.dest.into(),
                    remaining_time:       step.time.into(),
                    remaining_distance:   step.dist.into(),
                    current_location:     step.loc.into(),
                    next_turn_direction:  TurnDirection::parse(step.turn),
                    next_turn_distance:   step.tdist.into(),
                    left_signal:          step.ls,
                    right_signal:         step.rs,
                    lat:                  step.lat,
                    lon:                  step.lon,
                };

                // Clone for the closure (move into event loop)
                let d = data.clone();
                let w = window.clone();
                slint::invoke_from_event_loop(move || {
                    if let Some(win) = w.upgrade() {
                        win.set_heart_rate(d.heart_rate);
                        win.set_speed(d.speed);
                        win.set_destination(d.destination.into());
                        win.set_remaining_time(d.remaining_time.into());
                        win.set_remaining_distance(d.remaining_distance.into());
                        win.set_current_location(d.current_location.into());
                        win.set_turn_label(d.next_turn_direction.label().into());
                        win.set_turn_distance(d.next_turn_distance.into());
                        win.set_left_signal(d.left_signal);
                        win.set_right_signal(d.right_signal);
                    }
                })
                .ok(); // ignore if event loop already shut down

                // Jitter: ±200 ms around the nominal step duration
                let jitter_ms = rng.gen_range(-200i64..=200);
                let sleep_ms  = ((step_secs * 1000.0) as i64 + jitter_ms).max(500) as u64;
                std::thread::sleep(Duration::from_millis(sleep_ms));

                idx = (idx + 1) % n;
            }
        })
        .expect("failed to spawn demo-source thread");
}
