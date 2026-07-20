//! ar-ble-hub — A7Z sole BLE-central hub (Item 2 of the v2 connection scheme).
//!
//! One process owns hci0 and fans out:
//!   * glove frames  → input plane (InputSink; uinput delivery is TODO) and the
//!                     override gesture → mode arbiter.
//!   * helmet frames → telemetry forward to ar-hud (unix-socket forward is TODO)
//!   * helmet/home presence → UI mode arbitration with hysteresis (mode.rs):
//!       leaving home → Bike, returning → Home. See docs §9.
//!
//! Status: skeleton. The BLE engine, glove frame parsing, mode arbitration and
//! home-WiFi detection are real; input delivery (uinput) and helmet-telemetry
//! forwarding are logged stubs marked TODO.

mod ble;
mod calib;
mod gesture;
mod glove;
mod helmet_sock;
mod home;
mod input;
mod kalman;
mod keymap;
mod keysink;
mod l2cap;
mod mode;
mod press;
mod registry;
mod roll;
mod sim;
mod telemetry_sim;

use std::time::Duration;

use anyhow::Result;
use tokio::select;
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::broadcast;
use tokio::sync::mpsc::unbounded_channel;
use tracing::{debug, error, info, warn};

use ble::HubEvent;
use calib::{Calib, DynCalib};
use gesture::{IndexEvent, IndexPress};
use kalman::BendBank;
use keymap::{Action, KeyMap};
use keysink::KeySink;
use mode::ModeArbiter;
use press::{GripDismissDetector, PressPatternSolver, SignalState};
use registry::SourceKind;
use roll::RollSolver;

/// How often the arbiter re-checks home WiFi and applies hysteresis.
const TICK: Duration = Duration::from_secs(2);

