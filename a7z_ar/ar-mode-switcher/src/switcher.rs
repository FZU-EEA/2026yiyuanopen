//! systemctl wrapper + current-mode bookkeeping.
//!
//! We shell out to `/bin/systemctl` rather than talk D-Bus directly:
//! the daemon already needs root for unit management, and `systemctl
//! start/stop` already handles the `Conflicts=` declarations on the
//! target units, so wiring a second BlueZ-style D-Bus client would be
//! pure overhead.

use anyhow::{anyhow, Context, Result};
use tokio::process::Command;
use tokio::sync::Mutex;
use tracing::{info, warn};

use crate::{HELMET_NAME, HELMET_UNIT, HOME_NAME, HOME_UNIT};

const SYSTEMCTL: &str = "/bin/systemctl";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    /// Riding mode — ar-hud.service driven by the helmet ESP32 sensor.
    Helmet,
    /// Smart-home mode — smart-home.service talking to the gateway.
    Home,
}

impl Mode {
    pub fn unit(self) -> &'static str {
        match self {
            Mode::Helmet => HELMET_UNIT,
            Mode::Home => HOME_UNIT,
        }
    }

    pub fn device_name(self) -> &'static str {
        match self {
            Mode::Helmet => HELMET_NAME,
            Mode::Home => HOME_NAME,
        }
    }

    /// The mode we want stopped when this one is chosen.
    pub fn other(self) -> Mode {
        match self {
            Mode::Helmet => Mode::Home,
            Mode::Home => Mode::Helmet,
        }
    }
}

pub struct Switcher {
    // Mutex so concurrent SIGTERM + main loop can't race the stop call.
    current: Mutex<Option<Mode>>,
}

impl Switcher {
    pub fn new() -> Self {
        Self {
            current: Mutex::new(None),
        }
    }

    pub async fn current(&self) -> Option<Mode> {
        *self.current.lock().await
    }

    /// Stop the competing unit, then start `mode`. Skips work if already on
    /// `mode` and the unit is reported active — avoids needless systemctl churn.
    pub async fn activate(&self, mode: Mode) -> Result<()> {
        let mut guard = self.current.lock().await;
        if *guard == Some(mode) && is_active(mode.unit()).await.unwrap_or(false) {
            return Ok(());
        }

        // Always stop the other unit first; even if `Conflicts=` would do it
        // implicitly, doing it explicitly makes the log trail unambiguous.
        let other = mode.other();
        if is_active(other.unit()).await.unwrap_or(false) {
            info!("activate({mode:?}): stopping {}", other.unit());
            if let Err(e) = stop_unit(other.unit()).await {
                warn!(error = ?e, unit = other.unit(), "stop failed (continuing)");
            }
        }

        info!("activate({mode:?}): starting {}", mode.unit());
        start_unit(mode.unit())
            .await
            .with_context(|| format!("start {}", mode.unit()))?;
        *guard = Some(mode);
        Ok(())
    }

    /// Stop the given mode's unit and clear current bookkeeping if it matches.
    pub async fn stop(&self, mode: Mode) -> Result<()> {
        let mut guard = self.current.lock().await;
        stop_unit(mode.unit()).await?;
        if *guard == Some(mode) {
            *guard = None;
        }
        Ok(())
    }
}

async fn start_unit(unit: &str) -> Result<()> {
    run_systemctl(&["start", unit]).await
}

async fn stop_unit(unit: &str) -> Result<()> {
    run_systemctl(&["stop", unit]).await
}

async fn is_active(unit: &str) -> Result<bool> {
    // `is-active` exits 0 when active, 3 when inactive — we treat any
    // non-zero as "not active" rather than propagating the error.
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
