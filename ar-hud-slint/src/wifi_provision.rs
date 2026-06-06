//! Phase 9 — BLE provision / heartbeat side-channel (Stage 4).
//!
//! Scope:
//!   * Scan for the gateway's `qsm368_home` LE advertisement and report
//!     the result to the UI via a `BleProvState` mpsc message.
//!   * Acts purely as a *liveness indicator* in Stage 4 — actual
//!     SSID/PSK push over GATT is future work.
//!
//! Shared adapter contract with `ble.rs`:
//!   * This module runs a single one-shot scan (default 30 s) at
//!     startup and then exits its thread, releasing the adapter so
//!     `ble.rs` can connect to the XR_HUD_ESP32 GATT peripheral.
//!   * If the scan finds qsm368_home we hold `Found` state forever
//!     (no periodic re-scan) so we don't fight ble.rs's connection
//!     once the bike sensor is paired.

use std::sync::mpsc::Sender;
use std::time::Duration;

use bluer::{AdapterEvent, Session};
use futures::StreamExt;
use tokio::time::timeout;
use tracing::{debug, info, warn};

/// Gateway BLE advertised name — matches
/// /opt/smart-home-backend/tools/ar-provision-bringup.sh.
const GATEWAY_NAME: &str = "qsm368_home";

/// Time we'll keep the central in `discover_devices` before giving up.
const SCAN_WINDOW: Duration = Duration::from_secs(30);

/// What the UI panel header shows for the BLE link beside the WS link.
#[derive(Debug, Clone, Copy)]
pub enum BleProvState {
    /// Module hasn't been kicked off (no GATEWAY_URL, no BLE adapter).
    Idle,
    /// Currently in `discover_devices`.
    Scanning,
    /// Saw the ARHUD-GW advertisement at least once.
    Found,
    /// Scan window elapsed without finding the gateway.
    Timeout,
    /// BlueZ stack / adapter error — see logs for detail.
    Error,
}

impl BleProvState {
    /// Numeric code Slint can route to a colored badge without holding
    /// a Rust enum. Order: Idle=0, Scanning=1, Found=2, Timeout=3, Error=4.
    pub fn code(self) -> i32 {
        match self {
            Self::Idle => 0,
            Self::Scanning => 1,
            Self::Found => 2,
            Self::Timeout => 3,
            Self::Error => 4,
        }
    }
}

pub fn spawn(tx: Sender<BleProvState>) {
    std::thread::Builder::new()
        .name("wifi-provision".into())
        .spawn(move || {
            let rt = match tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                Ok(r) => r,
                Err(e) => {
                    warn!(error = ?e, "wifi_provision runtime build failed");
                    let _ = tx.send(BleProvState::Error);
                    return;
                }
            };
            rt.block_on(async move {
                let _ = tx.send(BleProvState::Scanning);
                match run_once().await {
                    Ok(true) => {
                        let _ = tx.send(BleProvState::Found);
                    }
                    Ok(false) => {
                        let _ = tx.send(BleProvState::Timeout);
                    }
                    Err(e) => {
                        warn!(error = ?e, "wifi_provision scan failed");
                        let _ = tx.send(BleProvState::Error);
                    }
                }
            });
        })
        .expect("spawn wifi-provision thread");
}

async fn run_once() -> bluer::Result<bool> {
    let session = Session::new().await?;
    let adapter = session.default_adapter().await?;
    if !adapter.is_powered().await.unwrap_or(false) {
        adapter.set_powered(true).await?;
    }
    info!(
        "wifi_provision: scanning {} for {} (window={}s)",
        adapter.name(),
        GATEWAY_NAME,
        SCAN_WINDOW.as_secs(),
    );
    let events = adapter.discover_devices().await?;
    let result = timeout(SCAN_WINDOW, async {
        tokio::pin!(events);
        while let Some(ev) = events.next().await {
            if let AdapterEvent::DeviceAdded(addr) = ev {
                if let Ok(dev) = adapter.device(addr) {
                    // dev.name() returns the cached GAP name; may be
                    // None until the scan response arrives, hence the
                    // optional-wrap.
                    if let Ok(Some(name)) = dev.name().await {
                        debug!(%addr, %name, "ble device seen");
                        if name == GATEWAY_NAME {
                            info!(%addr, "wifi_provision: found {GATEWAY_NAME}");
                            return true;
                        }
                    }
                }
            }
        }
        false
    })
    .await;
    Ok(matches!(result, Ok(true)))
}