/// A collision alert stays armed this long from the first `WARN:1`. Matches the
/// 200U's 15 s crash-cancel window (BLE_SEND_API_for_A7Z.md §5) plus ~1 s BLE
/// grace. The 200U sends `WARN:1` only (never `WARN:0`; it just stops when the
/// window closes), so this self-expiry is the sole clear path besides a
/// successful cancel — the window start is the first WARN:1 (not refreshed).
const COLLISION_WINDOW: Duration = Duration::from_secs(16);

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    info!("ar-ble-hub starting — sole hci0 owner (helmet + glove input + mode arbiter)");

    let mut sigterm = signal(SignalKind::terminate())?;
    let mut sigint = signal(SignalKind::interrupt())?;

    // AR_GLOVE_SIM=1 bypasses the BLE engine entirely (hci0 stays free — avoids
    // the ar-mode-switcher conflict) and drives synthetic glove frames straight
    // through KeyMap → KeySink so the radial ring can be verified without a glove.
    if std::env::var("AR_GLOVE_SIM").as_deref() == Ok("1") {
        select! {
            r = run_sim() => match r {
                Ok(()) => warn!("sim loop exited"),
                Err(e) => error!(?e, "sim exited with error"),
            },
            _ = sigterm.recv() => info!("SIGTERM received"),
            _ = sigint.recv()  => info!("SIGINT received"),
        }
        info!("sim shutdown");
        return Ok(());
    }

    let (tx, mut rx) = unbounded_channel::<HubEvent>();

    // Glove input arrives over a raw-L2CAP ATT socket on a dedicated blocking
    // thread (bluetoothd is stopped and the radio is forced central-only; see
    // l2cap.rs for why bluer/bluetoothd can't connect on this controller). It
    // feeds the same HubEvent channel the old bluer engine used, so the 解算
    // path below — calib → gesture/roll → uinput — is unchanged.
    // Helmet address is discovered by the glove reader's pre-scan (the radio can't
    // be scanned while a link is held) and shared with the helmet reader here.
    // Shared single-LE-initiator lock — a thin serialiser around each reader's
    // open_att (ATT-channel attach) and the helmet/radar name-scan. Route B
    // (2026-07-06) has the KERNEL own background auto-connect (`btmgmt add-device
    // -a 2`, bench-proven no power-cycle), so readers only ATTACH to ACLs the
    // kernel brings up — this lock is belt-and-braces against overlapping
    // controller-disruptive ops. See l2cap::RadioLock.
    let radio: l2cap::RadioLock = std::sync::Arc::new(std::sync::Mutex::new(()));
    // Coalesced name-scan cache shared by the helmet + radar readers: when both
    // by-name peers are absent, the second reader reuses the first's fresh scan
    // instead of power-cycling hci0 (dropping every live ACL) a second time.
    let scan_cache: l2cap::ScanCache = std::sync::Arc::new(std::sync::Mutex::new(None));

    let tx_glove = tx.clone();
    let radio_glove = radio.clone();
    std::thread::spawn(move || l2cap::run_glove_reader(tx_glove, radio_glove));

    // Second glove: both hands stay connected in BOTH modes (no seesaw, no
    // reconnect blip on mode switch). Frames self-identify via hand_bit; plane
    // gating below keeps each hand's vocabulary scoped to its mode.
    let tx_glove2 = tx.clone();
    let radio_glove2 = radio.clone();
    std::thread::spawn(move || l2cap::run_glove2_reader(tx_glove2, radio_glove2));

    // Helmet telemetry: hold the helmet via a raw L2CAP central and relay its
    // frames to ar-hud over the unix socket. Gated by AR_HELMET=1 / AR_HELMET_ADDR.
    // `light_sync` carries the latched turn-signal state to the helmet pump, which
    // mirrors it onto the 200helmet's 0xFFE2 light char (WS2812 strips).
    let light_sync: l2cap::LightSync = Default::default();
    // Collision-alert state: the helmet reader mirrors the 200U telemetry `warn`
    // bit into this cell (Some(start)=alarm active, None=clear); the right-glove
    // press plane in handle_event reads it to ARM the grip×5 dismiss detector.
    let collision_alert: l2cap::CollisionAlert =
        std::sync::Arc::new(std::sync::Mutex::new(None));
    let tx_helmet = tx.clone();
    let light_helmet = light_sync.clone();
    let radio_helmet = radio.clone();
    let alert_helmet = collision_alert.clone();
    let scan_helmet = scan_cache.clone();
    std::thread::spawn(move || {
        l2cap::run_helmet_reader(tx_helmet, light_helmet, radio_helmet, alert_helmet, scan_helmet)
    });

    // Radar threat ring: hold ar_radar via a raw L2CAP central and relay its
    // RADAR:/RADAR_OK: lines to the SAME socket as the helmet. Gated by AR_RADAR=1 /
    // AR_RADAR_ADDR; additive (no-op when unset). Does NOT affect mode arbitration.
    let tx_radar = tx.clone();
    // Last reader takes the original radio + scan-cache handles (no further use below).
    std::thread::spawn(move || l2cap::run_radar_reader(tx_radar, radio, scan_cache));

    // Web-triggered collision cancel. The ar-screen-web page's "取消警报" button
    // touches /run/ar-cancel-request; this thread polls its mtime and, on any
    // change, forces one cancel=1 downlink (same 0xFFE2 write as the grip×5
    // gesture) so the alarm can be dismissed from a phone/browser when the glove
    // grip is impractical. The 200U latches cancel=1, so a single write suffices.
    {
        let light_web = light_sync.clone();
        std::thread::spawn(move || {
            let path = "/run/ar-cancel-request";
            // Seed from the current mtime so a file left over from a prior run
            // doesn't fire a phantom cancel at startup.
            let mut last = std::fs::metadata(path).and_then(|m| m.modified()).ok();
            loop {
                std::thread::sleep(Duration::from_millis(200));
                if let Ok(m) = std::fs::metadata(path).and_then(|m| m.modified()) {
                    if last != Some(m) {
                        last = Some(m);
                        info!("web cancel trigger → collision cancel=1");
                        // Raise cancel=1 + bump seq. The helmet pump writes the
                        // frame once and then self-clears the bit at the point of
                        // delivery (see connect_and_pump_helmet), so it never
                        // lingers into later turn-signal frames. No timer here —
                        // a fixed delay races the pump's variable iteration.
                        bump_light_cancel(&light_web);
                    }
                }
            }
        });
    }

    // ── web-driven control cells (mode switch + telemetry sim) ──────────────
    // Shared with the consume loop's arbiter / sim injector below; set by the
    // file-watcher threads that mirror the /cancel pattern (web writes a trigger
    // file under /run, ar-ble-hub polls its mtime).
    let mode_req: std::sync::Arc<std::sync::Mutex<Option<mode::ModeReq>>> =
        std::sync::Arc::new(std::sync::Mutex::new(None));
    let sim_state: std::sync::Arc<std::sync::Mutex<telemetry_sim::SimState>> =
        std::sync::Arc::new(std::sync::Mutex::new(telemetry_sim::SimState::default()));

    // Web mode switch: ar-screen-web's mode buttons touch /run/ar-mode-request
    // with "home"/"bike"/"auto"; poll its mtime and hand the target to the arbiter
    // (via mode_req) so the web pins a mode exactly like the glove Victory gesture.
    {
        let mode_req_w = mode_req.clone();
        std::thread::spawn(move || {
            let path = "/run/ar-mode-request";
            let mut last = std::fs::metadata(path).and_then(|m| m.modified()).ok();
            loop {
                std::thread::sleep(Duration::from_millis(200));
                if let Ok(m) = std::fs::metadata(path).and_then(|m| m.modified()) {
                    if last != Some(m) {
                        last = Some(m);
                        let tok = std::fs::read_to_string(path)
                            .unwrap_or_default()
                            .split_whitespace()
                            .next()
                            .unwrap_or("")
                            .to_string();
                        let req = if tok.eq_ignore_ascii_case("auto") {
                            Some(mode::ModeReq::Auto)
                        } else {
                            mode::Mode::parse(&tok).map(mode::ModeReq::Set)
                        };
                        match req {
                            Some(r) => {
                                info!(?r, "web mode request");
                                *mode_req_w.lock().unwrap() = Some(r);
                            }
                            None => warn!(tok, "web mode request: unknown target"),
                        }
                    }
                }
            }
        });
    }

    // Web sim controls: ar-screen-web's 骑行模拟 writes /run/ar-sim-request as
    // JSON {enabled,hr,gnss}; poll its mtime and update the shared sim state the
    // 1 Hz injector task (in the consume loop) reads.
    {
        let sim_w = sim_state.clone();
        std::thread::spawn(move || {
            let path = "/run/ar-sim-request";
            let mut last = std::fs::metadata(path).and_then(|m| m.modified()).ok();
            loop {
                std::thread::sleep(Duration::from_millis(200));
                if let Ok(m) = std::fs::metadata(path).and_then(|m| m.modified()) {
                    if last != Some(m) {
                        last = Some(m);
                        let content = std::fs::read_to_string(path).unwrap_or_default();
                        if let Some(ns) = parse_sim(&content) {
                            info!(?ns, "web sim request");
                            *sim_w.lock().unwrap() = ns;
                        }
                    }
                }
            }
        });
    }

    drop(tx); // readers hold the senders; rx closes only if they all exit

    let consume = async {
        // Glove 解算 state: the A7Z normalises flex (calib) and derives gestures
        // + wrist roll itself (the glove ships raw). Calibration hot-reloads when
        // the standalone glove_calib app rewrites the file.
        let mut calib_l = calib::HotCalib::new(calib::LEFT_PATH);
        let mut calib_r = calib::HotCalib::new(calib::RIGHT_PATH);
        info!(left = ?calib_l.calib, right = ?calib_r.calib, "per-hand glove calibration loaded");
        // Raw-on-wire smoothing: one Kalman bank per hand (2026-07-03 —
        // firmware ships raw channels; the hub owns calib + Kalman + judging).
        let mut kal_l = BendBank::new();
        let mut kal_r = BendBank::new();
        // LEFT glove index-only nav (its middle+ring flex channels died
        // 2026-07-08 — raw stuck at 1000): a short index curl = tap (→ Select /
        // 进下级), a long curl = hold (→ Back / 关掉). Replaces the
        // Open/Fist/Pinch/Victory pose classifier, which needed the now-dead
        // middle finger to tell a hook from a fist. Mode toggle / summon move to
        // the H key / web console; wrist roll (rolls) still navigates.
        let mut index_press = IndexPress::new();
        let mut rolls = RollSolver::new();
        // LEFT-glove dynamic flex calibration: learns each finger's min/max live
        // from the raw stream (the glove ships proportional raw and no longer
        // asserts a trustworthy PC calib), then normalises INVERTED (high=bent)
        // with the confirmed physical→finger remap. Revives the middle/ring
        // channels that stale fixed calib had pinned. LEFT-only state, so one
        // instance here alongside the other left-hand solvers.
        let mut dyn_calib = DynCalib::new();
        // Right pressure glove (hand_bit==1) plane: press-pattern vocabulary +
        // turn-signal latch. Entirely separate state from the flex-pose solvers.
        let mut press = PressPatternSolver::new();
        let mut signals = SignalState::new();
        // Collision-alert dismiss plane: five whole-hand grip→release clenches
        // acknowledge an active alarm. Armed only while `collision_alert` is Some;
        // entirely separate from the turn-signal press state above.
        let mut grip_dismiss = GripDismissDetector::new();

        let mut keysink = match KeySink::new() {
            Ok(s) => {
                info!("uinput keyboard ready — glove gestures drive ring keys");
                Some(s)
            }
            Err(e) => {
                warn!(?e, "no /dev/uinput sink (need root?) — glove actions logged only");
                None
            }
        };
        let mut arbiter = ModeArbiter::new();
        // Helmet telemetry forward: frames read over raw L2CAP are relayed to
        // ar-hud via a unix socket (ar-hud no longer owns hci0). See helmet_sock.
        let helmet_tx = helmet_sock::spawn();
        // Web-controlled sim telemetry injector: 1 Hz, when enabled, emit HR/GNSS
        // lines onto the SAME helmet socket the real 200U uses, so ar-hud renders a
        // simulated rider with no ar-hud change. Real radar (RADAR: lines from the
        // 3588 reader) rides the same socket untouched — different keys.
        {
            let sim_inj = sim_state.clone();
            let tx_inj = helmet_tx.clone();
            tokio::spawn(async move {
                let mut rng = telemetry_sim::Rng::new();
                let mut walker = telemetry_sim::TrajWalker::default();
                let mut cur_traj: Vec<(f64, f64)> = Vec::new();
                let mut iv = tokio::time::interval(Duration::from_secs(1));
                loop {
                    iv.tick().await;
                    let st = sim_inj.lock().unwrap().clone();
                    if !st.enabled {
                        continue;
                    }
                    // Reset the walker when the web redraws the trajectory.
                    if st.traj != cur_traj {
                        cur_traj = st.traj.clone();
                        walker = telemetry_sim::TrajWalker::default();
                    }
                    let _ = tx_inj.send(telemetry_sim::build_line(&st, &mut rng, &mut walker, 1.0));
                }
            });
        }
        let mut tick = tokio::time::interval(TICK);
        loop {
            select! {
                ev = rx.recv() => match ev {
                    Some(ev) => handle_event(
                        &calib_l.calib, &calib_r.calib, &mut kal_l, &mut kal_r,
                        &mut dyn_calib, &mut index_press, &mut rolls, &mut press,
                        &mut signals, &mut grip_dismiss, &collision_alert,
                        &light_sync, &mut keysink, &mut arbiter,
                        &helmet_tx, ev,
                    ).await,
                    None => break, // engine dropped the sender
                },
                _ = tick.tick() => {
                    // Apply any web-requested mode change before the arbiter ticks
                    // so a /mode home|bike|auto takes effect within one tick.
                    if let Some(req) = mode_req.lock().unwrap().take() {
                        match req {
                            mode::ModeReq::Set(m) => arbiter.set_manual(m),
                            mode::ModeReq::Auto => arbiter.clear_manual(),
                        }
                    }
                    arbiter.tick().await;
                    // Auto-expire a forgotten turn signal (90 s) — a stale
                    // blinker misleads traffic behind, worse than none.
                    for line in signals.tick(std::time::Instant::now()) {
                        info!(line = %String::from_utf8_lossy(&line).trim_end(), "turn signal expired");
                        let _ = helmet_tx.send(line);
                    }
                    sync_light(&light_sync, &signals);
                    // Idempotent LS/RS replay: the toggle lines are edges and
                    // are lost to an ar-hud that (re)connects after them (the
                    // broadcast keeps no history) — resending the latched
                    // snapshot every tick converges the glasses within ~2 s
                    // after any hud restart/reconnect.
                    for line in signals.snapshot_lines() {
                        let _ = helmet_tx.send(line);
                    }
                    if calib_l.reload_if_changed() {
                        info!(calib = ?calib_l.calib, "left glove calibration reloaded");
                    }
                    if calib_r.reload_if_changed() {
                        info!(calib = ?calib_r.calib, "right glove calibration reloaded");
                    }
                }
            }
        }
    };

    select! {
        _ = consume => warn!("event consumer exited (channel closed)"),
        _ = sigterm.recv() => info!("SIGTERM received"),
        _ = sigint.recv()  => info!("SIGINT received"),
    }

    // D2 fix (bike-hci0-unify): do NOT tear down the UI units on hub shutdown.
    // ar-glove has Restart=always, so a transient exit/restart must not blank
    // whatever UI is up. The arbiter re-asserts the correct mode on its next
    // tick after restart. Stopping both here is what black-screened bike mode.
    info!("shutdown: leaving UI units running (no stop_all)");
    Ok(())
}

