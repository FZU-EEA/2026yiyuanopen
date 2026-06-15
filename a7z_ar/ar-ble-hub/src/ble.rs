//! The hub's BLE engine — sole owner of hci0.
//!
//! Lifecycle (ar-network-spec/10-ble-connection-scheme.md §4):
//!   scan-once  → emit Scan{names} (for mode arbitration)
//!              → connect every SOURCE in range, subscribe Notify
//!   hold       → forward each Notify as Frame{kind,data}; per-device bounded
//!                reconnect on drop
//!   re-scan    → when held devices exhaust retries (or none were found),
//!                loop back to scan-once
//!
//! Skeleton simplification: mode is re-evaluated each scan pass; while all
//! sources stay connected the engine does not actively re-scan (v2 rule), so
//! presence changes are observed on disconnect. A production build would add
//! a low-duty presence scan windowed to the gateway address only.
//!
//! NOTE: the live glove transport is now `l2cap.rs` (raw L2CAP ATT, bluetoothd
//! stopped). This bluer-based engine is retained for the `HubEvent` type and as
//! a reference/fallback for a future helmet path; it is not started by `main`.
#![allow(dead_code)]

use std::time::Duration;

use bluer::{gatt::remote::Characteristic, Adapter, AdapterEvent, Address, Device, Session};
use futures::{pin_mut, StreamExt};
use tokio::sync::mpsc::UnboundedSender;
use tokio::time::{sleep, timeout};
use tracing::{debug, info, warn};

use crate::registry::{discovery_uuids, SourceKind, SourceSpec, SOURCES};

const SCAN_WINDOW: Duration = Duration::from_secs(8);
const RECONNECT_BACKOFF: Duration = Duration::from_secs(2);
const IDLE_BACKOFF: Duration = Duration::from_secs(4);
const MAX_FAILS: u32 = 5;

/// Everything the engine surfaces to the main dispatch loop.
#[derive(Debug)]
pub enum HubEvent {
    /// All GAP names seen in one discovery pass — drives mode arbitration.
    Scan { names: Vec<String> },
    Connected { kind: SourceKind, addr: Address },
    Disconnected { kind: SourceKind, addr: Address },
    /// One Notify payload from a connected source.
    Frame { kind: SourceKind, data: Vec<u8> },
}

/// Forever: discover, hold sources, re-scan. Never returns.
pub async fn run_engine(tx: UnboundedSender<HubEvent>) {
    loop {
        if let Err(e) = cycle(&tx).await {
            warn!("engine cycle error: {e}");
        }
        sleep(IDLE_BACKOFF).await;
    }
}

async fn cycle(tx: &UnboundedSender<HubEvent>) -> bluer::Result<()> {
    let session = Session::new().await?;
    let adapter = session.default_adapter().await?;
    if !adapter.is_powered().await.unwrap_or(false) {
        adapter.set_powered(true).await?;
    }
    info!(adapter = adapter.name(), "engine: scan-once");

    let (names, found) = discover(&adapter).await?;
    let _ = tx.send(HubEvent::Scan { names });

    if found.is_empty() {
        info!("engine: no connectable sources this pass");
        return Ok(());
    }
    for (spec, addr) in &found {
        info!(source = spec.label, %addr, "engine: will connect");
    }

    // connect-N + subscribe-N concurrently on the single runtime; each device
    // self-reconnects up to MAX_FAILS, then drops so we re-scan.
    let loops = found.into_iter().map(|(spec, addr)| {
        let adapter = adapter.clone();
        let tx = tx.clone();
        async move { device_loop(adapter, spec, addr, tx).await }
    });
    futures::future::join_all(loops).await;
    Ok(())
}

/// Constrain BlueZ discovery to devices advertising one of our service UUIDs,
/// so a crowded RF environment is rejected at the controller. Best-effort:
/// on older BlueZ (or AR_BLE_NOFILTER=1) we fall back to scanning everything.
async fn apply_discovery_filter(adapter: &Adapter) {
    if std::env::var("AR_BLE_NOFILTER").ok().as_deref() == Some("1") {
        info!("discovery filter disabled (AR_BLE_NOFILTER=1) — scanning all LE");
        return;
    }
    let uuids = discovery_uuids().into_iter().collect();
    let filter = bluer::DiscoveryFilter {
        uuids,
        transport: bluer::DiscoveryTransport::Le,
        ..Default::default()
    };
    if let Err(e) = adapter.set_discovery_filter(filter).await {
        warn!("set_discovery_filter failed ({e}); scanning unfiltered");
    }
}

