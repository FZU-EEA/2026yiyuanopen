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
use std::time::{Duration, Instant};

use bluer::gatt::remote::Characteristic;
use bluer::{
    Adapter, AdapterEvent, Address, Device, Session, Uuid,
};
use futures::{pin_mut, StreamExt};
use tokio::time::{sleep, timeout};
use tracing::{debug, error, info, warn};

use crate::data::{HudData, RadarThreat, TurnDirection};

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
    // No RADAR / RADAR_OK line for this long ⇒ the omni radar link is dead. The
    // RK3588 producer streams RADAR_OK:1 at ~2 Hz even with zero targets, so 3 s
    // of radar silence is unambiguous. ar-ble-hub just goes quiet when its radar
    // L2CAP link drops (it sends no RADAR_OK:0 sentinel), so the consumer MUST
    // self-detect — otherwise the ring + status strip would show a stale
    // "online" forever after the radar disconnects.
    const RADAR_FAIL_TIMEOUT: Duration = Duration::from_secs(3);
    // No SAT: key for this long ⇒ the GNSS telemetry feed is stale (helmet link
    // down, F413 rebooting, old firmware without GNSS keys). The 200U emits a
    // telemetry frame every ~1-3 s, so 10 s of silence is unambiguous. gps_ok
    // latches false (map shows NO GNSS) until SAT frames resume.
    const GPS_FAIL_TIMEOUT: Duration = Duration::from_secs(10);
    // No telemetry key at all for this long ⇒ the 200U BLE link itself is down
    // (drives the top-strip BT pill, which nothing fed in socket mode before).
    const BT_FAIL_TIMEOUT: Duration = Duration::from_secs(10);
    std::thread::spawn(move || loop {
        match UnixStream::connect(PATH) {
            Ok(mut stream) => {
                info!("HUD source: helmet socket connected {}", PATH);
                // Wake read() periodically so the radar-liveness timer still runs
                // when the socket is silent (no helmet, radar dropped).
                let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
                let mut state = ParseState::default();
                let mut buf = [0u8; 256];
                let mut last_radar = Instant::now();
                let mut radar_offline = false;
                let mut last_gps = Instant::now();
                let mut gps_offline = false;
                let mut last_bt = Instant::now();
                let mut bt_offline = false;
                loop {
                    match stream.read(&mut buf) {
                        Ok(0) => {
                            info!("helmet socket closed by hub");
                            break;
                        }
                        Ok(n) => {
                            // Any RADAR / RADAR_OK traffic ⇒ radar link alive.
                            if contains_radar(&buf[..n]) {
                                last_radar = Instant::now();
                                radar_offline = false;
                            }
                            if contains_sat(&buf[..n]) {
                                last_gps = Instant::now();
                                gps_offline = false;
                            }
                            if contains_telemetry(&buf[..n]) {
                                last_bt = Instant::now();
                                bt_offline = false;
                            }
                            if let Some(snap) = state.feed(&buf[..n]) {
                                if tx.send(snap).is_err() {
                                    return; // UI gone
                                }
                            }
                        }
                        // Read timeout → no bytes this window; fall through to the
                        // radar-liveness check below.
                        Err(ref e)
                            if e.kind() == std::io::ErrorKind::WouldBlock
                                || e.kind() == std::io::ErrorKind::TimedOut => {}
                        Err(e) => {
                            warn!("helmet socket read error: {}", e);
                            break;
                        }
                    }
                    // Radar liveness: once the stream stops carrying RADAR frames
                    // (link dropped / producer down), mark the ring + strip offline
                    // exactly once. Cleared automatically when frames resume above.
                    if !radar_offline && last_radar.elapsed() > RADAR_FAIL_TIMEOUT {
                        if tx.send(state.mark_radar_offline()).is_err() {
                            return; // UI gone
                        }
                        radar_offline = true;
                    }
                    // GNSS-feed liveness: same self-detect pattern as radar —
                    // the producer goes silent rather than sending a sentinel.
                    if !gps_offline && last_gps.elapsed() > GPS_FAIL_TIMEOUT {
                        if tx.send(state.mark_gps_offline()).is_err() {
                            return; // UI gone
                        }
                        gps_offline = true;
                    }
                    // Helmet-link liveness → BT pill.
                    if !bt_offline && last_bt.elapsed() > BT_FAIL_TIMEOUT {
                        if tx.send(state.mark_bt_offline()).is_err() {
                            return; // UI gone
                        }
                        bt_offline = true;
                    }
                }
                // Socket gone entirely ⇒ radar is offline too; tell the UI before
                // we sleep & reconnect so the strip never shows a stale "online".
                if tx.send(state.mark_radar_offline()).is_err() {
                    return;
                }
            }
            Err(e) => warn!("helmet socket connect failed: {} (ar-glove up?)", e),
        }
        std::thread::sleep(RETRY_BACKOFF);
    });
}