/// Run the synthetic-glove driver loop: script → KeyMap → KeySink, forever.
/// Never returns `Ok` under normal operation; the caller races it against
/// shutdown signals.
async fn run_sim() -> Result<()> {
    info!("AR_GLOVE_SIM=1 — synthetic glove driver (BLE engine NOT started)");
    let mut sink = match KeySink::new() {
        Ok(s) => s,
        Err(e) => {
            error!(?e, "failed to open /dev/uinput (run as root) — aborting sim");
            return Err(e.into());
        }
    };
    info!("uinput keyboard created — looping demo gesture script");
    loop {
        // Fresh KeyMap per cycle so roll starts from a clean baseline.
        let mut keymap = KeyMap::new();
        for step in sim::script() {
            tokio::time::sleep(step.delay).await;
            let actions = keymap.feed(&step.frame);
            info!(note = step.note, ?actions, "sim frame");
            for action in actions {
                if let Err(e) = sink.send(action) {
                    warn!(?e, ?action, "keysink send failed");
                }
            }
        }
    }
}

/// Mirror the latched turn-signal state into the cell the helmet pump watches;
/// it writes 0xFFE2 (200helmet light strips) whenever `seq` advances. Bumping
/// `seq` only on change keeps the pump's BLE writes change-triggered.
fn sync_light(light: &l2cap::LightSync, signals: &SignalState) {
    let (left, right) = signals.state();
    let mut g = light.lock().unwrap();
    if g.left != left || g.right != right {
        g.left = left;
        g.right = right;
        g.seq = g.seq.wrapping_add(1);
    }
}

