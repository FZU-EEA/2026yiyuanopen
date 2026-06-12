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
mod mode;
mod registry;

use std::time::Duration;

use anyhow::Result;
use tokio::select;
use tokio::signal::unix::{signal, SignalKind};
use tokio::sync::mpsc::unbounded_channel;
use tracing::{debug, info, warn};

use ble::HubEvent;
use input::{InputSink, LogSink};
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

    let (tx, mut rx) = unbounded_channel::<HubEvent>();

    let engine = ble::run_engine(tx);
    let consume = async {
        let mut sink = LogSink;
        let mut arbiter = ModeArbiter::new();
        let mut tick = tokio::time::interval(TICK);
        loop {
            select! {
                ev = rx.recv() => match ev {
                    Some(ev) => handle_event(&mut sink, &mut arbiter, ev).await,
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

/// Route one engine event to its plane.
async fn handle_event(sink: &mut dyn InputSink, arbiter: &mut ModeArbiter, ev: HubEvent) {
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
                for iev in frame.to_input(hand) {
                    sink.emit(iev);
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
