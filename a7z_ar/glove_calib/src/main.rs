//! Guided glove calibration (A7Z, software-rendered Slint).
//!
//! Reads live flex/accel from the glove over raw L2CAP (l2cap.rs — the same
//! bluetoothd-free central path ar-ble-hub uses), walks the wearer through three
//! poses (open / fist / level) on screen, averages each, and writes
//! /etc/ar-glove/calib.json. ar-ble-hub hot-reloads that file, so the ring's
//! gesture mapping picks up the new calibration without a restart.

mod calib;
mod glove;
mod l2cap;

use std::cell::RefCell;
use std::rc::Rc;
use std::sync::mpsc;
use std::time::{Duration, Instant};

use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use tracing::{error, info};

use calib::Calib;
use glove::Frame;

slint::include_modules!();

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Intro,
    Prep,
    Capture,
    Done,
}

#[derive(Clone, Copy, PartialEq)]
enum Pose {
    Open,
    Fist,
    Level,
}

#[derive(Clone, Copy)]
struct Step {
    kind: Kind,
    pose: Option<Pose>,
    /// For per-finger fist capture: which finger (0..4) this step calibrates.
    finger: Option<usize>,
    secs: f32,
    instr: &'static str,
    hint: &'static str,
}

const FINGER_PREP: [&str; 5] = [
    "请只弯曲 拇指",
    "请只弯曲 食指",
    "请只弯曲 中指",
    "请只弯曲 无名指",
    "请只弯曲 小指",
];
const FINGER_CAP: [&str; 5] = [
    "采集中…(拇指)",
    "采集中…(食指)",
    "采集中…(中指)",
    "采集中…(无名指)",
    "采集中…(小指)",
];

/// Per-finger flow: one whole-hand OPEN baseline, then each finger's FIST curl
/// captured individually (others extended), then the level pose.
fn steps() -> Vec<Step> {
    let mut v = vec![
        Step { kind: Kind::Intro,   pose: None,             finger: None, secs: 3.0, instr: "准备逐指校准", hint: "戴好手套,跟随屏幕逐根完成" },
        Step { kind: Kind::Prep,    pose: Some(Pose::Open), finger: None, secs: 2.5, instr: "请张开五指", hint: "五指尽量张开,保持不动" },
        Step { kind: Kind::Capture, pose: Some(Pose::Open), finger: None, secs: 1.5, instr: "采集中…(张开)", hint: "保持张开" },
    ];
    for i in 0..5 {
        v.push(Step { kind: Kind::Prep,    pose: Some(Pose::Fist), finger: Some(i), secs: 2.5, instr: FINGER_PREP[i], hint: "只弯这一根,其余尽量伸直" });
        v.push(Step { kind: Kind::Capture, pose: Some(Pose::Fist), finger: Some(i), secs: 1.5, instr: FINGER_CAP[i],  hint: "保持弯曲" });
    }
    v.push(Step { kind: Kind::Prep,    pose: Some(Pose::Level), finger: None, secs: 2.5, instr: "手掌水平放平", hint: "手背朝上,静止不动" });
    v.push(Step { kind: Kind::Capture, pose: Some(Pose::Level), finger: None, secs: 1.5, instr: "采集中…(水平)", hint: "保持静止" });
    v.push(Step { kind: Kind::Done,    pose: None,             finger: None, secs: 4.0, instr: "校准完成 ✓", hint: "" });
    v
}

struct State {
    steps: Vec<Step>,
    idx: usize,
    phase_start: Instant,
    bend_sum: [i64; 5],
    bend_cnt: u32,
    acc_sum: [i64; 3],
    acc_cnt: u32,
    calib: Calib,
    last_sample: Option<Instant>,
    latest_bend: [u16; 5],
    saved: bool,
    save_err: Option<String>,
}