/// Set the collision-dismiss `cancel` bit in the shared LightCmd, bumping `seq`
/// so the helmet pump emits a fresh 6-segment frame (`210,head,left,right,cancel,
/// 211`). Edge-triggered: a no-op (no seq bump, no redundant BLE write) when the
/// bit already equals `on`. `cancel` is raised on the grip×5 dismiss and lowered
/// once the 200U clears its `warn` bit (CollisionAlert Some→None).
fn set_light_cancel(light: &l2cap::LightSync, on: bool) {
    let mut g = light.lock().unwrap();
    if g.cancel != on {
        g.cancel = on;
        g.seq = g.seq.wrapping_add(1);
    }
}

/// Force `cancel = true` and ALWAYS bump `seq`, even when it was already true.
/// Unlike `set_light_cancel` (edge-only), this guarantees a fresh 6-segment
/// downlink write on EVERY completed grip×5 dismiss. Rationale: the helmet pump
/// discards the 0xFFE2 write's ATT response (`let _ = att_read_until`), so a
/// lost/rejected write is invisible; but once `cancel` has latched true the
/// false→true edge never fires again, so `set_light_cancel(true)` could not
/// retry it. Bumping `seq` unconditionally lets the rider re-send by simply
/// gripping five more times. The alert-clear path still lowers `cancel` to 0 via
/// `set_light_cancel(light, false)`.
fn bump_light_cancel(light: &l2cap::LightSync) {
    let mut g = light.lock().unwrap();
    g.cancel = true;
    g.seq = g.seq.wrapping_add(1);
}

