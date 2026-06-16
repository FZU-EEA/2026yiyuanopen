//! Real BLE data source — port of `BleManager.kt` from the Android XRHUD app.
//!
//! Connects to a BLE peripheral advertising as `200helmet` (or legacy `XR_HUD_ESP32`), subscribes to
//! the notify characteristic, falls back to periodic polling (500 ms), parses
//! the ASCII `KEY:value;KEY:value;...\n` protocol and ships `HudData`
//! snapshots over the same `mpsc::Sender<HudData>` that `demo.rs` uses.
//!
//! Threading: `main.rs` is sync (Slint event loop). We spawn a `std::thread`
//! that owns a per-thread Tokio current-thread runtime via `block_on`.
//! `bluer` is async-only (zbus / dbus), so the worker drives the runtime;
//! everything that crosses back into Rust-sync world is the `mpsc::Sender`.
//!
//! Reconnect: the outer loop never returns. On any error (no adapter, scan
//! timeout, GATT failure, link drop) we log, sleep 3 s, and start over.
//! This matches the Kotlin behaviour where `startScan()` reschedules itself.

use std::sync::mpsc::Sender;
use std::time::Duration;

use bluer::gatt::remote::Characteristic;
use bluer::{
    Adapter, AdapterEvent, Address, Device, Session, Uuid,
};
use futures::{pin_mut, StreamExt};
use tokio::time::{sleep, timeout};
use tracing::{debug, error, info, warn};

use crate::data::{HudData, TurnDirection};

// ----- Protocol constants — must match BleManager.kt -----
/// GAP names accepted for the bike sensor. `200helmet` is the V2 name
/// (ar-network-spec/20-ble-helmet-protocol.md); `XR_HUD_ESP32` is the legacy
/// firmware name, kept so old units still pair. Either one matches.
const DEVICE_NAMES: &[&str] = &["200helmet", "XR_HUD_ESP32"];
const SERVICE_UUID: Uuid = Uuid::from_u128(0x4fafc201_1fb5_459e_8fcc_c5c9c331914b);
const CHAR_UUID:    Uuid = Uuid::from_u128(0xbeb5483e_36e1_4688_b7f5_ea07361b26a8);

const SCAN_TIMEOUT:    Duration = Duration::from_secs(30);
const RETRY_BACKOFF:   Duration = Duration::from_secs(3);
const POLL_INTERVAL:   Duration = Duration::from_millis(500);
// How long to wait for the adapter to appear at startup before each retry.
const ADAPTER_RETRY:   Duration = Duration::from_secs(5);

/// Helmet telemetry over the ar-glove unix socket (bike-hci0-unify Phase 1).
/// The hub owns hci0 in both modes and relays the helmet's `\n`-terminated
/// KEY:value frames to `/run/ar-helmet.sock`; we read them and feed the SAME
/// `ParseState` as the bluer path, so ar-hud needs no BLE stack of its own
/// (which would pull up bluetoothd and black-screen bike mode). Reconnects
/// every `RETRY_BACKOFF` if the hub is not up yet.
pub fn run_socket(tx: Sender<HudData>) {
    use std::io::Read;
    use std::os::unix::net::UnixStream;
    const PATH: &str = "/run/ar-helmet.sock";
    std::thread::spawn(move || loop {
        match UnixStream::connect(PATH) {
            Ok(mut stream) => {
                info!("HUD source: helmet socket connected {}", PATH);
                let mut state = ParseState::default();
                let mut buf = [0u8; 256];
                loop {
                    match stream.read(&mut buf) {
                        Ok(0) => {
                            info!("helmet socket closed by hub");
                            break;
                        }
                        Ok(n) => {
                            if let Some(snap) = state.feed(&buf[..n]) {
                                if tx.send(snap).is_err() {
                                    return; // UI gone
                                }
                            }
                        }
                        Err(e) => {
                            warn!("helmet socket read error: {}", e);
                            break;
                        }
                    }
                }
            }
            Err(e) => warn!("helmet socket connect failed: {} (ar-glove up?)", e),
        }
        std::thread::sleep(RETRY_BACKOFF);
    });
}