/// One discovery pass: returns (all names seen, connectable sources deduped).
async fn discover(adapter: &Adapter) -> bluer::Result<(Vec<String>, Vec<(SourceSpec, Address)>)> {
    apply_discovery_filter(adapter).await;
    let events = adapter.discover_devices().await?;
    let mut names: Vec<String> = Vec::new();
    let mut found: Vec<(SourceSpec, Address)> = Vec::new();
    let _ = timeout(SCAN_WINDOW, async {
        tokio::pin!(events);
        while let Some(ev) = events.next().await {
            if let AdapterEvent::DeviceAdded(addr) = ev {
                if let Ok(dev) = adapter.device(addr) {
                    if let Ok(Some(name)) = dev.name().await {
                        if !names.contains(&name) {
                            names.push(name.clone());
                        }
                        if let Some(spec) = SOURCES.iter().find(|s| s.names.contains(&name.as_str()))
                        {
                            if !found.iter().any(|(_, a)| *a == addr) {
                                debug!(%addr, %name, "engine: matched source");
                                found.push((*spec, addr));
                            }
                        }
                    }
                }
            }
        }
    })
    .await; // `events` dropped here → scan stops before we hold connections
    Ok((names, found))
}

async fn device_loop(
    adapter: Adapter,
    spec: SourceSpec,
    addr: Address,
    tx: UnboundedSender<HubEvent>,
) {
    let mut fails = 0u32;
    loop {
        match connect_and_pump(&adapter, &spec, addr, &tx).await {
            Ok(()) => {
                fails = 0;
                info!(source = spec.label, %addr, "engine: link ended, reconnecting");
            }
            Err(e) => {
                fails += 1;
                warn!(source = spec.label, %addr, "engine: error: {e} ({fails}/{MAX_FAILS})");
            }
        }
        let _ = tx.send(HubEvent::Disconnected {
            kind: spec.kind,
            addr,
        });
        if fails >= MAX_FAILS {
            warn!(source = spec.label, "engine: retry budget spent; will re-scan");
            return;
        }
        sleep(RECONNECT_BACKOFF).await;
    }
}

async fn connect_and_pump(
    adapter: &Adapter,
    spec: &SourceSpec,
    addr: Address,
    tx: &UnboundedSender<HubEvent>,
) -> bluer::Result<()> {
    let device = adapter.device(addr)?;

    let mut connected = false;
    for attempt in 1..=3u32 {
        match device.connect().await {
            Ok(()) => {
                connected = true;
                break;
            }
            Err(e) => {
                warn!(source = spec.label, "engine: connect {attempt}/3: {e}");
                sleep(Duration::from_millis(700)).await;
            }
        }
    }
    if !connected {
        device.connect().await?;
    }
    let _ = tx.send(HubEvent::Connected {
        kind: spec.kind,
        addr,
    });

    for _ in 0..10u32 {
        if device.is_services_resolved().await? {
            break;
        }
        sleep(Duration::from_millis(400)).await;
    }

    let ch = find_char(&device, spec).await?.ok_or(bluer::Error {
        kind: bluer::ErrorKind::ServicesUnresolved,
        message: format!("{} characteristic {} not found", spec.label, spec.characteristic),
    })?;

    let notif = ch.notify().await?;
    pin_mut!(notif);
    loop {
        tokio::select! {
            evt = notif.next() => match evt {
                Some(bytes) => {
                    if tx.send(HubEvent::Frame { kind: spec.kind, data: bytes }).is_err() {
                        return Ok(()); // dispatch loop gone
                    }
                }
                None => return Ok(()), // notify stream ended (disconnect)
            },
            _ = sleep(Duration::from_secs(2)) => {
                if !device.is_connected().await? {
                    return Ok(());
                }
            }
        }
    }
}

async fn find_char(device: &Device, spec: &SourceSpec) -> bluer::Result<Option<Characteristic>> {
    for service in device.services().await? {
        if service.uuid().await? == spec.service {
            for ch in service.characteristics().await? {
                if ch.uuid().await? == spec.characteristic {
                    return Ok(Some(ch));
                }
            }
        }
    }
    Ok(None)
}
