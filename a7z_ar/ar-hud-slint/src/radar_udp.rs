//! UDP radar source — A7Z (consumer) side of the omnidirectional threat ring.
//!
//! Implements ar-network-spec/40-radar-threat-frame.md §7 **Mode A**
//! (subscribe-driven, DHCP-proof). When enabled it:
//!   * binds `udp/6691` (`AR_RADAR_PORT`),
//!   * every 3 s sends `AR-RADAR-SUB v1\n` **from src port 6691** to
//!     `AR_RADAR_HOST:6692` so the RK3588 producer learns where to stream,
//!   * receives `\n`-terminated `RADAR:` / `RADAR_OK:` datagrams and feeds each
//!     through the SAME line parser as the helmet path (`ble::ParseState`),
//!     shipping the resulting `HudData` over the shared UI mpsc channel,
//!   * fail-renders the ring (`radar_ok = false`) after 1 s with no datagram
//!     (40-§7.4 — the A7Z self-protects regardless of the producer).
//!
//! Disabled (no-op) unless `AR_RADAR_UDP=1` **and** `AR_RADAR_HOST` is set, so
//! `--demo` and the default BLE path are completely unaffected.

use std::net::UdpSocket;
use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};

use tracing::{info, warn};

use crate::ble::ParseState;
use crate::data::HudData;

/// A7Z radar listen / SUB source port (40-§7.9).
const A7Z_RADAR_PORT: u16 = 6691;
/// RK3588 subscription listen port (40-§7.9).
const RK_SUB_PORT: u16 = 6692;
/// SUB renewal cadence (40-§7.3 Mode A).
const SUB_INTERVAL: Duration = Duration::from_secs(3);
/// Fail-render after this long with no datagram (40-§7.4).
const FAIL_TIMEOUT: Duration = Duration::from_secs(1);
/// recv() wakeup granularity so we can run the SUB / liveness timers.
const RECV_TIMEOUT: Duration = Duration::from_millis(250);
/// Reconnect backoff after a socket error.
const RETRY_BACKOFF: Duration = Duration::from_secs(3);
/// Subscription datagram payload (40-§7.3 / §7.8).
const SUB_PAYLOAD: &[u8] = b"AR-RADAR-SUB v1\n";

/// Spawn the UDP radar source iff `AR_RADAR_UDP=1` and `AR_RADAR_HOST=<ip>`.
/// No-op otherwise. `tx` is a clone of the shared UI channel.
pub fn spawn(tx: Sender<HudData>) {
    if std::env::var("AR_RADAR_UDP").as_deref() != Ok("1") {
        return;
    }
    let host = match std::env::var("AR_RADAR_HOST") {
        Ok(h) if !h.trim().is_empty() => h.trim().to_string(),
        _ => {
            info!("AR_RADAR_UDP=1 but AR_RADAR_HOST unset — radar UDP source disabled");
            return;
        }
    };
    let port = env_port("AR_RADAR_PORT", A7Z_RADAR_PORT);
    let sub_port = env_port("AR_RADAR_SUB_PORT", RK_SUB_PORT);

    std::thread::Builder::new()
        .name("radar-udp".into())
        .spawn(move || radar_loop(tx, host, port, sub_port))
        .expect("radar-udp thread spawn failed");
}

fn env_port(key: &str, default: u16) -> u16 {
    std::env::var(key)
        .ok()
        .and_then(|s| s.trim().parse().ok())
        .unwrap_or(default)
}

/// Forever-loop: (re)bind the socket and pump; back off on socket errors.
/// Returns only when `tx` is closed (UI gone).
fn radar_loop(tx: Sender<HudData>, host: String, port: u16, sub_port: u16) {
    loop {
        match run_once(&tx, &host, port, sub_port) {
            Ok(()) => return, // UI gone
            Err(e) => {
                warn!("radar UDP: {e}; retry in {:?}", RETRY_BACKOFF);
                std::thread::sleep(RETRY_BACKOFF);
            }
        }
    }
}

/// One socket lifetime: subscribe, receive, parse, ship; enforce liveness.
fn run_once(tx: &Sender<HudData>, host: &str, port: u16, sub_port: u16) -> std::io::Result<()> {
    let sock = UdpSocket::bind(("0.0.0.0", port))?;
    sock.set_read_timeout(Some(RECV_TIMEOUT))?;
    let sub_addr = format!("{host}:{sub_port}");
    info!("radar UDP: bound udp/{port}; subscribing to {sub_addr} every {:?}", SUB_INTERVAL);

    let mut state = ParseState::default();
    let mut buf = [0u8; 2048];

    // Send the first SUB immediately so the producer can start streaming.
    let _ = sock.send_to(SUB_PAYLOAD, &sub_addr);
    let mut last_sub = Instant::now();
    let mut last_data: Option<Instant> = None;
    let mut offline_sent = false;

    loop {
        // Mode-A subscription renewal (every 3 s).
        if last_sub.elapsed() >= SUB_INTERVAL {
            if let Err(e) = sock.send_to(SUB_PAYLOAD, &sub_addr) {
                warn!("radar UDP: SUB send failed: {e}");
            }
            last_sub = Instant::now();
        }

        match sock.recv_from(&mut buf) {
            Ok((n, _src)) => {
                last_data = Some(Instant::now());
                offline_sent = false;
                if let Some(snap) = state.feed(&buf[..n]) {
                    if tx.send(snap).is_err() {
                        return Ok(()); // UI gone
                    }
                }
            }
            // Read timeout → no datagram this window; fall through to liveness.
            Err(ref e)
                if e.kind() == std::io::ErrorKind::WouldBlock
                    || e.kind() == std::io::ErrorKind::TimedOut => {}
            Err(e) => return Err(e),
        }

        // Liveness: once data has started, >1 s of silence fail-renders the
        // ring exactly once (until the next datagram clears `offline_sent`).
        if let Some(t) = last_data {
            if !offline_sent && t.elapsed() > FAIL_TIMEOUT {
                if tx.send(state.mark_radar_offline()).is_err() {
                    return Ok(());
                }
                offline_sent = true;
            }
        }
    }
}
