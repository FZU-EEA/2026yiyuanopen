//! Short-window BLE name scanner. Returns the set of GAP names observed
//! while the discovery stream was live, then *drops* the stream so the
//! adapter is free for whichever service we activate next (ar-hud's
//! ble.rs opens its own bluer Session).

use std::collections::HashSet;
use std::time::Duration;

use anyhow::{Context, Result};
use bluer::{AdapterEvent, Session};
use futures::StreamExt;
use tokio::time::timeout;
use tracing::{debug, info, warn};

/// Drive discovery for `window`, collecting every GAP name we resolve.
///
/// Both `DeviceAdded` (new advertiser) and `DeviceModified` (existing
/// device whose props changed — e.g. name finally appeared after the
/// scan response) populate the set. Devices without a resolved name are
/// silently skipped: peripherals like qsm368_home/200helmet always
/// advertise their LE name in the SCAN_RSP so name-less hits are noise.
pub async fn scan_once(window: Duration) -> Result<HashSet<String>> {
    let session = Session::new().await.context("bluer Session::new")?;
    let adapter = session
        .default_adapter()
        .await
        .context("bluer default_adapter")?;
    if !adapter.is_powered().await.unwrap_or(false) {
        adapter
            .set_powered(true)
            .await
            .context("adapter.set_powered(true)")?;
    }

    info!(
        adapter = adapter.name(),
        window_s = window.as_secs(),
        "scan_once: starting discovery"
    );

    let mut names = HashSet::new();
    {
        let events = adapter
            .discover_devices()
            .await
            .context("adapter.discover_devices")?;
        // `let _ = timeout(..).await` consumes the stream inside the
        // scope so it's dropped before we return — releases the adapter
        // for the next-activated service.
        let _ = timeout(window, async {
            tokio::pin!(events);
            while let Some(ev) = events.next().await {
                // Only DeviceAdded triggers a name lookup; Removed/PropertyChanged
                // can't add a name we don't already have for this pass.
                let addr = match ev {
                    AdapterEvent::DeviceAdded(a) => a,
                    AdapterEvent::DeviceRemoved(_) | AdapterEvent::PropertyChanged(_) => continue,
                };
                match adapter.device(addr) {
                    Ok(dev) => match dev.name().await {
                        Ok(Some(name)) => {
                            debug!(%addr, %name, "ble device seen");
                            names.insert(name);
                        }
                        Ok(None) => debug!(%addr, "device with no GAP name"),
                        Err(e) => debug!(%addr, error = ?e, "device.name() error"),
                    },
                    Err(e) => warn!(%addr, error = ?e, "adapter.device() failed"),
                }
            }
        })
        .await;
    } // events dropped here -> discovery session closed before we return

    Ok(names)
}
