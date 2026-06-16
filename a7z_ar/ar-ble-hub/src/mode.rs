//! UI mode arbitration with hysteresis — the leaving-home / returning-home
//! state machine (ar-network-spec/10-ble-connection-scheme.md §9).
//!
//! Signals:
//!   * helmet presence — from BLE connect/disconnect events (helmet wins).
//!   * home presence    — association to the fixed home WiFi SSID (home.rs).
//!
//! Rules:
//!   * helmet present                → Bike (fast-in; the act of donning the
//!     helmet is the "leaving" trigger, even while still on home WiFi).
//!   * helmet lost                   → keep Bike for HELMET_LOST_GRACE (covers
//!     RF flicker / briefly removing the helmet) before falling back.
//!   * home WiFi confirmed (≥ HOME_CONFIRM) and helmet gone → Home.
//!   * neither                       → hold last mode (never blank mid-ride).
//!   * glove override gesture        → sticky manual lock, cleared on any
//!     helmet edge (re-donning/removing returns to auto).
//!
//! Gloves are NOT a mode signal — they are a persistent input plane in both
//! modes (their gesture only drives the manual override here).

use std::time::{Duration, Instant};

use anyhow::{anyhow, Context, Result};
use tokio::process::Command;
use tracing::{info, warn};

const SYSTEMCTL: &str = "/bin/systemctl";
pub const BIKE_UNIT: &str = "ar-hud.service";
pub const HOME_UNIT: &str = "smart-home.service";

/// Keep Bike this long after the helmet drops, to absorb RF flicker and brief
/// helmet removal without thrashing systemctl.
const HELMET_LOST_GRACE: Duration = Duration::from_secs(15);
/// Require the home SSID to be associated this long before claiming Home —
/// avoids a drive-by association flipping the UI.
const HOME_CONFIRM: Duration = Duration::from_secs(10);
/// Debounce the manual-override gesture so a 50 Hz stream can't toggle-storm.
const MANUAL_COOLDOWN: Duration = Duration::from_secs(2);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Bike,
    Home,
}

impl Mode {
    pub fn unit(self) -> &'static str {
        match self {
            Mode::Bike => BIKE_UNIT,
            Mode::Home => HOME_UNIT,
        }
    }
    fn other(self) -> Mode {
        match self {
            Mode::Bike => Mode::Home,
            Mode::Home => Mode::Bike,
        }
    }
}

pub struct ModeArbiter {
    current: Option<Mode>,
    helmet_present: bool,
    helmet_lost_at: Option<Instant>,
    home_since: Option<Instant>,
    manual: Option<Mode>,
    last_manual: Option<Instant>,
}

impl ModeArbiter {
    pub fn new() -> Self {
        Self {
            current: None,
            helmet_present: false,
            helmet_lost_at: None,
            home_since: None,
            manual: None,
            last_manual: None,
        }
    }

    /// Helmet connected/disconnected (from the BLE engine). A helmet edge clears
    /// any manual override — physically (un)wearing the helmet returns to auto.
    pub fn set_helmet(&mut self, present: bool) {
        if present == self.helmet_present {
            return;
        }
        self.helmet_present = present;
        self.helmet_lost_at = if present { None } else { Some(Instant::now()) };
        if self.manual.is_some() {
            info!("arbiter: helmet edge — clearing manual override");
            self.manual = None;
        }
        info!(present, "arbiter: helmet presence changed");
    }

    /// Glove override gesture → toggle a sticky manual lock (rate-limited).
    pub fn request_manual_toggle(&mut self) {
        if let Some(t) = self.last_manual {
            if t.elapsed() < MANUAL_COOLDOWN {
                return;
            }
        }
        self.last_manual = Some(Instant::now());
        self.manual = match self.manual {
            None => Some(match self.current {
                Some(Mode::Bike) => Mode::Home,
                _ => Mode::Bike,
            }),
            Some(_) => None, // second gesture clears the lock → back to auto
        };
        info!(manual = ?self.manual, "arbiter: manual override toggled");
    }

    /// Periodic tick: refresh home presence, apply hysteresis, switch if needed.
    pub async fn tick(&mut self) {
        let home = crate::home::on_home_wifi().await;
        match (home, self.home_since) {
            (true, None) => self.home_since = Some(Instant::now()),
            (false, _) => self.home_since = None,
            _ => {}
        }
        let home_confirmed = self
            .home_since
            .map_or(false, |t| t.elapsed() >= HOME_CONFIRM);

        let helmet_eff = self.helmet_present
            || self
                .helmet_lost_at
                .map_or(false, |t| t.elapsed() < HELMET_LOST_GRACE);

        let want = if let Some(m) = self.manual {
            m
        } else if helmet_eff {
            Mode::Bike
        } else if home_confirmed {
            Mode::Home
        } else {
            return; // hold last — never blank when neither signal is present
        };

        if let Err(e) = self.activate(want).await {
            warn!(?want, "arbiter: activate failed: {e}");
        }
    }

    async fn activate(&mut self, mode: Mode) -> Result<()> {
        if self.current == Some(mode) && is_active(mode.unit()).await.unwrap_or(false) {
            return Ok(());
        }
        let other = mode.other();
        if is_active(other.unit()).await.unwrap_or(false) {
            info!("mode: stopping {}", other.unit());
            if let Err(e) = stop(other.unit()).await {
                warn!("stop {} failed (continuing): {e}", other.unit());
            }
        }
        info!("mode → {mode:?} (starting {})", mode.unit());
        start(mode.unit())
            .await
            .with_context(|| format!("start {}", mode.unit()))?;
        self.current = Some(mode);
        Ok(())
    }

    /// Stop both UI units (idempotent). No longer called on shutdown (D2 fix —
    /// it black-screened bike mode); kept for a future real-poweroff hook.
    #[allow(dead_code)]
    pub async fn stop_all() {
        let _ = stop(BIKE_UNIT).await;
        let _ = stop(HOME_UNIT).await;
    }
}

async fn start(unit: &str) -> Result<()> {
    run_systemctl(&["start", unit]).await
}

async fn stop(unit: &str) -> Result<()> {
    run_systemctl(&["stop", unit]).await
}

async fn is_active(unit: &str) -> Result<bool> {
    let out = Command::new(SYSTEMCTL)
        .arg("is-active")
        .arg(unit)
        .output()
        .await
        .with_context(|| format!("spawn {SYSTEMCTL} is-active {unit}"))?;
    Ok(out.status.success())
}

async fn run_systemctl(args: &[&str]) -> Result<()> {
    let out = Command::new(SYSTEMCTL)
        .args(args)
        .output()
        .await
        .with_context(|| format!("spawn {SYSTEMCTL} {args:?}"))?;
    if !out.status.success() {
        return Err(anyhow!(
            "{SYSTEMCTL} {:?} failed: rc={:?} stderr={}",
            args,
            out.status.code(),
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }
    Ok(())
}
