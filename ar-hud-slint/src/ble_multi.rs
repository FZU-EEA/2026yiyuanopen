//! Multi-source BLE subscribe **prototype** (Item 1 of the v2 connection scheme).
//!
//! Demonstrates the pattern the production hub will use — `scan-once →
//! connect-N → subscribe-N → merge` — on real A7Z hardware, *without*
//! disturbing the single-source production path in `ble.rs`.
//!
//! Enable at runtime with `AR_BLE_MULTI=1`. The prototype opens one BlueZ
//! session, does a single discovery pass, connects every known source it
//! sees (helmet + both gloves), subscribes Notify on each, and merges all
//! notifications into one `mpsc` which it logs. It does **not** yet parse
//! frames into `HudData`; `main.rs` keeps the UI alive with the demo source
//! while this runs. See `ar-network-spec/10-ble-connection-scheme.md`.
//!
//! Concurrency: a single current-thread Tokio runtime drives every device
//! loop via `join_all` (no `tokio::spawn`, so no `Send` requirement on the
//! bluer notify streams). Loss is handled per-device by a bounded reconnect
//! loop; once a device exhausts its retries the engine re-scans (so a source
//! that appears later is still picked up).

use std::time::Duration;

use bluer::{gatt::remote::Characteristic, Adapter, AdapterEvent, Address, Device, Session, Uuid};
use futures::{pin_mut, StreamExt};
use tokio::time::{sleep, timeout};
use tracing::{debug, info, warn};

/// One subscribable BLE source: acceptable GAP names + the GATT
/// service/characteristic to subscribe Notify on.
#[derive(Clone, Copy)]
pub struct SourceSpec {
    pub label: &'static str,
    pub names: &'static [&'static str],
    pub service: Uuid,
    pub characteristic: Uuid,
}

/// The set the prototype tries to hold simultaneously. Helmet UUIDs match
/// `ar-network-spec/20-ble-helmet-protocol.md`; glove UUIDs match
/// `ar-network-spec/21-ble-glove-protocol.md`.
pub const SOURCES: &[SourceSpec] = &[
    SourceSpec {
        label: "helmet",
        names: &["200helmet", "XR_HUD_ESP32"],
        service: Uuid::from_u128(0x4fafc201_1fb5_459e_8fcc_c5c9c331914b),
        characteristic: Uuid::from_u128(0xbeb5483e_36e1_4688_b7f5_ea07361b26a8),
    },
    SourceSpec {
        label: "glove_L",
        names: &["glove_L"],
        service: Uuid::from_u128(0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0001),
        characteristic: Uuid::from_u128(0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0002),
    },
    SourceSpec {
        label: "glove_R",
        names: &["glove_R"],
        service: Uuid::from_u128(0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0001),
        characteristic: Uuid::from_u128(0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0002),
    },
];

/// Network-membership service UUID every device in this AR network advertises
/// (matches ar-ble-hub registry + ar-network-spec/10-ble-connection-scheme.md). Used to
/// filter discovery at the controller so a crowded RF room is rejected early.
const AR_NET_SVC: u128 = 0x5c8e7a00_9b21_4c3e_9a10_9d6f5b3a0000;

const SCAN_WINDOW: Duration = Duration::from_secs(8);
const RECONNECT_BACKOFF: Duration = Duration::from_secs(2);
const RESCAN_BACKOFF: Duration = Duration::from_secs(5);
/// Per-device consecutive-failure budget before we drop it and let the
/// engine re-scan (so newly-appeared sources get a chance to connect).
const MAX_FAILS: u32 = 5;