impl State {
    fn new() -> Self {
        State {
            steps: steps(),
            idx: 0,
            phase_start: Instant::now(),
            bend_sum: [0; 5],
            bend_cnt: 0,
            acc_sum: [0; 3],
            acc_cnt: 0,
            calib: Calib::default(),
            last_sample: None,
            latest_bend: [0; 5],
            saved: false,
            save_err: None,
        }
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    let (tx, rx) = mpsc::channel::<Frame>();
    std::thread::spawn(move || l2cap::run_glove_reader(tx));

    let ui = CalibWindow::new()?;
    let state = Rc::new(RefCell::new(State::new()));
    let ui_weak = ui.as_weak();

    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(33),
        move || {
            let ui = match ui_weak.upgrade() {
                Some(u) => u,
                None => return,
            };
            let mut st = state.borrow_mut();
            let now = Instant::now();

            // Drain live samples; accumulate during capture steps.
            while let Ok(f) = rx.try_recv() {
                st.last_sample = Some(now);
                st.latest_bend = f.bend;
                let step = st.steps[st.idx];
                if step.kind == Kind::Capture {
                    match step.pose {
                        Some(Pose::Open) | Some(Pose::Fist) => {
                            for i in 0..5 {
                                st.bend_sum[i] += f.bend[i] as i64;
                            }
                            st.bend_cnt += 1;
                        }
                        Some(Pose::Level) => {
                            for i in 0..3 {
                                st.acc_sum[i] += f.accel[i] as i64;
                            }
                            st.acc_cnt += 1;
                        }
                        None => {}
                    }
                }
            }

            let step = st.steps[st.idx];
            let elapsed = now.duration_since(st.phase_start).as_secs_f32();
            let progress = (elapsed / step.secs).clamp(0.0, 1.0);
            let connected = st
                .last_sample
                .map_or(false, |t| now.duration_since(t) < Duration::from_millis(800));

            // Render.
            ui.set_instruction(SharedString::from(step.instr));
            let hint = if step.kind == Kind::Done {
                match &st.save_err {
                    Some(e) => format!("保存失败: {e}"),
                    None => "数据已写入 /etc/ar-glove/calib.json".to_string(),
                }
            } else {
                step.hint.to_string()
            };
            ui.set_hint(SharedString::from(hint));
            ui.set_progress(progress);
            ui.set_connected(connected);
            ui.set_capturing(step.kind == Kind::Capture);
            ui.set_active_finger(step.finger.map(|f| f as i32).unwrap_or(-1));
            let bends: Vec<f32> = st
                .latest_bend
                .iter()
                .map(|&b| (b as f32 / 1500.0).clamp(0.0, 1.0))
                .collect();
            ui.set_bends(ModelRc::new(VecModel::from(bends)));

            // Step transition. Hold on the intro until the glove is actually
            // streaming, so the first capture window never runs empty while the
            // L2CAP reader is still claiming the radio / connecting.
            let hold_intro = step.kind == Kind::Intro && !connected;
            if elapsed >= step.secs && !hold_intro {
                // On leaving a capture step, store its average.
                if step.kind == Kind::Capture {
                    match step.pose {
                        Some(Pose::Open) if st.bend_cnt > 0 => {
                            let c = st.bend_cnt as i64;
                            for i in 0..5 {
                                st.calib.open[i] = (st.bend_sum[i] / c) as i32;
                            }
                        }
                        // Per-finger: only the active finger's curled value is stored.
                        Some(Pose::Fist) if st.bend_cnt > 0 => {
                            if let Some(fi) = step.finger {
                                let c = st.bend_cnt as i64;
                                st.calib.fist[fi] = (st.bend_sum[fi] / c) as i32;
                            }
                        }
                        Some(Pose::Level) if st.acc_cnt > 0 => {
                            let c = st.acc_cnt as i64;
                            for i in 0..3 {
                                st.calib.imu_level[i] = (st.acc_sum[i] / c) as i16;
                            }
                        }
                        _ => {}
                    }
                }

                if st.idx + 1 < st.steps.len() {
                    st.idx += 1;
                    st.phase_start = now;
                    let next = st.steps[st.idx];
                    if next.kind == Kind::Capture {
                        st.bend_sum = [0; 5];
                        st.bend_cnt = 0;
                        st.acc_sum = [0; 3];
                        st.acc_cnt = 0;
                    }
                    if next.kind == Kind::Done && !st.saved {
                        let calib = st.calib.clone();
                        match calib.save(calib::DEFAULT_PATH) {
                            Ok(()) => {
                                st.saved = true;
                                info!(?calib, path = calib::DEFAULT_PATH, "calibration saved");
                            }
                            Err(e) => {
                                error!(%e, "failed to save calibration");
                                st.save_err = Some(e.to_string());
                            }
                        }
                    }
                } else {
                    // Done step elapsed → exit; the launcher restores ring + hub.
                    let _ = slint::quit_event_loop();
                }
            }
        },
    );

    ui.run()?;
    Ok(())
}