/// Parse the web sim-control JSON
/// (`{enabled,hr_min,hr_max,spd_min,spd_max,gnss,road_info,traj:[[lat,lon],..]}`)
/// written to /run/ar-sim-request into a `SimState`. Returns None on malformed
/// JSON so a half-written file never clobbers the live state. HR/speed bounds are
/// clamped to sane bands; trajectory points to valid geographic ranges.
fn parse_sim(s: &str) -> Option<telemetry_sim::SimState> {
    let v: serde_json::Value = serde_json::from_str(s).ok()?;
    let d = telemetry_sim::SimState::default();
    let uc = |k: &str, def: u16, lo: u64, hi: u64| -> u16 {
        v.get(k)
            .and_then(|x| x.as_u64())
            .map(|n| n.clamp(lo, hi) as u16)
            .unwrap_or(def)
    };
    let traj: Vec<(f64, f64)> = v
        .get("traj")
        .and_then(|x| x.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|p| {
                    let a = p.as_array()?;
                    let lat = a.first()?.as_f64()?;
                    let lon = a.get(1)?.as_f64()?;
                    ((-90.0..=90.0).contains(&lat) && (-180.0..=180.0).contains(&lon))
                        .then_some((lat, lon))
                })
                .collect()
        })
        .unwrap_or_default();
    Some(telemetry_sim::SimState {
        enabled: v.get("enabled").and_then(|x| x.as_bool()).unwrap_or(false),
        hr_min: uc("hr_min", d.hr_min, 30, 220),
        hr_max: uc("hr_max", d.hr_max, 30, 220),
        spd_min: uc("spd_min", d.spd_min, 0, 120),
        spd_max: uc("spd_max", d.spd_max, 0, 120),
        gnss: v.get("gnss").and_then(|x| x.as_bool()).unwrap_or(true),
        road_info: v.get("road_info").and_then(|x| x.as_bool()).unwrap_or(true),
        traj,
    })
}

/// `AR_GLOVE_TRACE=1` → log normalised bend + raw flex every frame (gesture
/// tuning / pinch diagnosis). Off by default to keep the steady-state log quiet.
fn glove_trace() -> bool {
    std::env::var("AR_GLOVE_TRACE").as_deref() == Ok("1")
}

/// Interim LEFT-glove finger mask (2026-07-16). The left glove's on-device
/// calibration is stale, so its middle+ring channels report stuck-active (1000) at
/// rest — false presses/gestures. Until the glove is recalibrated/reflashed we zero
/// the masked LEFT fingers on the normalised bend so they cannot drive input.
/// Parsed ONCE from `AR_LGLOVE_MASK`:
///   * unset            → default mask fingers 2,3 (middle,ring)
///   * "none" / "off" / "" → no mask (glove fixed / restore full function)
///   * CSV of indices   → mask exactly those (thumb=0 … pinky=4)
fn left_glove_mask() -> [bool; 5] {
    static MASK: std::sync::OnceLock<[bool; 5]> = std::sync::OnceLock::new();
    *MASK.get_or_init(|| {
        let mut m = [false; 5];
        match std::env::var("AR_LGLOVE_MASK") {
            Err(_) => {
                m[2] = true; // middle
                m[3] = true; // ring
            }
            Ok(v) => {
                let v = v.trim();
                if !(v.is_empty()
                    || v.eq_ignore_ascii_case("none")
                    || v.eq_ignore_ascii_case("off"))
                {
                    for tok in v.split(',') {
                        if let Ok(i) = tok.trim().parse::<usize>() {
                            if i < 5 {
                                m[i] = true;
                            }
                        }
                    }
                }
            }
        }
        if m.iter().any(|&b| b) {
            info!(mask = ?m, "left glove: interim finger mask active (stale calib — recalibrate to clear; AR_LGLOVE_MASK=none disables)");
        }
        m
    })
}

/// `AR_IMU_TRACE=1` → log the raw gravity vector at ~5.6Hz (wrist-roll axis
/// calibration). Off by default.
fn imu_trace() -> bool {
    std::env::var("AR_IMU_TRACE").as_deref() == Ok("1")
}

/// Route one engine event to its plane.
/// Live per-hand glove snapshot for the calibration web page
/// (`glove_calib_web.py` serves `/run/ar-glove-live.json`). Additive: only a
/// throttled tmpfs write in the glove path — no existing logic touched.
struct HandSnap {
    raw: [u16; 5],
    norm: [i32; 5],
    open: [i32; 5],
    fist: [i32; 5],
    gesture: glove::Gesture,
    seq: u8,
    at: std::time::Instant,
}
struct GloveLive {
    left: Option<HandSnap>,
    right: Option<HandSnap>,
    last_write: std::time::Instant,
}
static GLOVE_LIVE: std::sync::OnceLock<std::sync::Mutex<GloveLive>> = std::sync::OnceLock::new();

