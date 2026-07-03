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
mod keymap;
mod keysink;
mod l2cap;
mod mode;
mod press;
mod registry;
mod roll;
mod sim;

use std::time::Duration;

use anyhow::Result;
use tokio::select;
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::broadcast;
use tokio::sync::mpsc::unbounded_channel;
use tracing::{debug, error, info, warn};

use ble::HubEvent;
use calib::Calib;
use gesture::GestureSolver;
use keymap::{Action, KeyMap};
use keysink::KeySink;
use mode::ModeArbiter;
use press::{PressPatternSolver, SignalState};
use registry::SourceKind;
use roll::RollSolver;

/// Glove gesture that toggles the manual mode override (deliberate, unlikely
/// during normal pointing). See ar-network-spec/21-ble-glove-protocol.md §3.1.
const OVERRIDE_GESTURE: glove::Gesture = glove::Gesture::Victory;

/// How often the arbiter re-checks home WiFi and applies hysteresis.
const TICK: Duration = Duration::from_secs(2);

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
    let helmet_slot: l2cap::HelmetSlot = std::sync::Arc::new(std::sync::Mutex::new(None));
    // Radar slot — same shape/role as helmet_slot. Filled by the glove reader's
    // single name-scan (which now serves helmet + radar) only when AR_RADAR=1, and
    // read by the radar reader. When AR_RADAR is unset the radar reader returns
    // immediately and never touches this — no extra scan, no 3rd link.
    let radar_slot: l2cap::RadarSlot = std::sync::Arc::new(std::sync::Mutex::new(None));
    // Self-healing rescan: the helmet (and radar) re-randomise their BLE address on
    // every BLE (re)start, so a cached address goes stale whenever they reboot. The
    // single LE-initiator slot means we can only scan while the glove link is
    // briefly dropped — so a reader raises this flag and the glove reader yields the
    // radio, rescans by name, and refills the slot(s). Shared flag; one scan refills
    // both helmet and radar. See l2cap.rs.
    let rescan_req: l2cap::RescanReq = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let tx_glove = tx.clone();
    let slot_glove = helmet_slot.clone();
    let radar_glove = radar_slot.clone();
    let rescan_glove = rescan_req.clone();
    std::thread::spawn(move || l2cap::run_glove_reader(tx_glove, slot_glove, radar_glove, rescan_glove));
    // Helmet telemetry: hold the helmet via a 2nd raw L2CAP central and relay its
    // frames to ar-hud over the unix socket. Gated by AR_HELMET=1 / AR_HELMET_ADDR.
    // `light_sync` carries the latched turn-signal state to the helmet pump,
    // which mirrors it onto the 200helmet's 0xFFE2 light char (WS2812 strips).
    let light_sync: l2cap::LightSync = Default::default();
    let tx_helmet = tx.clone();
    let rescan_helmet = rescan_req.clone();
    let light_helmet = light_sync.clone();
    std::thread::spawn(move || l2cap::run_helmet_reader(tx_helmet, helmet_slot, rescan_helmet, light_helmet));
    // Radar threat ring: hold ar_radar via a 3rd raw L2CAP central and relay its
    // RADAR:/RADAR_OK: lines to the SAME socket as the helmet. Gated by AR_RADAR=1 /
    // AR_RADAR_ADDR; additive (no-op when unset). Does NOT affect mode arbitration.
    let tx_radar = tx.clone();
    std::thread::spawn(move || l2cap::run_radar_reader(tx_radar, radar_slot, rescan_req));
    drop(tx); // readers hold the senders; rx closes only if they all exit

    let consume = async {
        // Glove 解算 state: the A7Z normalises flex (calib) and derives gestures
        // + wrist roll itself (the glove ships raw). Calibration hot-reloads when
        // the standalone glove_calib app rewrites the file.
        let calib_path = calib::DEFAULT_PATH;
        let mut calib = Calib::load(calib_path);
        let mut calib_mtime = file_mtime(calib_path);
        let mut gestures = GestureSolver::new();
        let mut rolls = RollSolver::new();
        // Right pressure glove (hand_bit==1) plane: press-pattern vocabulary +
        // turn-signal latch. Entirely separate state from the flex-pose solvers.
        let mut press = PressPatternSolver::new();
        let mut signals = SignalState::new();
        info!(?calib, "loaded glove calibration");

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
        let mut tick = tokio::time::interval(TICK);
        loop {
            select! {
                ev = rx.recv() => match ev {
                    Some(ev) => handle_event(
                        &calib, &mut gestures, &mut rolls, &mut press, &mut signals,
                        &light_sync, &mut keysink, &mut arbiter, &helmet_tx, ev,
                    ).await,
                    None => break, // engine dropped the sender
                },
                _ = tick.tick() => {
                    arbiter.tick().await;
                    // Auto-expire a forgotten turn signal (90 s) — a stale
                    // blinker misleads traffic behind, worse than none.
                    for line in signals.tick(std::time::Instant::now()) {
                        info!(line = %String::from_utf8_lossy(&line).trim_end(), "turn signal expired");
                        let _ = helmet_tx.send(line);
                    }
                    sync_light(&light_sync, &signals);
                    let m = file_mtime(calib_path);
                    if m != calib_mtime {
                        calib_mtime = m;
                        calib = Calib::load(calib_path);
                        info!(?calib, "glove calibration reloaded");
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

/// Map a debounced gesture to its ring key. Victory is handled separately as the
/// mode-override toggle, so it maps to nothing here.
fn action_for_gesture(g: glove::Gesture) -> Option<Action> {
    use glove::Gesture;
    match g {
        Gesture::Open => Some(Action::Summon),
        Gesture::Fist => Some(Action::Back),
        Gesture::Pinch | Gesture::Tap => Some(Action::Select),
        _ => None,
    }
}

/// File modification time, or `None` if absent — used to detect calib rewrites.
fn file_mtime(p: &str) -> Option<std::time::SystemTime> {
    std::fs::metadata(p).and_then(|m| m.modified()).ok()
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

/// `AR_GLOVE_TRACE=1` → log normalised bend + raw flex every frame (gesture
/// tuning / pinch diagnosis). Off by default to keep the steady-state log quiet.
fn glove_trace() -> bool {
    std::env::var("AR_GLOVE_TRACE").as_deref() == Ok("1")
}

/// `AR_IMU_TRACE=1` → log the raw gravity vector at ~5.6Hz (wrist-roll axis
/// calibration). Off by default.
fn imu_trace() -> bool {
    std::env::var("AR_IMU_TRACE").as_deref() == Ok("1")
}

/// Route one engine event to its plane.
async fn handle_event(
    calib: &Calib,
    gestures: &mut GestureSolver,
    rolls: &mut RollSolver,
    press: &mut PressPatternSolver,
    signals: &mut SignalState,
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
            }
        }

        HubEvent::Frame {
            kind: SourceKind::Glove(hand),
            data,
        } => match glove::Frame::parse(&data) {
            Some(frame) => {
                // RIGHT pressure glove (frame hand_bit==1, riding mode): route to
                // the press-pattern plane and STOP. Fail-closed — these frames
                // must never reach the flex-pose solvers below: with pressure
                // booleans, ring+pinky pressed classifies as Victory (= mode
                // toggle mid-ride) and a road-shock clench as Fist (= ESC).
                // Hand identity comes ONLY from the frame's hand_bit; the
                // l2cap/registry `Hand::Left` labels are transport cosmetics.
                if frame.hand_bit == 1 {
                    // Press-tuning trace (AR_GLOVE_TRACE=1): log judged bends
                    // whenever any finger is down, so a live press session shows
                    // exactly which fingers register and with what timing.
                    if glove_trace() && frame.bend.iter().any(|&v| v > 500) {
                        info!(t = frame.bend[0], i = frame.bend[1], m = frame.bend[2],
                              r = frame.bend[3], p = frame.bend[4], "press bend (judged)");
                    }
                    let now = std::time::Instant::now();
                    for ev in press.feed(&frame.bend, now) {
                        info!(?ev, "press pattern fired");
                        for line in signals.apply(ev, now) {
                            info!(line = %String::from_utf8_lossy(&line).trim_end(), "turn signal → hud");
                            let _ = helmet_tx.send(line);
                        }
                        sync_light(light, signals);
                    }
                    return;
                }
                // 解算 on the A7Z. Two glove generations feed this path:
                //
                //  * FLAG_CALIBRATED set — the FCM360 glove already judged each
                //    finger on-device (calibration + hysteresis) and ships the
                //    decision as bend[i] = 0 (open / not pressed) or 1000 (bent /
                //    pressed). We take it as-is (just clamp); no A7Z re-normalise.
                //  * flag clear — legacy glove ships RAW flex; we normalise here
                //    with /etc/ar-glove/calib.json as before.
                //
                // Either way the glove leaves gesture composition + wrist roll to
                // us, and always ships RAW IMU (accel/gyro) which we fuse below.
                let bend = if frame.calibrated() {
                    [
                        (frame.bend[0] as i32).clamp(0, 1000),
                        (frame.bend[1] as i32).clamp(0, 1000),
                        (frame.bend[2] as i32).clamp(0, 1000),
                        (frame.bend[3] as i32).clamp(0, 1000),
                        (frame.bend[4] as i32).clamp(0, 1000),
                    ]
                } else {
                    [
                        calib.norm(0, frame.bend[0] as i32),
                        calib.norm(1, frame.bend[1] as i32),
                        calib.norm(2, frame.bend[2] as i32),
                        calib.norm(3, frame.bend[3] as i32),
                        calib.norm(4, frame.bend[4] as i32),
                    ]
                };
                // Gesture-tuning trace (AR_GLOVE_TRACE=1): per-frame normalised
                // bend + raw flex, so a live pinch/victory can be inspected to see
                // exactly which finger misses the classify() window. Off by default.
                if glove_trace() {
                    info!(t = bend[0], i = bend[1], m = bend[2], r = bend[3], p = bend[4],
                          raw = ?frame.bend, "bend (normalised)");
                }
                let mut actions: Vec<Action> = Vec::new();
                if let Some(g) = gestures.feed(&bend) {
                    if glove_trace() {
                        info!(?g, ?bend, "gesture fired");
                    }
                    if g == OVERRIDE_GESTURE {
                        arbiter.request_manual_toggle();
                        arbiter.tick().await;
                    } else if let Some(a) = action_for_gesture(g) {
                        actions.push(a);
                    }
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