/// True if the byte slice carries an ASCII `RADAR` token (`RADAR:` threat list
/// or `RADAR_OK:` heartbeat) — used as the radar-liveness signal on the socket.
fn contains_radar(bytes: &[u8]) -> bool {
    bytes.windows(5).any(|w| w == b"RADAR")
}

/// `SAT:` in the byte stream ⇒ this chunk carries a GNSS telemetry frame from
/// the 200U (the key is emitted every frame, fix or not), so the GNSS feed is
/// alive even if the fix itself is invalid.
fn contains_sat(bytes: &[u8]) -> bool {
    bytes.windows(4).any(|w| w == b"SAT:")
}

/// Any 200U telemetry key ⇒ the helmet BLE link is alive (drives the BT pill).
/// The firmware rotates HR/SPD/A/O/SAT frames at ~0.7 s, so one of these
/// three-byte-safe keys shows up every couple of seconds while connected.
fn contains_telemetry(bytes: &[u8]) -> bool {
    bytes
        .windows(4)
        .any(|w| w == b"SAT:" || w == b"SPD:" || &w[..3] == b"HR:")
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
//
// `pub(crate)` so the UDP radar source (`radar_udp.rs`) can reuse the exact
// same line parser for the omni `RADAR:` / `RADAR_OK:` frames it receives over
// WiFi (ar-network-spec/40 §5: "parsed by the same ParseState family").

#[derive(Default)]
pub(crate) struct ParseState {
    buf: String,
    snap: HudData,
    /// Last accepted `RADAR:` frame_id, for UDP-reorder / drop detection
    /// (40-§7.5). `None` until the first frame.
    last_radar_frame: Option<u16>,
}

impl ParseState {
    /// Feed raw bytes, returning a fresh HudData snapshot if at least one
    /// `\n`-terminated line was processed.
    pub(crate) fn feed(&mut self, bytes: &[u8]) -> Option<HudData> {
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

    /// Force the radar ring offline (radar UDP liveness timeout, 40-§7.4) and
    /// return the resulting snapshot.
    pub(crate) fn mark_radar_offline(&mut self) -> HudData {
        self.snap.radar_ok = false;
        self.snap.clone()
    }

    /// Force GNSS invalid (stale-telemetry watchdog in `run_socket`) and return
    /// the snapshot. lat/lon keep their last good value — only the lock drops.
    pub(crate) fn mark_gps_offline(&mut self) -> HudData {
        self.snap.gps_ok = false;
        self.snap.satellites = 0;
        self.snap.clone()
    }

    /// Force the helmet BLE link offline (telemetry-silence watchdog) and
    /// return the snapshot — dims the top-strip BT pill.
    pub(crate) fn mark_bt_offline(&mut self) -> HudData {
        self.snap.bt_connected = false;
        self.snap.clone()
    }

    fn apply_line(&mut self, raw: &str) {
        // 1) Line-level `*HH` XOR checksum (40-§2 / 20-§2.2.5). A present-but-
        //    invalid checksum drops the WHOLE line — never mutates UI state.
        let Some(line) = verify_checksum(raw) else { return };

        // 2) `RADAR:` is NOT `;`-`KEY:value` — it's a comma/pipe threat list.
        if line.starts_with("RADAR:") {
            if let Some(frame) = parse_radar_line(line) {
                if frame_is_newer(self.last_radar_frame, frame.frame_id) {
                    self.last_radar_frame = Some(frame.frame_id);
                    self.snap.radar_threats = frame.threats;
                }
            }
            return;
        }

        // 3) Standard `KEY:value;…` status line (RADAR_OK rides along here too).
        for part in line.split(';') {
            let Some((k, v)) = part.split_once(':') else { continue };
            let k = k.trim();
            let v = v.trim();
            match k {
                // HR/SPD/SAT only ever come from the 200U over BLE, so any of
                // them doubles as proof the helmet link is up (BT pill).
                "HR"       => {
                    self.snap.heart_rate = v.parse().unwrap_or(0);
                    self.snap.bt_connected = true;
                }
                "SPD"      => {
                    // Legacy int field + the V2 readout both come from the
                    // 200U's GPS-derived speed (integer km/h on the wire).
                    self.snap.speed = v.parse().unwrap_or(0);
                    self.snap.speed_kmh = self.snap.speed as f32;
                    self.snap.bt_connected = true;
                }
                "DEST"     => self.snap.destination = v.to_string(),
                "TIME"     => self.snap.remaining_time = v.to_string(),
                "DIST"     => self.snap.remaining_distance = v.to_string(),
                "LOC"      => self.snap.current_location = v.to_string(),
                "TURN"     => self.snap.next_turn_direction = TurnDirection::parse(v),
                "TDIST"    => self.snap.next_turn_distance = v.to_string(),
                "LS"       => self.snap.left_signal = v == "1",
                "RS"       => self.snap.right_signal = v == "1",
                // GNSS from the 200U. The EC200U's QBTGATSNOD AT notify caps
                // the payload at ~12 bytes (11 confirmed OK, 13 rejected), so
                // the firmware rotates single-key frames and uses one-letter
                // keys for position: A=lat, O=lon ("A:24.90855\n" = 11 B).
                // 0 = no fix — never recentre the map on the Gulf of Guinea,
                // keep the last good position under the NO GNSS veil.
                "LAT" | "A" => {
                    if let Ok(x) = v.parse::<f64>() {
                        if x != 0.0 {
                            self.snap.lat = x;
                            tracing::debug!(lat = x, "gnss lat update");
                        }
                    }
                }
                "LON" | "O" => {
                    if let Ok(x) = v.parse::<f64>() {
                        if x != 0.0 {
                            self.snap.lon = x;
                            tracing::debug!(lon = x, "gnss lon update");
                        }
                    }
                }
                // Behavior.md §1.1: ≥ 4 sats = ride-ready fix.
                "SAT"      => {
                    self.snap.satellites = v.parse().unwrap_or(0);
                    self.snap.gps_ok = self.snap.satellites >= 4;
                    self.snap.bt_connected = true;
                }
                "RADAR_OK" => self.snap.radar_ok = v == "1",
                _ => {}
            }
        }
    }
}

// ----- Standalone radar parsing (no Slint, unit-testable) -----

/// One decoded `RADAR:` frame: its ordering id and per-bearing threats.
#[derive(Debug, PartialEq)]
pub(crate) struct RadarFrame {
    pub frame_id: u16,
    pub threats: Vec<RadarThreat>,
}

/// Validate & strip a trailing `*HH` XOR checksum (40-§2 / 20-§2.2.5).
///
/// `HH` is the 2-hex (case-insensitive) XOR of every byte before `*`. Returns:
///   * `Some(payload)` with `*HH` removed when the checksum is valid;
///   * `Some(line)` unchanged when the line carries no `*HH` token at all
///     (checksum is optional);
///   * `None` when a well-formed `*HH` token is present but does NOT match →
///     the caller drops the whole line.
fn verify_checksum(line: &str) -> Option<&str> {
    let Some(star) = line.rfind('*') else { return Some(line) };
    let sum = &line[star + 1..];
    // Only a trailing `*` + exactly two hex digits counts as a checksum token;
    // any other `*` is treated as literal data (no checksum → pass through).
    if sum.len() != 2 || !sum.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Some(line);
    }
    let payload = &line[..star];
    let want = u8::from_str_radix(sum, 16).ok()?;
    let have = payload.bytes().fold(0u8, |acc, b| acc ^ b);
    (want == have).then_some(payload)
}

/// Parse a checksum-stripped `RADAR:` line into a [`RadarFrame`].
///
/// Wire (40-§2): `RADAR:<frame_id>,<bearing>,<dist>,<closing>[|<bearing>,<dist>,<closing>…]`
/// Returns `None` only if the header / `frame_id` is unusable. Individual
/// malformed threat groups are tolerated (skipped) so one bad return cannot
/// blank the whole ring. `bearing` is normalised into `[0,360)`; a missing or
/// non-numeric `closing` defaults to `0`.
fn parse_radar_line(line: &str) -> Option<RadarFrame> {
    let body = line.strip_prefix("RADAR:")?;
    let (id_str, rest) = match body.split_once(',') {
        Some((a, b)) => (a, b),
        None => (body, ""), // header only — a frame with zero threats
    };
    let frame_id: u16 = id_str.trim().parse().ok()?;

    let mut threats = Vec::new();
    for group in rest.split('|') {
        if group.trim().is_empty() {
            continue;
        }
        let mut it = group.split(',');
        let (Some(b), Some(d)) = (it.next(), it.next()) else { continue };
        let (Ok(bearing), Ok(dist)) = (b.trim().parse::<f32>(), d.trim().parse::<f32>())
        else {
            continue; // bad bearing/dist → tolerate, skip this return
        };
        let closing = it.next().and_then(|c| c.trim().parse::<f32>().ok()).unwrap_or(0.0);
        threats.push(RadarThreat {
            bearing_deg: bearing.rem_euclid(360.0),
            dist_m: dist,
            closing_kmh: closing,
        });
    }
    Some(RadarFrame { frame_id, threats })
}

/// u16 sequence comparison with a half-range wrap window (40-§7.5): accept
/// `incoming` iff it is strictly newer than `last` (or `last` is `None`).
/// Forward distance in `1..=0x7FFF` is "newer" (incl. wrap past 65535); `0`
/// (duplicate) and `>= 0x8000` (older / reorder) are rejected.
fn frame_is_newer(last: Option<u16>, incoming: u16) -> bool {
    match last {
        None => true,
        Some(last) => {
            let fwd = incoming.wrapping_sub(last);
            fwd != 0 && fwd < 0x8000
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // ---- (a) RADAR: parse — multi-threat, pipe-separated, bad field tolerated
    #[test]
    fn radar_multi_threat() {
        let f = parse_radar_line("RADAR:1024,135.0,30.4,18.0|180.0,95.0,0.0|225.0,62.1,8.0")
            .expect("parse");
        assert_eq!(f.frame_id, 1024);
        assert_eq!(f.threats.len(), 3);
        assert_eq!(f.threats[0], RadarThreat { bearing_deg: 135.0, dist_m: 30.4, closing_kmh: 18.0 });
        assert_eq!(f.threats[1], RadarThreat { bearing_deg: 180.0, dist_m: 95.0, closing_kmh: 0.0 });
        assert_eq!(f.threats[2], RadarThreat { bearing_deg: 225.0, dist_m: 62.1, closing_kmh: 8.0 });
    }

    #[test]
    fn radar_closing_optional_and_bearing_wrap() {
        // 2nd group omits closing (→0); 3rd group bearing 370 wraps to 10.
        let f = parse_radar_line("RADAR:7,90,40.0,5|270,55.5|370,12,3").unwrap();
        assert_eq!(f.threats.len(), 3);
        assert_eq!(f.threats[1].closing_kmh, 0.0);
        assert_eq!(f.threats[2].bearing_deg, 10.0);
    }

    #[test]
    fn radar_bad_group_tolerated() {
        // "junk" group is skipped; the good groups still parse.
        let f = parse_radar_line("RADAR:3,0,100,0|junk|180,40,2").unwrap();
        assert_eq!(f.threats.len(), 2);
        assert_eq!(f.threats[0].bearing_deg, 0.0);
        assert_eq!(f.threats[1].bearing_deg, 180.0);
    }

    #[test]
    fn radar_header_only_is_empty_frame() {
        let f = parse_radar_line("RADAR:42").unwrap();
        assert_eq!(f.frame_id, 42);
        assert!(f.threats.is_empty());
    }

    // ---- (b) *HH checksum — valid passes (stripped), invalid drops the line
    #[test]
    fn checksum_valid_strips_and_passes() {
        // XOR of "RADAR:1025,135.0,29.8,19.2" == 0x74 (verified by hand).
        let p = "RADAR:1025,135.0,29.8,19.2";
        let want = p.bytes().fold(0u8, |a, b| a ^ b);
        assert_eq!(want, 0x74);
        let line = format!("{p}*{want:02X}");
        assert_eq!(verify_checksum(&line), Some(p));
        // Lowercase hex also accepted.
        let line_lc = format!("{p}*{want:02x}");
        assert_eq!(verify_checksum(&line_lc), Some(p));
    }

    #[test]
    fn checksum_invalid_drops_line() {
        // Correct sum is 0x74; an off-by-one (0x75) must reject → None → drop.
        assert_eq!(verify_checksum("RADAR:1025,135.0,29.8,19.2*75"), None);
    }

    #[test]
    fn checksum_absent_passes_unchanged() {
        let l = "RADAR:1,0,100,0";
        assert_eq!(verify_checksum(l), Some(l));
        // RADAR_OK with no checksum also unchanged.
        assert_eq!(verify_checksum("RADAR_OK:1"), Some("RADAR_OK:1"));
    }

    #[test]
    fn checksum_drop_blocks_state_via_apply_line() {
        let mut st = ParseState::default();
        // Valid frame accepted.
        st.apply_line("RADAR:1,0,30,0");
        assert_eq!(st.snap.radar_threats.len(), 1);
        // Corrupt checksum on a follow-up frame → dropped, state unchanged.
        st.apply_line("RADAR:2,90,99,0*00");
        assert_eq!(st.snap.radar_threats.len(), 1);
        assert_eq!(st.snap.radar_threats[0].bearing_deg, 0.0);
    }

    // ---- (c) frame_id wrap / old-drop
    #[test]
    fn frame_ordering_accepts_newer_rejects_old_and_dup() {
        assert!(frame_is_newer(None, 0));
        assert!(frame_is_newer(Some(10), 11));
        assert!(!frame_is_newer(Some(10), 10)); // duplicate
        assert!(!frame_is_newer(Some(10), 9));  // older
        // Wrap: last near max, incoming small → still newer.
        assert!(frame_is_newer(Some(65530), 3));
        // Reorder across the half-range boundary is treated as old.
        assert!(!frame_is_newer(Some(3), 65530));
    }

    #[test]
    fn apply_line_drops_out_of_order_frame() {
        let mut st = ParseState::default();
        st.apply_line("RADAR:100,0,30,0");
        assert_eq!(st.snap.radar_threats[0].bearing_deg, 0.0);
        // Older frame_id 99 → ignored, threats unchanged.
        st.apply_line("RADAR:99,90,40,0");
        assert_eq!(st.snap.radar_threats[0].bearing_deg, 0.0);
        // Newer frame_id 101 → applied.
        st.apply_line("RADAR:101,180,50,0");
        assert_eq!(st.snap.radar_threats[0].bearing_deg, 180.0);
    }

    #[test]
    fn radar_ok_arm_toggles_flag() {
        let mut st = ParseState::default();
        st.apply_line("RADAR_OK:0");
        assert!(!st.snap.radar_ok);
        st.apply_line("RADAR_OK:1");
        assert!(st.snap.radar_ok);
        // Embedded in a status line too.
        st.apply_line("HR:120;RADAR_OK:0;SPD:20");
        assert!(!st.snap.radar_ok);
        assert_eq!(st.snap.heart_rate, 120);
    }

    // ---- (d) GNSS keys from the 200U telemetry (LAT/LON/SAT + short A/O)
    #[test]
    fn gps_fix_updates_position_and_lock() {
        let mut st = ParseState::default();
        st.apply_line("HR:0;SPD:0;LAT:24.90855;LON:118.58743;SAT:6");
        assert_eq!(st.snap.lat, 24.90855);
        assert_eq!(st.snap.lon, 118.58743);
        assert_eq!(st.snap.satellites, 6);
        assert!(st.snap.gps_ok);
    }

    #[test]
    fn gps_rotating_single_key_frames_accumulate() {
        // The 200U sends one short frame per tick (AT notify ~12-byte cap):
        let mut st = ParseState::default();
        st.apply_line("A:24.90855");
        st.apply_line("O:118.58743");
        st.apply_line("SAT:7");
        st.apply_line("SPD:23");
        assert_eq!(st.snap.lat, 24.90855);
        assert_eq!(st.snap.lon, 118.58743);
        assert!(st.snap.gps_ok);
        assert_eq!(st.snap.speed_kmh, 23.0);
    }

    #[test]
    fn gps_below_four_sats_is_not_ride_ready() {
        let mut st = ParseState::default();
        st.apply_line("LAT:24.90855;LON:118.58743;SAT:3");
        assert!(!st.snap.gps_ok); // Behavior.md §1.1: ≥ 4 sats required
        st.apply_line("SAT:4");
        assert!(st.snap.gps_ok);
    }

    #[test]
    fn gps_no_fix_keeps_last_position() {
        let mut st = ParseState::default();
        st.apply_line("LAT:24.90855;LON:118.58743;SAT:6");
        // Fix lost: firmware sends zeros — position must NOT jump to 0,0.
        st.apply_line("HR:0;SPD:0;LAT:0;LON:0;SAT:0");
        assert_eq!(st.snap.lat, 24.90855);
        assert_eq!(st.snap.lon, 118.58743);
        assert_eq!(st.snap.satellites, 0);
        assert!(!st.snap.gps_ok);
    }

    #[test]
    fn mark_gps_offline_drops_lock_keeps_position() {
        let mut st = ParseState::default();
        st.apply_line("LAT:24.90855;LON:118.58743;SAT:6");
        let snap = st.mark_gps_offline();
        assert!(!snap.gps_ok);
        assert_eq!(snap.satellites, 0);
        assert_eq!(snap.lat, 24.90855);
    }

    // ---- (e) helmet-link liveness → BT pill
    #[test]
    fn telemetry_frames_mark_bt_connected() {
        let mut st = ParseState::default();
        assert!(!st.snap.bt_connected);
        st.apply_line("HR:0");
        assert!(st.snap.bt_connected);
        let snap = st.mark_bt_offline();
        assert!(!snap.bt_connected);
        st.apply_line("SAT:0"); // any rotating slot revives the pill
        assert!(st.snap.bt_connected);
    }

    #[test]
    fn contains_telemetry_matches_rotating_keys() {
        assert!(contains_telemetry(b"HR:0\n"));
        assert!(contains_telemetry(b"SPD:12\n"));
        assert!(contains_telemetry(b"SAT:0\n"));
        assert!(!contains_telemetry(b"A:24.50050\n"));
        assert!(!contains_telemetry(b"RADAR_OK:1\n"));
    }
}