/// Record one parsed glove frame (both hands) and, at ~10 Hz, atomically write
/// `/run/ar-glove-live.json`. `raw` = wire bend, `norm` = post-calib 0..1000.
fn record_glove_live(
    hand_bit: u8,
    raw: &[u16; 5],
    norm: &[i32; 5],
    gesture: glove::Gesture,
    seq: u8,
    open: &[i32; 5],
    fist: &[i32; 5],
) {
    let cell = GLOVE_LIVE.get_or_init(|| {
        std::sync::Mutex::new(GloveLive {
            left: None,
            right: None,
            last_write: std::time::Instant::now() - Duration::from_secs(1),
        })
    });
    let mut g = cell.lock().unwrap_or_else(|e| e.into_inner());
    let snap = HandSnap {
        raw: *raw,
        norm: *norm,
        open: *open,
        fist: *fist,
        gesture,
        seq,
        at: std::time::Instant::now(),
    };
    if hand_bit == 1 {
        g.right = Some(snap);
    } else {
        g.left = Some(snap);
    }
    if g.last_write.elapsed() < Duration::from_millis(100) {
        return; // throttle: no need to hit the fs at 50 Hz × 2 hands
    }
    g.last_write = std::time::Instant::now();
    let hand_json = |h: &Option<HandSnap>| -> serde_json::Value {
        match h {
            Some(s) => serde_json::json!({
                "raw": s.raw,
                "norm": s.norm,
                "open": s.open,
                "fist": s.fist,
                "gesture": format!("{:?}", s.gesture),
                "seq": s.seq,
                "ms": s.at.elapsed().as_millis() as u64,
            }),
            None => serde_json::Value::Null,
        }
    };
    let doc = serde_json::json!({
        "ts": std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0),
        "left": hand_json(&g.left),
        "right": hand_json(&g.right),
    });
    // temp + rename so the web reader never observes a half-written file.
    let tmp = "/run/.ar-glove-live.json.tmp";
    if std::fs::write(tmp, doc.to_string()).is_ok() {
        let _ = std::fs::rename(tmp, "/run/ar-glove-live.json");
    }
}