/// Spawn the BLE worker thread. Returns immediately; the thread loops forever.
pub fn run(tx: Sender<HudData>) {
    std::thread::Builder::new()
        .name("ble-source".into())
        .spawn(move || {
            let rt = match tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                Ok(rt) => rt,
                Err(e) => {
                    error!("BLE: cannot start tokio runtime: {e}");
                    return;
                }
            };
            rt.block_on(async move { ble_main_loop(tx).await });
        })
        .expect("ble thread spawn failed");
}

/// Top-level forever-loop: get adapter → scan → connect → consume → retry.
async fn ble_main_loop(tx: Sender<HudData>) {
    loop {
        match try_once(&tx).await {
            Ok(()) => {
                // Disconnected cleanly (peer gone) — sleep & retry.
                warn!("BLE: session ended, reconnecting after {:?}", RETRY_BACKOFF);
            }
            Err(e) => {
                warn!("BLE: error in session: {e}; retrying after {:?}", RETRY_BACKOFF);
            }
        }
        sleep(RETRY_BACKOFF).await;
    }
}

/// One full attempt: open session, scan, connect, subscribe, pump notifications.
/// Returns Ok on graceful disconnect, Err on any failure.
async fn try_once(tx: &Sender<HudData>) -> bluer::Result<()> {
    let session = Session::new().await?;
    let adapter = wait_for_adapter(&session).await?;
    info!(
        "BLE: using adapter {} ({})",
        adapter.name(),
        adapter.address().await?
    );
    if !adapter.is_powered().await? {
        info!("BLE: powering adapter");
        adapter.set_powered(true).await?;
    }

    let address = scan_for_device(&adapter).await?;
    info!("BLE: found bike sensor at {address}, connecting…");

    let device = adapter.device(address)?;
    connect_with_retry(&device).await?;

    let characteristic = match find_characteristic(&device).await? {
        Some(c) => c,
        None => {
            return Err(bluer::Error {
                kind: bluer::ErrorKind::ServicesUnresolved,
                message: format!(
                    "characteristic {CHAR_UUID} not found under service {SERVICE_UUID}"
                ),
            });
        }
    };
    info!("BLE: characteristic acquired, starting data pump");

    pump_data(&device, &characteristic, tx).await
}

/// Loop until BlueZ exposes at least one adapter; never gives up.
async fn wait_for_adapter(session: &Session) -> bluer::Result<Adapter> {
    loop {
        match session.default_adapter().await {
            Ok(a) => return Ok(a),
            Err(e) => {
                warn!("BLE: no adapter yet ({e}); waiting {:?}", ADAPTER_RETRY);
                sleep(ADAPTER_RETRY).await;
            }
        }
    }
}

/// Scan up to SCAN_TIMEOUT for `DEVICE_NAME`, returning its address.
async fn scan_for_device(adapter: &Adapter) -> bluer::Result<Address> {
    info!("BLE: scanning for {DEVICE_NAMES:?} (timeout {:?})", SCAN_TIMEOUT);
    let events = adapter.discover_devices().await?;
    pin_mut!(events);

    let scan = async {
        while let Some(evt) = events.next().await {
            if let AdapterEvent::DeviceAdded(addr) = evt {
                if let Ok(dev) = adapter.device(addr) {
                    // Address known peers may already have cached name.
                    let name = dev.name().await.ok().flatten();
                    if let Some(n) = name.as_deref() {
                        debug!("BLE: discovered {addr} name={n}");
                        if DEVICE_NAMES.contains(&n) {
                            return Ok::<Address, bluer::Error>(addr);
                        }
                    }
                }
            }
        }
        Err(bluer::Error {
            kind: bluer::ErrorKind::NotFound,
            message: "discovery stream ended".into(),
        })
    };

    match timeout(SCAN_TIMEOUT, scan).await {
        Ok(r) => r,
        Err(_) => Err(bluer::Error {
            kind: bluer::ErrorKind::NotFound,
            message: format!("scan timeout, no {DEVICE_NAMES:?}"),
        }),
    }
}

/// Connect; bluer takes care of pairing-free LE devices.
async fn connect_with_retry(device: &Device) -> bluer::Result<()> {
    for attempt in 1..=3u32 {
        match device.connect().await {
            Ok(()) => return Ok(()),
            Err(e) => {
                warn!("BLE: connect attempt {attempt}/3 failed: {e}");
                sleep(Duration::from_millis(800)).await;
            }
        }
    }
    device.connect().await
}

