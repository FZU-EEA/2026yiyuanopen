//! ar-mode-switcher — A7Z BLE-driven systemd unit arbitrator.
//!
//! State machine:
//!   Scanning(window=SCAN_WINDOW_SECS)
//!     -> 200helmet seen          => choose Helmet (ar-hud.service)
//!     -> only qsm368_home seen   => choose Home   (smart-home.service)
//!     -> neither                 => sleep IDLE_BACKOFF_SECS, re-scan
//!   Monitoring(chosen)
//!     -> re-scan every MONITOR_INTERVAL_SECS
//!     -> if chosen device name absent for > LOST_TIMEOUT_SECS  => Scanning
//!   SIGTERM => stop chosen service, exit 0.
//!
//! Helmet wins ties — biking takes priority over the home UI per spec.

mod scanner;
mod switcher;

use std::time::{Duration, Instant};

use anyhow::Result;
use tokio::select;
use tokio::signal::unix::{signal, SignalKind};
use tokio::time::sleep;
use tracing::{info, warn};

use switcher::{Mode, Switcher};

// ---- tunables --------------------------------------------------------------

/// Discovery window per scan pass.
const SCAN_WINDOW_SECS: u64 = 5;
/// Backoff when neither device is seen — keeps adapter cool between cycles.
const IDLE_BACKOFF_SECS: u64 = 2;
/// Monitor cadence after a unit is started.
const MONITOR_INTERVAL_SECS: u64 = 3;
/// Grace period before we consider the chosen device gone — covers transient
/// scan misses without thrashing systemctl.
const LOST_TIMEOUT_SECS: u64 = 10;

// ---- target device / unit constants ---------------------------------------

pub const HELMET_NAME: &str = "200helmet";
pub const HOME_NAME: &str = "qsm368_home";
pub const HELMET_UNIT: &str = "ar-hud.service";
pub const HOME_UNIT: &str = "smart-home.service";

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    info!("ar-mode-switcher starting (helmet={HELMET_NAME}, home={HOME_NAME})");

    // SIGTERM from systemd `Restart=` / `systemctl stop` lands here; SIGINT
    // covers interactive Ctrl-C.
    let mut sigterm = signal(SignalKind::terminate())?;
    let mut sigint = signal(SignalKind::interrupt())?;

    let switcher = Switcher::new();

    // AR_FORCE_MODE=helmet|home short-circuits BLE discovery — useful when
    // the gateway's UART BT 4.1 LE advertisement is below A7Z's sensitivity
    // floor (Stage 4 known issue) or when validating the systemctl switching
    // pipeline without real RF in the loop. Unset/empty/unknown → normal
    // BLE-driven loop.
    let forced = std::env::var("AR_FORCE_MODE")
        .ok()
        .map(|s| s.trim().to_ascii_lowercase())
        .and_then(|s| match s.as_str() {
            "helmet" => Some(Mode::Helmet),
            "home" => Some(Mode::Home),
            "" => None,
            other => {
                warn!("AR_FORCE_MODE={other:?} not recognized (expected helmet|home); ignoring");
                None
            }
        });

    let result = if let Some(mode) = forced {
        warn!("AR_FORCE_MODE override active: pinned to {mode:?} ({}); BLE scan disabled", mode.unit());
        switcher.activate(mode).await?;
        // Park until shutdown signal — keep the chosen unit running, no
        // periodic scan, no auto-switch. Removing the override and
        // restarting the service re-engages the BLE-driven loop.
        select! {
            _ = sigterm.recv() => { info!("SIGTERM received (forced mode)"); Ok::<(), anyhow::Error>(()) }
            _ = sigint.recv()  => { info!("SIGINT received (forced mode)");  Ok(()) }
        }
    } else {
        select! {
            r = run_loop(&switcher) => r,
            _ = sigterm.recv() => { info!("SIGTERM received"); Ok::<(), anyhow::Error>(()) }
            _ = sigint.recv()  => { info!("SIGINT received");  Ok(()) }
        }
    };

    // Stop whatever we last started so the board doesn't leave a stale UI up
    // after the daemon exits.
    if let Some(mode) = switcher.current().await {
        warn!("shutdown: stopping {}", mode.unit());
        if let Err(e) = switcher.stop(mode).await {
            warn!(error = ?e, "failed to stop unit on shutdown");
        }
    }

    result
}

async fn run_loop(switcher: &Switcher) -> Result<()> {
    loop {
        // ---- Scanning phase -------------------------------------------------
        let seen = scanner::scan_once(Duration::from_secs(SCAN_WINDOW_SECS)).await?;
        let decision = decide(&seen);
        info!(?decision, names = ?seen, "scan complete");

        let Some(mode) = decision else {
            sleep(Duration::from_secs(IDLE_BACKOFF_SECS)).await;
            continue;
        };

        switcher.activate(mode).await?;

        // ---- Monitoring phase ----------------------------------------------
        // last_seen tracks the most recent successful observation of `mode`;
        // we only fall back to Scanning once it stays missing past the grace.
        let mut last_seen = Instant::now();
        loop {
            sleep(Duration::from_secs(MONITOR_INTERVAL_SECS)).await;
            let seen = scanner::scan_once(Duration::from_secs(SCAN_WINDOW_SECS)).await?;
            if seen.contains(mode.device_name()) {
                last_seen = Instant::now();
            } else if last_seen.elapsed() >= Duration::from_secs(LOST_TIMEOUT_SECS) {
                warn!(
                    "{} not seen for >{}s, dropping back to Scanning",
                    mode.device_name(),
                    LOST_TIMEOUT_SECS
                );
                break;
            }
        }
    }
}

/// Helmet wins when both are seen — biking takes priority per spec.
fn decide(seen: &std::collections::HashSet<String>) -> Option<Mode> {
    if seen.contains(HELMET_NAME) {
        Some(Mode::Helmet)
    } else if seen.contains(HOME_NAME) {
        Some(Mode::Home)
    } else {
        None
    }
}