async fn handle_event(
    calib_l: &Calib,
    calib_r: &Calib,
    kal_l: &mut BendBank,
    kal_r: &mut BendBank,
    dyn_calib: &mut DynCalib,
    index_press: &mut IndexPress,
    rolls: &mut RollSolver,
    press: &mut PressPatternSolver,
    signals: &mut SignalState,
    grip_dismiss: &mut GripDismissDetector,
    collision_alert: &l2cap::CollisionAlert,
    light: &l2cap::LightSync,
    keysink: &mut Option<KeySink>,
    arbiter: &mut ModeArbiter,
    helmet_tx: &broadcast::Sender<Vec<u8>>,
    ev: HubEvent,
) {
    match ev {
        HubEvent::Connected { kind, addr } => {
            info!(?kind, %addr, "connected");
            if kind == SourceKind::Helmet {
                arbiter.set_helmet(true);
                arbiter.tick().await; // fast-in to Bike on donning the helmet
            }
        }

        HubEvent::Disconnected { kind, addr } => {
            info!(?kind, %addr, "disconnected");
            if kind == SourceKind::Helmet {
                arbiter.set_helmet(false); // grace handled in tick()
                // Helmet gone ⇒ the collision-warn feed is dead. Clear any active
                // alarm so a STALE alert can't pin the grip×5 detector armed (it's
                // armed only while CollisionAlert is Some) nor lock LightCmd.cancel
                // at 1 on a link that no longer exists. All three are idempotent —
                // no-ops if already clear — and re-arm naturally when the helmet
                // reconnects and re-asserts warn.
                *collision_alert.lock().unwrap() = None;
                grip_dismiss.reset();
                set_light_cancel(light, false);
            }
        }

        HubEvent::Frame {
            kind: SourceKind::Glove(hand),
            data,
        } => match glove::Frame::parse(&data) {
            Some(frame) => {
                // Bend pipeline (BOTH hands). Two firmware generations:
                //  * FLAG_CALIBRATED set (legacy) — the glove judged each finger
                //    on-device and ships booleans (0/1000): take as-is.
                //  * flag clear (raw-on-wire, 2026-07-03) — the glove ships its
                //    slot-mapped RAW channels: Kalman-smooth in raw units, then
                //    normalise with THAT hand's calib (open→0, fist→1000).
                // Hand identity comes ONLY from the frame's hand_bit; the
                // l2cap/registry `Hand::Left` labels are transport cosmetics.
                // Physical flex channel → logical finger (thumb,index,middle,ring,
                // pinky). Confirmed on the LEFT glove: middle sits on ch4, pinky on
                // ch2. `bend_out[f] = norm_dyn(f, raw[FINGER_MAP[f]])`.
                const FINGER_MAP: [usize; 5] = [0, 1, 4, 3, 2];
                let bend: [i32; 5] = if frame.hand_bit == 1 {
                    // RIGHT pressure glove: untouched fixed-calib path — its press
                    // vocabulary depends on physical-order, fixed-range values.
                    if frame.calibrated() {
                        std::array::from_fn(|i| (frame.bend[i] as i32).clamp(0, 1000))
                    } else {
                        let smooth = kal_r.feed(&std::array::from_fn(|i| frame.bend[i] as i32));
                        std::array::from_fn(|i| calib_r.norm(i, smooth[i]))
                    }
                } else {
                    // LEFT flex glove: dynamic self-calibration + physical→finger
                    // remap, driven for BOTH the raw and (legacy) CALIBRATED wire
                    // states so DynCalib owns normalisation regardless of the flag
                    // — the glove still asserts CALIBRATED on some builds. Kalman
                    // first (raw units), then learn min/max and normalise inverted.
                    let smooth = kal_l.feed(&std::array::from_fn(|i| frame.bend[i] as i32));
                    std::array::from_fn(|f| {
                        if f == 0 {
                            0 // thumb retired — classify()/index-nav ignore it
                        } else {
                            dyn_calib.norm_dyn(f, smooth[FINGER_MAP[f]])
                        }
                    })
                };
                // Live snapshot (both hands) for the calibration web page — pass
                // THIS hand's open/fist calibration so the page can mark the range.
                let (co, cf) = if frame.hand_bit == 1 {
                    (&calib_r.open, &calib_r.fist)
                } else {
                    (&calib_l.open, &calib_l.fist)
                };
                record_glove_live(frame.hand_bit, &frame.bend, &bend, frame.gesture, frame.seq, co, cf);
                // Interim mask (user-approved 2026-07-16): the LEFT glove's stale calib
                // makes middle+ring stuck-active at rest. Zero the masked LEFT fingers on
                // the normalised bend so they can't drive gestures/presses. Applied AFTER
                // record_glove_live so the :8082 diag page still shows the TRUE stuck
                // values. RIGHT hand is untouched. Reversible: AR_LGLOVE_MASK=none.
                let bend: [i32; 5] = if frame.hand_bit == 0 {
                    let m = left_glove_mask();
                    std::array::from_fn(|i| if m[i] { 0 } else { bend[i] })
                } else {
                    bend
                };
                // RIGHT pressure glove: route to the press-pattern plane and
                // STOP. Fail-closed — these frames must never reach the
                // flex-pose solvers below: with pressure values, ring+pinky
                // pressed classifies as Victory (= mode toggle mid-ride) and a
                // road-shock clench as Fist (= ESC).
                if frame.hand_bit == 1 {
                    // Press-tuning trace (AR_GLOVE_TRACE=1): log normalised bends
                    // whenever any finger is down, so a live press session shows
                    // exactly which fingers register and with what timing.
                    if glove_trace() && bend.iter().any(|&v| v > 500) {
                        info!(t = bend[0], i = bend[1], m = bend[2],
                              r = bend[3], p = bend[4], "press bend (normalised)");
                    }
                    // Both gloves are always connected now — turn signals are a
                    // riding vocabulary, so outside Bike mode the right hand's
                    // squeezes must not blink the helmet strips from the couch.
                    // Clearing (not just gating) matters: a latched signal must
                    // not keep blinking in Home mode, and a frozen in-flight
                    // Hold must not fire (or invert toggle polarity) on the
                    // way back into Bike.
                    if arbiter.current() != Some(mode::Mode::Bike) {
                        press.reset_channels();
                        // Dismiss is a riding gesture too: drop any partial grip
                        // count and clear a latched cancel so nothing carries into
                        // (or out of) Home mode.
                        grip_dismiss.reset();
                        set_light_cancel(light, false);
                        for line in signals.clear_all() {
                            info!(line = %String::from_utf8_lossy(&line).trim_end(),
                                  "turn signal cleared (left Bike mode)");
                            let _ = helmet_tx.send(line);
                        }
                        sync_light(light, signals);
                        return;
                    }
                    let now = std::time::Instant::now();
                    let bend_u16: [u16; 5] = std::array::from_fn(|i| bend[i] as u16);
                    // A collision alarm active ⇒ the hand is performing the grip×5
                    // DISMISS gesture. Any finger shape during that (e.g. a slow
                    // thumb+ring+pinky clench, which the press plane would otherwise
                    // read as a RIGHT-turn long-press) must NOT also toggle a turn
                    // signal. So while the alarm is up we STILL feed the press solver
                    // — its Schmitt / brake / bump / grip guards stay current, so no
                    // stale in-flight hold matures the instant the alarm clears — but
                    // DISCARD its turn-signal events. Alarm clear ⇒ signals resume.
                    // Active for COLLISION_WINDOW from the first WARN:1. The 200U
                    // inserts WARN:1 into its telemetry rotation only during its
                    // ~30 s crash-cancel window and may stop sending WARN without
                    // an explicit WARN:0, so self-expire on staleness here as a
                    // belt-and-braces to the WARN:0 clear in update_collision_alert.
                    let alert_active = {
                        let mut a = collision_alert.lock().unwrap();
                        match *a {
                            Some(t) if t.elapsed() < COLLISION_WINDOW => true,
                            Some(_) => {
                                *a = None; // window elapsed → drop the stale alarm
                                false
                            }
                            None => false,
                        }
                    };
                    let press_events = press.feed(&bend_u16, now);
                    if !alert_active {
                        for ev in press_events {
                            info!(?ev, "press pattern fired");
                            for line in signals.apply(ev, now) {
                                info!(line = %String::from_utf8_lossy(&line).trim_end(), "turn signal → hud");
                                let _ = helmet_tx.send(line);
                            }
                            sync_light(light, signals);
                        }
                    }
                    // ── collision-alert DISMISS plane (parallel to turn signals) ──
                    // Only while the 200U reports an active collision `warn`
                    // (CollisionAlert = Some) does a whole-hand grip×5 mean
                    // "acknowledge". It runs BESIDE the turn-signal long-press above
                    // and shares none of its guards (grip/bump/brake) — a firm five
                    // clenches can't collide with a deliberate single-finger hold.
                    // On the 5th grip we FORCE-resend cancel=1 (unconditional seq
                    // bump) so a lost/rejected 0xFFE2 write can be retried by simply
                    // gripping five more times — the false→true edge won't fire twice
                    // once cancel latched, but each completed grip×5 still emits a
                    // fresh downlink. The 200U clears warn → the alert drops
                    // (Some→None) → the else-branch resets the detector and lowers
                    // cancel back to 0. Both sides are idempotent per frame.
                    if alert_active {
                        if grip_dismiss.feed(&bend_u16) {
                            info!("collision alert: 5× grip → dismiss (cancel=1, forced re-send)");
                            bump_light_cancel(light);
                        }
                    } else {
                        grip_dismiss.reset();
                        set_light_cancel(light, false);
                    }
                    return;
                }
                // LEFT flex glove from here: `bend` (normalised above) feeds the
                // pose solver + wrist roll; the glove always ships RAW IMU
                // (accel/gyro) which we fuse below.
                // Gesture-tuning trace (AR_GLOVE_TRACE=1): per-frame normalised
                // bend + raw flex, so a live pinch/victory can be inspected to see
                // exactly which finger misses the classify() window. Off by default.
                if glove_trace() {
                    info!(t = bend[0], i = bend[1], m = bend[2], r = bend[3], p = bend[4],
                          raw = ?frame.bend, "bend (normalised)");
                }
                let mut actions: Vec<Action> = Vec::new();
                // LEFT glove index-only nav (middle+ring flex dead 2026-07-08):
                // a short index curl = tap → Select (进下级); a sustained curl =
                // hold → Back (关掉). bend[1] is the normalised index (0..1000).
                match index_press.feed(bend[1], std::time::Instant::now()) {
                    Some(IndexEvent::Tap) => {
                        if glove_trace() {
                            info!("index tap → Select (进下级)");
                        }
                        actions.push(Action::Select);
                    }
                    Some(IndexEvent::Hold) => {
                        if glove_trace() {
                            info!("index hold → Back (关掉)");
                        }
                        actions.push(Action::Back);
                    }
                    Some(IndexEvent::DoubleTap) => {
                        // 敲两下 → summon the point-cloud page (KEY_V). The first
                        // tap already pushed Select on the previous frame; this
                        // second one summons instead of Select-ing again.
                        if glove_trace() {
                            info!("index double-tap → PointCloud (空间点云)");
                        }
                        actions.push(Action::PointCloud);
                    }
                    None => {}
                }
                // AR_IMU_TRACE=1:腕滚轴校准用,~5.6Hz 打原始重力向量(mg)。
                if imu_trace() {
                    use std::sync::atomic::{AtomicU32, Ordering};
                    static IMU_FRAME_N: AtomicU32 = AtomicU32::new(0);
                    if IMU_FRAME_N.fetch_add(1, Ordering::Relaxed) % 5 == 0 {
                        info!(
                            ax = frame.accel[0],
                            ay = frame.accel[1],
                            az = frame.accel[2],
                            "imu raw"
                        );
                    }
                }
                actions.extend(rolls.feed(frame.accel));
                // Bike mode: the ring UI isn't on screen and these uinput keys
                // (SPACE/ESC/ENTER/arrows) would land in ar-hud's X session —
                // drop them. The double-Victory mode toggle above stays live in
                // both modes; that's the left hand's only bike-mode verb.
                if arbiter.current() == Some(mode::Mode::Bike) {
                    actions.clear();
                }
                // Glove → discrete ring actions → uinput keys (same FocusScope
                // path the sim exercises).
                for action in actions {
                    match keysink {
                        Some(ks) => {
                            if let Err(e) = ks.send(action) {
                                warn!(?e, ?action, "keysink send failed");
                            }
                        }
                        None => info!(?action, ?hand, "glove action (no uinput sink)"),
                    }
                }
            }
            None => warn!(len = data.len(), "short glove frame dropped"),
        },

        HubEvent::Frame {
            kind: SourceKind::Helmet,
            data,
        } => {
            // Relay the raw `\n`-terminated KEY:value frame to ar-hud over the
            // unix socket (bike-hci0-unify Phase 1). Err = no client connected.
            debug!(len = data.len(), "helmet frame -> socket");
            let _ = helmet_tx.send(data);
        }

        HubEvent::Frame {
            kind: SourceKind::Radar,
            data,
        } => {
            // Radar threat lines (`RADAR:` / `RADAR_OK:`) go to the SAME socket as
            // helmet telemetry; ar-hud's ParseState frames both on `\n` and renders
            // the omni ring (ar-network-spec/23-ble-radar-protocol.md §6). Radar must
            // NOT touch the mode arbiter — no bike/home effect.
            debug!(len = data.len(), "radar frame -> socket");
            let _ = helmet_tx.send(data);
        }

        HubEvent::Scan { names } => debug!(?names, "scan pass"),
    }
}