/// Walk the device's services to find the target characteristic.
/// Waits up to ~5s for service discovery to settle.
async fn find_characteristic(device: &Device) -> bluer::Result<Option<Characteristic>> {
    for _ in 0..10u32 {
        if device.is_services_resolved().await? {
            break;
        }
        sleep(Duration::from_millis(500)).await;
    }
    for service in device.services().await? {
        if service.uuid().await? == SERVICE_UUID {
            for ch in service.characteristics().await? {
                if ch.uuid().await? == CHAR_UUID {
                    return Ok(Some(ch));
                }
            }
        }
    }
    Ok(None)
}

/// Subscribe to notifications and concurrently poll-read every 500 ms.
/// Returns when device disconnects or any IO error occurs.
async fn pump_data(
    device: &Device,
    char: &Characteristic,
    tx: &Sender<HudData>,
) -> bluer::Result<()> {
    let mut state = ParseState::default();

    // Try notifications first (the Kotlin code does too).
    let notify_supported = char
        .flags()
        .await
        .map(|f| f.notify || f.indicate)
        .unwrap_or(false);

    if notify_supported {
        info!("BLE: subscribing to notifications");
        let notif = char.notify().await?;
        pin_mut!(notif);

        loop {
            tokio::select! {
                // Notification arrived
                evt = notif.next() => {
                    match evt {
                        Some(bytes) => {
                            if let Some(snap) = state.feed(&bytes) {
                                if tx.send(snap).is_err() {
                                    return Ok(()); // UI gone
                                }
                            }
                        }
                        None => {
                            info!("BLE: notification stream ended");
                            return Ok(());
                        }
                    }
                }

                // Periodic poll-read as fallback (matches Kotlin POLL_INTERVAL)
                _ = sleep(POLL_INTERVAL) => {
                    if !device.is_connected().await? {
                        info!("BLE: device disconnected");
                        return Ok(());
                    }
                    if let Ok(bytes) = char.read().await {
                        if !bytes.is_empty() {
                            if let Some(snap) = state.feed(&bytes) {
                                if tx.send(snap).is_err() {
                                    return Ok(());
                                }
                            }
                        }
                    }
                }
            }
        }
    } else {
        // Pure poll mode
        warn!("BLE: characteristic has no notify flag — pure poll");
        loop {
            sleep(POLL_INTERVAL).await;
            if !device.is_connected().await? {
                return Ok(());
            }
            let bytes = char.read().await?;
            if let Some(snap) = state.feed(&bytes) {
                if tx.send(snap).is_err() {
                    return Ok(());
                }
            }
        }
    }
}

// ----- Line buffer + protocol parser -----

#[derive(Default)]
struct ParseState {
    buf: String,
    snap: HudData,
}

impl ParseState {
    /// Feed raw bytes, returning a fresh HudData snapshot if at least one
    /// `\n`-terminated line was processed.
    fn feed(&mut self, bytes: &[u8]) -> Option<HudData> {
        let chunk = match std::str::from_utf8(bytes) {
            Ok(s) => s,
            Err(_) => return None, // garbled — drop, keep buffer for next time
        };
        self.buf.push_str(chunk);

        let mut produced = false;
        while let Some(idx) = self.buf.find('\n') {
            let line = self.buf[..idx].trim().to_string();
            self.buf.drain(..=idx);
            if line.is_empty() {
                continue;
            }
            self.apply_line(&line);
            produced = true;
        }

        produced.then(|| self.snap.clone())
    }

    fn apply_line(&mut self, line: &str) {
        for part in line.split(';') {
            let Some((k, v)) = part.split_once(':') else { continue };
            let k = k.trim();
            let v = v.trim();
            match k {
                "HR"    => self.snap.heart_rate = v.parse().unwrap_or(0),
                "SPD"   => self.snap.speed = v.parse().unwrap_or(0),
                "DEST"  => self.snap.destination = v.to_string(),
                "TIME"  => self.snap.remaining_time = v.to_string(),
                "DIST"  => self.snap.remaining_distance = v.to_string(),
                "LOC"   => self.snap.current_location = v.to_string(),
                "TURN"  => self.snap.next_turn_direction = TurnDirection::parse(v),
                "TDIST" => self.snap.next_turn_distance = v.to_string(),
                "LS"    => self.snap.left_signal = v == "1",
                "RS"    => self.snap.right_signal = v == "1",
                _ => {}
            }
        }
    }
}