/// One merged event from any subscribed source.
#[derive(Debug, Clone)]
pub enum MultiEvent {
    Connected { source: &'static str, addr: Address },
    Notify { source: &'static str, addr: Address, data: Vec<u8> },
    Disconnected { source: &'static str, addr: Address },
}

/// Fire-and-forget: spawn the prototype on its own thread with a private
/// current-thread runtime (mirrors `ble::run`). Logs every merged event.
pub fn run_demo() {
    std::thread::Builder::new()
        .name("ble-multi".into())
        .spawn(|| {
            let rt = match tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                Ok(rt) => rt,
                Err(e) => {
                    warn!("ble-multi: cannot start runtime: {e}");
                    return;
                }
            };
            rt.block_on(async {
                let (tx, rx) = std::sync::mpsc::channel::<MultiEvent>();
                // Logging consumer on a plain thread so the runtime thread
                // stays free to drive the device loops.
                std::thread::Builder::new()
                    .name("ble-multi-log".into())
                    .spawn(move || {
                        while let Ok(ev) = rx.recv() {
                            match ev {
                                MultiEvent::Connected { source, addr } => {
                                    info!(%addr, source, "ble-multi: CONNECTED");
                                }
                                MultiEvent::Disconnected { source, addr } => {
                                    warn!(%addr, source, "ble-multi: DISCONNECTED");
                                }
                                MultiEvent::Notify { source, addr, data } => {
                                    let head = &data[..data.len().min(16)];
                                    debug!(%addr, source, len = data.len(), "ble-multi: notify {head:02x?}");
                                }
                            }
                        }
                    })
                    .ok();
                run_multi(tx).await;
            });
        })
        .expect("spawn ble-multi thread");
}

/// Forever loop: discover, hold all sources until they drop, then re-scan.
pub async fn run_multi(tx: std::sync::mpsc::Sender<MultiEvent>) {
    loop {
        match cycle(&tx).await {
            Ok(()) => info!("ble-multi: all sources released, re-scanning"),
            Err(e) => warn!("ble-multi: cycle error: {e}"),
        }
        sleep(RESCAN_BACKOFF).await;
    }
}

async fn cycle(tx: &std::sync::mpsc::Sender<MultiEvent>) -> bluer::Result<()> {
    let session = Session::new().await?;
    let adapter = session.default_adapter().await?;
    if !adapter.is_powered().await.unwrap_or(false) {
        adapter.set_powered(true).await?;
    }
    info!(
        adapter = adapter.name(),
        sources = SOURCES.len(),
        "ble-multi: scan-once"
    );

    // ---- scan-once: collect (spec, addr) for every source in range ----
    let found = discover(&adapter).await?;
    if found.is_empty() {
        info!("ble-multi: no known sources in scan window");
        return Ok(());
    }
    for (spec, addr) in &found {
        info!(source = spec.label, %addr, "ble-multi: will connect");
    }

    // ---- connect-N + subscribe-N concurrently on this single runtime ----
    // The discovery stream was dropped inside `discover` before we get here,
    // so we hold connections WITHOUT an active scan running (v2 rule).
    let loops = found.into_iter().map(|(spec, addr)| {
        let adapter = adapter.clone();
        let tx = tx.clone();
        async move { device_loop(adapter, spec, addr, tx).await }
    });
    futures::future::join_all(loops).await;
    Ok(())
}

/// Constrain discovery to our network's service UUIDs (membership marker +
/// each source's service) so foreign devices never reach the scan loop.
/// Best-effort; `AR_BLE_NOFILTER=1` or old BlueZ falls back to scan-all.
async fn apply_discovery_filter(adapter: &Adapter) {
    if std::env::var("AR_BLE_NOFILTER").ok().as_deref() == Some("1") {
        info!("ble-multi: discovery filter disabled (AR_BLE_NOFILTER=1)");
        return;
    }
    let mut uuids = std::collections::HashSet::new();
    uuids.insert(Uuid::from_u128(AR_NET_SVC));
    for s in SOURCES {
        uuids.insert(s.service);
    }
    let filter = bluer::DiscoveryFilter {
        uuids,
        transport: bluer::DiscoveryTransport::Le,
        ..Default::default()
    };
    if let Err(e) = adapter.set_discovery_filter(filter).await {
        warn!("ble-multi: set_discovery_filter failed ({e}); scanning unfiltered");
    }
}

/// One discovery pass: returns every known source seen, deduped by address.
async fn discover(adapter: &Adapter) -> bluer::Result<Vec<(SourceSpec, Address)>> {
    apply_discovery_filter(adapter).await;
    let events = adapter.discover_devices().await?;
    let mut found: Vec<(SourceSpec, Address)> = Vec::new();
    let _ = timeout(SCAN_WINDOW, async {
        tokio::pin!(events);
        while let Some(ev) = events.next().await {
            if let AdapterEvent::DeviceAdded(addr) = ev {
                if let Ok(dev) = adapter.device(addr) {
                    if let Ok(Some(name)) = dev.name().await {
                        if let Some(spec) = SOURCES.iter().find(|s| s.names.contains(&name.as_str())) {
                            if !found.iter().any(|(_, a)| *a == addr) {
                                debug!(%addr, %name, "ble-multi: matched source");
                                found.push((*spec, addr));
                            }
                        }
                    }
                }
            }
            if found.len() == SOURCES.len() {
                break; // all known sources located — stop early
            }
        }
    })
    .await; // `events` dropped here → discovery stops before we connect
    Ok(found)
}

/// Hold one device: connect, subscribe, pump; reconnect on drop up to
/// `MAX_FAILS`, then return so the engine can re-scan.
async fn device_loop(
    adapter: Adapter,
    spec: SourceSpec,
    addr: Address,
    tx: std::sync::mpsc::Sender<MultiEvent>,
) {
    let mut fails = 0u32;
    loop {
        match connect_and_pump(&adapter, &spec, addr, &tx).await {
            Ok(()) => {
                fails = 0;
                info!(source = spec.label, %addr, "ble-multi: link ended, reconnecting");
            }
            Err(e) => {
                fails += 1;
                warn!(source = spec.label, %addr, "ble-multi: error: {e} ({fails}/{MAX_FAILS})");
            }
        }
        let _ = tx.send(MultiEvent::Disconnected { source: spec.label, addr });
        if fails >= MAX_FAILS {
            warn!(source = spec.label, "ble-multi: retry budget spent; engine will re-scan");
            return;
        }
        sleep(RECONNECT_BACKOFF).await;
    }
}

async fn connect_and_pump(
    adapter: &Adapter,
    spec: &SourceSpec,
    addr: Address,
    tx: &std::sync::mpsc::Sender<MultiEvent>,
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
                warn!(source = spec.label, "ble-multi: connect {attempt}/3: {e}");
                sleep(Duration::from_millis(700)).await;
            }
        }
    }
    if !connected {
        device.connect().await?;
    }
    let _ = tx.send(MultiEvent::Connected { source: spec.label, addr });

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
                    if tx.send(MultiEvent::Notify { source: spec.label, addr, data: bytes }).is_err() {
                        return Ok(()); // consumer gone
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
