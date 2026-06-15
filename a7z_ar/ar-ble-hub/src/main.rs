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
mod glove;
mod home;
mod input;
mod keymap;
mod keysink;
mod mode;
mod registry;
mod sim;

use std::time::Duration;

use anyhow::Result;
use tokio::select;
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::mpsc::unbounded_channel;
use tracing::{debug, error, info, warn};

use ble::HubEvent;
use keymap::KeyMap;
use keysink::KeySink;
use mode::ModeArbiter;
use registry::SourceKind;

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

    let engine = ble::run_engine(tx);
    let consume = async {
        let mut keymap = KeyMap::new();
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
        let mut tick = tokio::time::interval(TICK);
        loop {
            select! {
                ev = rx.recv() => match ev {
                    Some(ev) => handle_event(&mut keymap, &mut keysink, &mut arbiter, ev).await,
                    None => break, // engine dropped the sender
                },
                _ = tick.tick() => arbiter.tick().await,
            }
        }
    };

    select! {
        _ = engine => warn!("BLE engine exited unexpectedly"),
        _ = consume => warn!("event consumer exited (channel closed)"),
        _ = sigterm.recv() => info!("SIGTERM received"),
        _ = sigint.recv()  => info!("SIGINT received"),
    }

    info!("shutdown: stopping UI units");
    ModeArbiter::stop_all().await;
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

/// Route one engine event to its plane.
async fn handle_event(
    keymap: &mut KeyMap,
    keysink: &mut Option<KeySink>,
    arbiter: &mut ModeArbiter,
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
                if frame.gesture == OVERRIDE_GESTURE {
                    arbiter.request_manual_toggle();
                    arbiter.tick().await;
                }
                // Glove → discrete ring actions → uinput keys (so a real glove
                // drives the same FocusScope path the sim exercises).
                for action in keymap.feed(&frame) {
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
            // TODO: forward to ar-hud over a unix socket (replaces ar-hud's own
            // ble.rs once the hub owns the radio).
            debug!(len = data.len(), "helmet telemetry frame (forward-to-ar-hud TODO)");
        }

        HubEvent::Scan { names } => debug!(?names, "scan pass"),
    }
}
