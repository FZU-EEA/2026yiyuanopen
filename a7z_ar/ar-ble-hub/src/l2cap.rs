//! Raw L2CAP ATT glove transport — the A7Z's *working* BLE-central path.
//!
//! Why not bluer/bluetoothd? On this AIC8800D80 controller bluetoothd's
//! background scan / auto-connect jams the single LE-initiator slot, so
//! `Device1.Connect()` returns `EBUSY`; and with `HCI_ADVERTISING` set the
//! kernel routes an L2CAP LE connect down the slave (directed-advertising)
//! path and rejects it with `EINVAL`. The recipe that actually holds a central
//! link (proven by btmon + raw HCI, 2026-06-15) is:
//!
//!   bluetoothd OFF · `btmgmt le on` · **advertising OFF** · LE *Extended*
//!   Create Connection (the legacy 0x000d form is `Command Disallowed`).
//!
//! With advertising cleared the kernel takes `hci_connect_le_scan()` (central)
//! and a plain L2CAP ATT socket connects and streams. We open that socket
//! directly (libc) and run a tiny ATT client: optional MTU exchange → Find
//! Information sweep to locate the input characteristic's CCCD → write 0x0001
//! to enable notifications → forward each 40-byte notify payload as a
//! `HubEvent::Frame`, identical to what the old bluer path produced, so the
//! 解算 core (calib/gesture/roll) downstream is untouched.

use std::os::raw::{c_int, c_void};
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use tokio::sync::mpsc::UnboundedSender;
use tracing::{debug, error, info, warn};

use crate::ble::HubEvent;
use crate::registry::{Hand, SourceKind};

// --- BlueZ/Linux constants the `libc` crate doesn't expose ---
const AF_BLUETOOTH: c_int = 31;
const BTPROTO_L2CAP: c_int = 0;
const SOL_BLUETOOTH: c_int = 274;
const BT_SECURITY: c_int = 4;
const BT_SECURITY_LOW: u8 = 1;
const L2CAP_CID_ATT: u16 = 4;
const BDADDR_LE_PUBLIC: u8 = 1;
const BDADDR_LE_RANDOM: u8 = 2;

/// glove_L BLE MAC (stable). Override with `AR_GLOVE_ADDR=AA:BB:..`.
const DEFAULT_GLOVE_ADDR: &str = "00:9C:17:26:50:D0";

/// Shared cell holding the helmet's (addr_le, addr_type), filled by the glove
/// reader's pre-scan (we can only scan while the radio is free, i.e. before the
/// glove L2CAP link is up) and read by the helmet reader.
pub type HelmetSlot = std::sync::Arc<std::sync::Mutex<Option<([u8; 6], u8)>>>;

/// Shared cell holding the radar's (addr_le, addr_type) — same shape/role as
/// `HelmetSlot`. Filled by the glove reader's single name-scan (which now serves
/// helmet + radar) only when `AR_RADAR=1`, and read by the radar reader.
pub type RadarSlot = HelmetSlot;

/// Cooperative rescan request. The helmet reader raises it when its address is
/// unknown or has gone stale (helmet rebooted → new random address); the glove
/// reader sees it, briefly yields the radio (drops the glove link), rescans
/// "200helmet" by name, refills `HelmetSlot`, then reconnects. This is the only
/// way to rediscover a re-randomised helmet without restarting the service,
/// given the AIC8800's single LE-initiator slot can't scan while a link is held.
pub type RescanReq = std::sync::Arc<AtomicBool>;

/// Initial cool-down between cooperative rescans. Each rescan power-cycles the
/// controller and runs a ~10 s discovery, which blips glove input — so requests
/// are rate-limited and back off (×2, capped) while the helmet stays absent, and
/// reset once it reconnects. Zero cost in steady state (helmet present → no scan).
const RESCAN_COOLDOWN_INIT: Duration = Duration::from_secs(45);
const RESCAN_COOLDOWN_MAX: Duration = Duration::from_secs(180);

/// Input characteristic UUID 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002 in ATT wire
/// order (128-bit little-endian) — what a Find Information response carries.
const GLOVE_INPUT_UUID_LE: [u8; 16] = [
    0x02, 0x00, 0x3a, 0x5b, 0x6f, 0x9d, 0x10, 0x9a, 0x3e, 0x4c, 0x21, 0x9b, 0x00, 0x7a, 0x8e, 0x5c,
];
/// Client Characteristic Configuration descriptor UUID (0x2902), wire order.
const CCCD_UUID_LE: [u8; 2] = [0x02, 0x29];

/// Radar threat-line characteristic 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006 in ATT
/// wire order (128-bit little-endian). Per ar-network-spec/23-ble-radar-protocol.md:
/// a single Notify char carries the whole `RADAR:`/`RADAR_OK:` line stream.
/// Identical to GLOVE_INPUT_UUID_LE except the first byte (0x06 = `…0006`).
const RADAR_CHAR_UUID_LE: [u8; 16] = [
    0x06, 0x00, 0x3a, 0x5b, 0x6f, 0x9d, 0x10, 0x9a, 0x3e, 0x4c, 0x21, 0x9b, 0x00, 0x7a, 0x8e, 0x5c,
];

/// Helmet telemetry characteristic beb5483e-36e1-4688-b7f5-ea07361b26a8 in ATT
/// wire order (128-bit little-endian = full byte reversal). Per the 200helmet
/// protocol (Notify + Read, KEY:value;... ASCII frames).
const HELMET_CHAR_UUID_LE: [u8; 16] = [
    0xa8, 0x26, 0x1b, 0x36, 0x07, 0xea, 0xf5, 0xb7, 0x88, 0x46, 0xe1, 0x36, 0x3e, 0x48, 0xb5, 0xbe,
];
/// 0xFFE1 in ATT wire order (16-bit). The real F413 200helmet exposes its
/// telemetry on the generic BLE-UART char 0xFFE1 (Notify+Read), NOT the 128-bit
/// spec UUID. We match either; 0xFFE1 wins on the actual hardware.
const FFE1_UUID_LE: [u8; 2] = [0xe1, 0xff];
/// 0xFFE2 in ATT wire order — the 200helmet's light-control char (Read+Write).
/// Payload is the ASCII frame `210,HEAD,LEFT,RIGHT,211` (helmet_ble.py); PC→200U
/// writes to it were verified 100% reliable in the 2026-06-13 bring-up.
const FFE2_UUID_LE: [u8; 2] = [0xe2, 0xff];

/// Latest turn-signal state for the 200helmet light strips, produced by the
/// press-pattern plane (main.rs) and consumed by the helmet pump, which writes
/// it to 0xFFE2 whenever `seq` advances (and once per (re)connect, so a
/// rebooted 200U re-syncs).
#[derive(Debug, Default, Clone, Copy)]
pub struct LightCmd {
    pub seq: u32,
    pub left: bool,
    pub right: bool,
}
pub type LightSync = std::sync::Arc<std::sync::Mutex<LightCmd>>;

#[repr(C)]
struct SockAddrL2 {
    l2_family: u16,
    l2_psm: u16,
    l2_bdaddr: [u8; 6],
    l2_cid: u16,
    l2_bdaddr_type: u8,
}

/// "00:9C:17:26:50:D0" → the 6 raw bytes in L2CAP (little-endian) order.
fn parse_addr_le(s: &str) -> Option<[u8; 6]> {
    let parts: Vec<&str> = s.split(':').collect();
    if parts.len() != 6 {
        return None;
    }
    let mut b = [0u8; 6];
    for (i, p) in parts.iter().enumerate() {
        b[5 - i] = u8::from_str_radix(p.trim(), 16).ok()?;
    }
    Some(b)
}

/// Forever: prepare the controller as a central, hold the glove link, reconnect
/// on drop. Runs on a dedicated blocking thread (raw sockets, not async).
pub fn run_glove_reader(
    tx: UnboundedSender<HubEvent>,
    helmet_slot: HelmetSlot,
    radar_slot: RadarSlot,
    rescan_req: RescanReq,
) {
    let addr_str = std::env::var("AR_GLOVE_ADDR").unwrap_or_else(|_| DEFAULT_GLOVE_ADDR.to_string());
    let dst = match parse_addr_le(&addr_str) {
        Some(d) => d,
        None => {
            error!(addr = %addr_str, "AR_GLOVE_ADDR is not a valid BD address");
            return;
        }
    };
    info!(glove = %addr_str, "glove transport: raw L2CAP ATT (bluetoothd-free central)");
    setup_controller();
    // Pre-scan the by-name sources here, while the radio is still free — the AIC8800
    // cannot discover by name once the glove L2CAP link is held. ONE scan serves
    // both helmet (200helmet) and, when AR_RADAR=1, radar (ar_radar); the readers
    // pick their addresses up from the shared slots. When neither is enabled this
    // is a no-op (glove-only path unchanged).
    prescan_sources(&helmet_slot, &radar_slot);

    // AR_NO_GLOVE=1: skip the glove L2CAP link entirely and act only as the
    // scanner / cooperative-rescan servicer. Frees the single LE-initiator for the
    // helmet/radar readers — needed to bench-test radar without a physical glove
    // (an absent glove's connect() otherwise hogs the initiator and starves the
    // radar/helmet connects). setup_controller + prescan already ran above.
    if std::env::var("AR_NO_GLOVE").as_deref() == Ok("1") {
        info!("AR_NO_GLOVE=1 — glove link disabled; scanner / rescan-servicer only");
        loop {
            if rescan_req.swap(false, Ordering::SeqCst) {
                info!("no-glove: servicing cooperative rescan (helmet + ar_radar)");
                scan_and_fill(&helmet_slot, &radar_slot);
                ensure_central();
            }
            thread::sleep(Duration::from_secs(2));
        }
    }

    let mut fails = 0u32;
    loop {
        match connect_and_pump(dst, &tx, &rescan_req) {
            Ok(()) => {
                fails = 0;
                info!("glove link ended; reconnecting");
            }
            Err(e) => {
                fails += 1;
                warn!(error = %e, "glove link error; reconnecting");
            }
        }
        // The radio is now free (glove link dropped). If the helmet OR radar reader
        // asked for a rescan (its address is unknown/stale), service it here — this
        // is the only window the single-initiator AIC8800 can discover by name. The
        // shared rescan flag is satisfied by a SINGLE scan that refills both slots.
        if rescan_req.swap(false, Ordering::SeqCst) {
            info!("glove yielded radio — cooperative rescan (200helmet + ar_radar)");
            scan_and_fill(&helmet_slot, &radar_slot);
            ensure_central();
        } else if fails > 0 && fails % 5 == 0 {
            // Don't power-cycle the radio on every drop (it churns the glove link);
            // only re-assert central config if connects keep failing (advertising
            // could have crept back).
            warn!(fails, "repeated glove failures — re-asserting central config");
            ensure_central();
        }
        thread::sleep(Duration::from_secs(2));
    }
}

/// DUAL-LINK SPIKE (Phase 0, spec 2026-06-16-bike-hci0-unify-design §5): hold the
/// helmet via a SECOND raw L2CAP central, concurrently with the glove, to prove
/// the single-initiator AIC8800 can carry both. Enabled only when `AR_HELMET_ADDR`
/// is set. The glove reader owns controller setup; this staggers behind it.
/// Helmet advertises a LE *Random* address (vs the glove's Public).
pub fn run_helmet_reader(
    tx: UnboundedSender<HubEvent>,
    helmet_slot: HelmetSlot,
    rescan_req: RescanReq,
    light: LightSync,
) {
    // AR_HELMET_ADDR=AA:BB:.. is a manual override (testing). Otherwise AR_HELMET=1
    // enables scan-by-name: the helmet's BLE address is a *random static* address
    // regenerated on every BLE start (helmet reboot), so it is discovered by GAP
    // name "200helmet" — by the glove reader's pre-scan (we cannot scan while a
    // link is held), then read from the shared slot here. When the cached address
    // goes stale (helmet rebooted), we ask the glove reader to yield + rescan.
    let manual = std::env::var("AR_HELMET_ADDR").ok().filter(|s| !s.is_empty());
    let scan_mode = std::env::var("AR_HELMET").as_deref() == Ok("1");
    if manual.is_none() && !scan_mode {
        return; // helmet reader disabled
    }
    info!(scan = scan_mode, "helmet transport: raw L2CAP ATT (telemetry -> ar-hud socket)");
    // The glove reader runs setup_controller() + the helmet pre-scan; settle first.
    thread::sleep(Duration::from_secs(4));
    let mut connect_fails = 0u32;
    // Rate-limit + back off cooperative rescans (each blips glove input ~10 s).
    let mut last_request = Instant::now()
        .checked_sub(RESCAN_COOLDOWN_MAX)
        .unwrap_or_else(Instant::now); // allow an immediate first request
    let mut cooldown = RESCAN_COOLDOWN_INIT;
    loop {
        let target = match manual {
            Some(ref a) => parse_addr_le(a).map(|d| (d, BDADDR_LE_RANDOM)),
            None => *helmet_slot.lock().unwrap(), // filled by the glove reader's (re)scan
        };
        match target {
            Some((dst, addr_type)) => match connect_and_pump_helmet(dst, addr_type, &tx, &light) {
                Ok(()) => {
                    // Connected and streamed, then the link ended cleanly. The
                    // address is good — retry it cheaply (no scan) and reset backoff.
                    connect_fails = 0;
                    cooldown = RESCAN_COOLDOWN_INIT;
                    info!("helmet link ended; retrying cached address");
                }
                Err(e) => {
                    connect_fails += 1;
                    warn!(error = %e, connect_fails, "helmet link error");
                    // Manual address never changes → keep retrying it. In scan mode,
                    // repeated connect failures mean the cached address is stale
                    // (helmet rebooted with a new random address): drop it and ask
                    // the glove reader to rescan by name.
                    if manual.is_none() && connect_fails >= 3 {
                        if request_rescan(&rescan_req, &mut last_request, &mut cooldown) {
                            *helmet_slot.lock().unwrap() = None;
                            connect_fails = 0;
                        }
                    }
                }
            },
            None => {
                // No known address (helmet was off at startup, or just dropped):
                // ask the glove reader to yield the radio and rescan by name. The
                // request is rate-limited/backed-off inside request_rescan, so an
                // absent helmet won't storm glove blips; the glove reader refills
                // the slot after its next rescan.
                if manual.is_some() {
                    warn!("AR_HELMET_ADDR is not a valid BD address");
                } else {
                    request_rescan(&rescan_req, &mut last_request, &mut cooldown);
                }
            }
        }
        thread::sleep(Duration::from_secs(2));
    }
}

/// RADAR reader (ar-network-spec/23-ble-radar-protocol.md): hold the `ar_radar`
/// peripheral via a raw L2CAP central, subscribe its Notify threat-line char, and
/// relay each `RADAR:`/`RADAR_OK:` line to ar-hud over the SAME unix socket as the
/// helmet (ar-hud's ParseState renders both → OmniThreatRingV2). Structure mirrors
/// `run_helmet_reader`: it is a *consumer* of cooperative rescans (the glove
/// reader's single scan refills both slots), not the yielder.
///
/// ADDITIVE / GATED: returns immediately unless `AR_RADAR=1` (scan-by-name) or
/// `AR_RADAR_ADDR=AA:BB:..` (manual override). When neither is set this never
/// scans, never opens a link, and never raises a rescan — so the glove + helmet
/// single-initiator schedule is byte-for-byte unchanged.
pub fn run_radar_reader(tx: UnboundedSender<HubEvent>, radar_slot: RadarSlot, rescan_req: RescanReq) {
    let manual = std::env::var("AR_RADAR_ADDR").ok().filter(|s| !s.is_empty());
    let scan_mode = std::env::var("AR_RADAR").as_deref() == Ok("1");
    if manual.is_none() && !scan_mode {
        return; // radar reader disabled — no 3rd link, no extra scan
    }
    info!(scan = scan_mode, "radar transport: raw L2CAP ATT (threat lines -> ar-hud socket)");
    // Stagger start behind the glove setup + helmet's 4s settle so three LE
    // initiations don't collide on the single-initiator slot.
    thread::sleep(Duration::from_secs(6));
    let mut connect_fails = 0u32;
    // Rate-limit + back off cooperative rescans (each blips glove input ~10 s).
    // Independent cooldown state from the helmet reader, sharing the same flag.
    let mut last_request = Instant::now()
        .checked_sub(RESCAN_COOLDOWN_MAX)
        .unwrap_or_else(Instant::now); // allow an immediate first request
    let mut cooldown = RESCAN_COOLDOWN_INIT;
    loop {
        let target = match manual {
            // RK3588 bluez-peripheral advertises with the controller's PUBLIC
            // identity address (no privacy), unlike the helmet's LE-random.
            Some(ref a) => parse_addr_le(a).map(|d| (d, BDADDR_LE_PUBLIC)),
            None => *radar_slot.lock().unwrap(), // filled by the glove reader's (re)scan
        };
        match target {
            Some((dst, addr_type)) => match connect_and_pump_radar(dst, addr_type, &tx) {
                Ok(()) => {
                    // Streamed, then ended cleanly. Cached address is good — retry
                    // it cheaply (no scan) and reset backoff.
                    connect_fails = 0;
                    cooldown = RESCAN_COOLDOWN_INIT;
                    info!("radar link ended; retrying cached address");
                }
                Err(e) => {
                    connect_fails += 1;
                    warn!(error = %e, connect_fails, "radar link error");
                    // Manual address never changes → keep retrying. In scan mode,
                    // repeated failures mean the cached address is stale (radar
                    // rebooted with a new random address): drop it and ask the glove
                    // reader to rescan by name (single scan refills both slots).
                    if manual.is_none() && connect_fails >= 3 {
                        if request_rescan(&rescan_req, &mut last_request, &mut cooldown) {
                            *radar_slot.lock().unwrap() = None;
                            connect_fails = 0;
                        }
                    }
                }
            },
            None => {
                // No known address: ask the glove reader to yield + rescan by name.
                // Rate-limited inside request_rescan so an absent radar can't storm
                // glove blips; the glove reader refills the slot after its rescan.
                if manual.is_some() {
                    warn!("AR_RADAR_ADDR is not a valid BD address");
                } else {
                    request_rescan(&rescan_req, &mut last_request, &mut cooldown);
                }
            }
        }
        thread::sleep(Duration::from_secs(2));
    }
}

/// Radar variant of connect_and_pump: connect, locate the Notify threat-line char
/// by its 128-bit UUID, enable Notify on its CCCD, then forward each notify payload
/// RAW to ar-hud. Radar is Notify-only — NO helmet-style poll-read. A `RADAR:` line
/// may be split across consecutive notifications; we forward fragments as-is (ar-hud's
/// ParseState frames on `\n`, so no app-level reassembly here).
fn connect_and_pump_radar(
    dst: [u8; 6],
    addr_type: u8,
    tx: &UnboundedSender<HubEvent>,
) -> std::io::Result<()> {
    let fd = open_att(dst, addr_type)?;
    let _guard = FdGuard(fd);
    info!("radar L2CAP ATT connected");
    let (val_handle, cccd, _light) = discover_char(fd, &RADAR_CHAR_UUID_LE)?;
    info!(
        vh = format!("0x{val_handle:04x}"),
        cccd = cccd.map(|c| format!("0x{c:04x}")),
        "radar threat-line char located (UUID-matched)"
    );
    if let Some(c) = cccd {
        att_write(fd, &[0x12, (c & 0xff) as u8, (c >> 8) as u8, 0x01, 0x00])?;
        let _ = att_read_until(fd, &[0x13], 4);
        info!("radar notify enabled on threat-line CCCD");
    }
    let mut buf = [0u8; 256];
    let mut frames: u64 = 0;
    // The 3588's BLE notify stream has periodic >4 s gaps (RKNN inference hitches /
    // heartbeat jitter) while the link is still alive, so a single 4 s read timeout is
    // a false "dead link" that made the ring flap every ~37 s. Only tear down after
    // several consecutive timeouts (~20 s of true silence); reset on any byte.
    let mut idle = 0u32;
    const RADAR_IDLE_DEAD: u32 = 5; // 5 × 4 s ≈ 20 s sustained silence = really dead
    loop {
        // Notify-only drain. Per spec §5 RADAR_OK heartbeats at >=2 Hz; *sustained*
        // silence (not a single hitch) means a dead link (mirrors the glove's
        // timeout-as-dead on this AIC8800 driver, where POLLHUP is not always raised).
        let n = match att_read(fd, &mut buf, 4000) {
            Ok(0) => {
                warn!("radar link closed (EOF)");
                return Ok(());
            }
            Ok(n) => {
                idle = 0;
                n
            }
            Err(e) if is_timeout(&e) => {
                idle += 1;
                if idle >= RADAR_IDLE_DEAD {
                    warn!(idle_s = idle * 4, "radar silent too long — assuming link dead");
                    return Ok(());
                }
                continue;
            }
            Err(e) => return Err(e),
        };
        // ATT Handle Value Notification: [0x1B, handle_lo, handle_hi, value..].
        if n >= 3 && buf[0] == 0x1b {
            frames += 1;
            if frames == 1 || frames % 256 == 0 {
                info!(frames, len = n - 3, "radar frame stream alive");
            }
            // Forward the notify payload RAW (fragment as-is) to the helmet socket.
            let _ = tx.send(HubEvent::Frame {
                kind: SourceKind::Radar,
                data: buf[3..n].to_vec(),
            });
        }
    }
}

/// Raise the cooperative-rescan flag, rate-limited and with exponential back-off.
/// Returns true if a fresh request was raised. No-op if one is already pending or
/// the cool-down has not elapsed, so an absent helmet can't storm glove blips.
fn request_rescan(req: &RescanReq, last: &mut Instant, cooldown: &mut Duration) -> bool {
    if req.load(Ordering::SeqCst) {
        return false; // a request is already pending
    }
    if last.elapsed() < *cooldown {
        return false; // cooling down
    }
    req.store(true, Ordering::SeqCst);
    *last = Instant::now();
    warn!(
        cooldown_s = cooldown.as_secs(),
        "helmet address unknown/stale — requested cooperative rescan (radio yield)"
    );
    *cooldown = (*cooldown * 2).min(RESCAN_COOLDOWN_MAX);
    true
}

/// Helmet scan-by-name is active: AR_HELMET=1 and no manual AR_HELMET_ADDR
/// override. Mirrors the guards the original `prescan_helmet` used.
fn helmet_scan_mode() -> bool {
    std::env::var("AR_HELMET").as_deref() == Ok("1")
        && std::env::var("AR_HELMET_ADDR").ok().filter(|s| !s.is_empty()).is_none()
}

/// Radar scan-by-name is active: AR_RADAR=1 and no manual AR_RADAR_ADDR override.
fn radar_scan_mode() -> bool {
    std::env::var("AR_RADAR").as_deref() == Ok("1")
        && std::env::var("AR_RADAR_ADDR").ok().filter(|s| !s.is_empty()).is_none()
}

/// ONE name-scan that refills whichever scan-by-name slots are enabled. A single
/// `scan_all_named()` serves helmet + radar so the radio is never power-cycled
/// twice (a second scan would double the glove-input blip). The radar slot is
/// filled only when AR_RADAR=1; the helmet slot only in helmet scan mode. No-op
/// (no scan at all) when neither is enabled — preserving the glove-only path.
fn scan_and_fill(helmet_slot: &HelmetSlot, radar_slot: &RadarSlot) {
    let want_helmet = helmet_scan_mode();
    let want_radar = radar_scan_mode();
    if !want_helmet && !want_radar {
        return; // glove-only — no scan (byte-for-byte original behaviour)
    }
    let found = scan_all_named();
    if want_helmet {
        match found.iter().find(|(n, _, _)| n == "200helmet") {
            Some((_, a, t)) => {
                *helmet_slot.lock().unwrap() = Some((*a, *t));
                info!("scan: 200helmet address discovered");
            }
            None => warn!(
                "scan: 200helmet not advertising — will auto-discover via cooperative \
                 rescan once it powers on (no restart needed)"
            ),
        }
    }
    if want_radar {
        match found.iter().find(|(n, _, _)| n == "ar_radar") {
            Some((_, a, t)) => {
                *radar_slot.lock().unwrap() = Some((*a, *t));
                info!("scan: ar_radar address discovered");
            }
            None => warn!(
                "scan: ar_radar not advertising — will auto-discover via cooperative \
                 rescan once it powers on (no restart needed)"
            ),
        }
    }
}

/// Called once by the glove reader after `setup_controller()` while the radio is
/// still free: discover the enabled by-name sources ("200helmet" and, when
/// AR_RADAR=1, "ar_radar") in a SINGLE scan and store their addresses in the
/// shared slots. No-op (no scan, no controller churn, no settle) when neither
/// scan-by-name source is enabled — the original glove-only / manual-address path.
fn prescan_sources(helmet_slot: &HelmetSlot, radar_slot: &RadarSlot) {
    if !helmet_scan_mode() && !radar_scan_mode() {
        return;
    }
    scan_and_fill(helmet_slot, radar_slot);
    // `find` left the controller in discovery state — re-assert the central config
    // so the glove (and helmet/radar) L2CAP connects succeed.
    ensure_central();
    thread::sleep(Duration::from_millis(1000));
}

/// Discover ALL GAP-named devices currently advertising via a short `btmgmt` LE
/// scan, returning (name, addr_le_bytes, addr_type) for each. ONE scan serves
/// every by-name source (helmet + radar) so we never power-cycle the radio twice.
/// Devices re-randomise their static address each boot, so they must be discovered
/// by name. MUST run while the radio is free (no glove link held) — the AIC8800
/// will not discover while connected.
fn scan_all_named() -> Vec<(String, [u8; 6], u8)> {
    // Full scan-friendly controller sequence — the same power-cycle the standalone
    // scan uses, which actually surfaces devices on this AIC8800. (setup_controller's
    // residual state returns devices=0 from `find`.) Calling btmgmt directly, like
    // setup_controller, so we don't depend on `timeout` being on the service PATH.
    run("btmgmt", &["-i", "hci0", "power", "off"]);
    run("btmgmt", &["-i", "hci0", "le", "on"]);
    run("btmgmt", &["-i", "hci0", "bredr", "off"]);
    run("btmgmt", &["-i", "hci0", "connectable", "off"]);
    run("btmgmt", &["-i", "hci0", "advertising", "off"]);
    run("btmgmt", &["-i", "hci0", "power", "on"]);
    thread::sleep(Duration::from_millis(500));
    // btmgmt's discovery only accumulates dev_found results with a controlling
    // TTY; via a plain Command (no PTY) `find` returns devices=0. Run it under
    // `script -qec` to give it a PTY. `find -l` self-terminates after its window.
    let out = match std::process::Command::new("script")
        .args(["-qec", "btmgmt -i hci0 find -l", "/dev/null"])
        .output()
    {
        Ok(o) => o,
        Err(e) => {
            warn!(error = %e, "scan: scripted btmgmt find spawn failed");
            return Vec::new();
        }
    };
    let text = String::from_utf8_lossy(&out.stdout);
    let n_dev = text.matches("dev_found:").count();
    info!(devices = n_dev, "scan: btmgmt find done");
    // A `name` line associates with the most recent `dev_found` line — exactly the
    // pairing the original helmet-only parse used; we just collect every pair.
    let mut found: Vec<(String, [u8; 6], u8)> = Vec::new();
    let mut last: Option<([u8; 6], u8)> = None;
    for line in text.lines() {
        let l = line.trim();
        if let Some(rest) = l.strip_prefix("hci0 dev_found: ") {
            // "<ADDR> type LE <Public|Random> rssi ..."
            let addr_str = rest.split_whitespace().next().unwrap_or("");
            let ty = if rest.contains("Random") {
                BDADDR_LE_RANDOM
            } else {
                BDADDR_LE_PUBLIC
            };
            last = parse_addr_le(addr_str).map(|d| (d, ty));
        } else if let Some(name) = l.strip_prefix("name ") {
            if let Some((addr, ty)) = last {
                found.push((name.trim().to_string(), addr, ty));
            }
        }
    }
    found
}

/// Helmet-only entry point: the current advertised address of "200helmet", or
/// None. Retained as a thin filter over `scan_all_named()` (preserving its prior
/// contract); the live glove-reader path now uses `scan_and_fill` so one scan
/// serves both helmet + radar. `#[allow(dead_code)]` because nothing calls this
/// on the hot path anymore.
#[allow(dead_code)]
fn scan_helmet_addr() -> Option<([u8; 6], u8)> {
    scan_all_named()
        .into_iter()
        .find(|(name, _, _)| name == "200helmet")
        .map(|(_, addr, ty)| (addr, ty))
}

/// Helmet variant of connect_and_pump: connects (LE Random), enables notify on
/// EVERY CCCD found (helmet-GATT-agnostic — avoids hand-encoding its char UUID),
/// then pumps notifications. Proves the radio carries a second concurrent link.
fn connect_and_pump_helmet(
    dst: [u8; 6],
    addr_type: u8,
    tx: &UnboundedSender<HubEvent>,
    light: &LightSync,
) -> std::io::Result<()> {
    let fd = open_att(dst, addr_type)?;
    let _guard = FdGuard(fd);
    info!("helmet L2CAP ATT connected");
    // Locate the telemetry characteristic by its UUID (not the cccd-1 heuristic),
    // then enable Notify on its CCCD if present. Telemetry char is Notify + READ
    // (helmet protocol §2.1); ar-hud also polls Read @500ms.
    let (val_handle, cccd, light_handle) = discover_char(fd, &HELMET_CHAR_UUID_LE)?;
    info!(
        vh = format!("0x{val_handle:04x}"),
        cccd = cccd.map(|c| format!("0x{c:04x}")),
        light = light_handle.map(|h| format!("0x{h:04x}")),
        "helmet telemetry char located (UUID-matched)"
    );
    if let Some(c) = cccd {
        att_write(fd, &[0x12, (c & 0xff) as u8, (c >> 8) as u8, 0x01, 0x00])?;
        let _ = att_read_until(fd, &[0x13], 4);
        info!("helmet notify enabled on telemetry CCCD");
    }
    // Drain notifications AND poll-read the telemetry value handle. Logs the ASCII
    // so the helmet's actual telemetry (KEY:value;...) or emptiness is visible.
    let val_handles = [val_handle];
    let mut buf = [0u8; 256];
    let mut frames: u64 = 0;
    let mut empty_polls: u32 = 0;
    // Turn-signal downlink: force a sync on every (re)connect (None ≠ any seq) —
    // the 200U may have rebooted and lost its latched LEFT/RIGHT state.
    let mut light_seq_written: Option<u32> = None;
    loop {
        // 1) drain a pushed notification if one is waiting (short poll).
        match att_read(fd, &mut buf, 150) {
            Ok(0) => {
                warn!("helmet link closed (EOF)");
                return Ok(());
            }
            Ok(n) if n >= 3 && buf[0] == 0x1b => {
                frames += 1;
                let val = &buf[3..n];
                info!(frames, len = val.len(), text = %String::from_utf8_lossy(val), "helmet NOTIFY");
                let _ = tx.send(HubEvent::Frame { kind: SourceKind::Helmet, data: val.to_vec() });
            }
            _ => {}
        }
        // 2) poll-read each candidate telemetry value handle (ATT Read 0x0A).
        let mut got = false;
        for vh in &val_handles {
            if att_write(fd, &[0x0a, (vh & 0xff) as u8, (vh >> 8) as u8]).is_err() {
                return Ok(());
            }
            if let Ok(pdu) = att_read_until(fd, &[0x0b, 0x01], 3) {
                if pdu[0] == 0x0b && pdu.len() > 1 && !pdu[1..].iter().all(|&b| b == 0) {
                    let val = &pdu[1..];
                    got = true;
                    frames += 1;
                    if frames <= 4 || frames % 16 == 0 {
                        info!(frames, vh = format!("0x{vh:04x}"), len = val.len(),
                              text = %String::from_utf8_lossy(val), "helmet POLL-READ");
                    }
                    let _ = tx.send(HubEvent::Frame { kind: SourceKind::Helmet, data: val.to_vec() });
                }
            }
        }
        if !got {
            empty_polls += 1;
            if empty_polls == 1 || empty_polls % 10 == 0 {
                info!(empty_polls, "helmet poll-read empty (no telemetry data — idle/no sensors?)");
            }
        } else {
            empty_polls = 0;
        }
        // 3) turn-signal downlink: when the press plane advanced the seq, write
        //    the light frame `210,HEAD,LEFT,RIGHT,211` to 0xFFE2 (ATT Write
        //    Request; snapshot_lights_20260702 BLE_API.md). The frame is
        //    all-or-nothing, so every write must assert a HEAD state too — the
        //    200helmet's PF6 head light defaults ON at boot, and riding wants it
        //    on, so we assert 1 (override: AR_HELMET_HEADLIGHT=0). A failed
        //    write means the link died → reconnect.
        if let Some(lh) = light_handle {
            let cmd = *light.lock().unwrap();
            if light_seq_written != Some(cmd.seq) {
                let head = match std::env::var("AR_HELMET_HEADLIGHT").as_deref() {
                    Ok("0") => 0,
                    _ => 1,
                };
                let frame = format!("210,{},{},{},211", head, cmd.left as u8, cmd.right as u8);
                let mut pdu = vec![0x12, (lh & 0xff) as u8, (lh >> 8) as u8];
                pdu.extend_from_slice(frame.as_bytes());
                if att_write(fd, &pdu).is_err() {
                    warn!("helmet light write failed — reconnecting");
                    return Ok(());
                }
                let _ = att_read_until(fd, &[0x13], 3);
                info!(%frame, seq = cmd.seq, "helmet light cmd → 0xFFE2");
                light_seq_written = Some(cmd.seq);
            }
        }
        thread::sleep(Duration::from_millis(500));
    }
}

/// Find Information sweep locating the value handle of the characteristic matching
/// `uuid_le`, plus the first CCCD (0x2902) after it (None if the char has no CCCD),
/// plus the light-control char 0xFFE2 (None on helmets without one).
fn discover_char(
    fd: c_int,
    uuid_le: &[u8; 16],
) -> std::io::Result<(u16, Option<u16>, Option<u16>)> {
    att_write(fd, &[0x02, 0xf7, 0x00])?; // request ATT_MTU = 247
    let _ = att_read_until(fd, &[0x03], 10);
    let mut value_handle: Option<u16> = None;
    let mut cccd: Option<u16> = None;
    let mut light_handle: Option<u16> = None;
    let mut start: u16 = 0x0001;
    loop {
        att_write(fd, &[0x04, (start & 0xff) as u8, (start >> 8) as u8, 0xff, 0xff])?;
        let pdu = att_read_until(fd, &[0x05, 0x01], 5)?;
        if pdu[0] == 0x01 {
            break;
        }
        let fmt = pdu[1];
        let step = if fmt == 1 { 4 } else { 18 };
        let data = &pdu[2..];
        let mut last = start;
        let mut i = 0;
        while i + step <= data.len() {
            let handle = u16::from_le_bytes([data[i], data[i + 1]]);
            let uuid = &data[i + 2..i + step];
            // Diagnostic GATT dump (debug — helmet firmware is generic BLE-UART).
            debug!(handle = format!("0x{handle:04x}"), uuid = format!("{uuid:02x?}"), "GATT attr");
            // Telemetry char = 16-bit 0xFFE1 (real helmet) or the 128-bit spec UUID.
            if (step == 18 && uuid == uuid_le) || (step == 4 && uuid == FFE1_UUID_LE) {
                value_handle = Some(handle);
            } else if step == 4 && uuid == FFE2_UUID_LE {
                light_handle = Some(handle); // turn-signal downlink char
            } else if step == 4 && uuid == CCCD_UUID_LE {
                if let (Some(vh), None) = (value_handle, cccd) {
                    if handle > vh {
                        cccd = Some(handle);
                    }
                }
            }
            last = handle;
            i += step;
        }
        if last >= 0xffff {
            break;
        }
        start = last + 1;
    }
    match value_handle {
        Some(vh) => Ok((vh, cccd, light_handle)),
        None => Err(std::io::Error::new(
            std::io::ErrorKind::NotFound,
            "helmet telemetry char UUID not found",
        )),
    }
}

/// Open the ATT socket, discover + subscribe, then pump notify frames until the
/// link drops. Returns Ok on a clean end (link closed / consumer gone).
fn connect_and_pump(
    dst: [u8; 6],
    tx: &UnboundedSender<HubEvent>,
    rescan_req: &RescanReq,
) -> std::io::Result<()> {
    let fd = open_att(dst, BDADDR_LE_PUBLIC)?;
    let _guard = FdGuard(fd);
    info!("glove L2CAP ATT connected");
    let cccd = discover_input_cccd(fd)?;
    info!(cccd = format!("0x{cccd:04x}"), "glove input CCCD found; enabling notify");
    att_write(fd, &[0x12, (cccd & 0xff) as u8, (cccd >> 8) as u8, 0x01, 0x00])?;
    let _ = att_read_until(fd, &[0x13], 4); // Write Response (best-effort)
    info!("glove notifications enabled — streaming frames");

    let mut buf = [0u8; 64];

    let mut frames: u64 = 0;
    loop {
        // Service a pending helmet rescan: drop the glove link so the outer loop
        // can free the radio and discover the (re-randomised) helmet by name. The
        // glove reconnects right after — a brief input blip, only while the helmet
        // is being recovered.
        if rescan_req.load(Ordering::Relaxed) {
            info!("glove yielding radio for cooperative helmet rescan");
            return Ok(());
        }
        let n = match att_read(fd, &mut buf, 4000) {
            Ok(0) => {
                warn!("glove link closed (EOF)");
                return Ok(());
            }
            Ok(n) => n,
            Err(e) if is_timeout(&e) => {
                warn!("glove read timeout — assuming link dead");
                return Ok(());
            }
            Err(e) => return Err(e),
        };
        // ATT Handle Value Notification: [0x1B, handle_lo, handle_hi, value..]
        if n >= 3 && buf[0] == 0x1b {
            frames += 1;
            if frames == 1 || frames % 256 == 0 {
                info!(frames, len = n - 3, "glove frame stream alive");
            }
            let frame = buf[3..n].to_vec();
            if tx
                .send(HubEvent::Frame {
                    kind: SourceKind::Glove(Hand::Left),
                    data: frame,
                })
                .is_err()
            {
                return Ok(()); // dispatch loop gone
            }
        }
    }
}

/// Sweep Find Information (0x04) over the whole handle range, locating the input
/// characteristic's value handle (128-bit UUID match) and the first CCCD (0x2902)
/// after it.
fn discover_input_cccd(fd: c_int) -> std::io::Result<u16> {
    // MTU exchange — the response can arrive several seconds late on this link,
    // so read until we actually see it (0x03), skipping stragglers, before the
    // sweep. Without a larger MTU the 40-byte input frames would be truncated.
    att_write(fd, &[0x02, 0xf7, 0x00])?; // request ATT_MTU = 247
    match att_read_until(fd, &[0x03], 10) {
        Ok(pdu) => debug!(len = pdu.len(), "MTU negotiated"),
        Err(e) => warn!(error = %e, "MTU exchange failed; continuing with default MTU"),
    }

    let mut value_handle: Option<u16> = None;
    let mut seen: u32 = 0;
    let mut start: u16 = 0x0001;
    loop {
        att_write(fd, &[0x04, (start & 0xff) as u8, (start >> 8) as u8, 0xff, 0xff])?;
        // Accept a Find Information Response (0x05) or an Error Response (0x01,
        // = Attribute Not Found → end of table); skip any late/notify stragglers.
        let pdu = att_read_until(fd, &[0x05, 0x01], 5)?;
        if pdu[0] == 0x01 {
            break;
        }
        let fmt = pdu[1];
        let step = if fmt == 1 { 4 } else { 18 };
        let data = &pdu[2..];
        let mut last = start;
        let mut i = 0;
        while i + step <= data.len() {
            let handle = u16::from_le_bytes([data[i], data[i + 1]]);
            let uuid = &data[i + 2..i + step];
            seen += 1;
            if step == 18 && uuid == GLOVE_INPUT_UUID_LE {
                value_handle = Some(handle);
            } else if step == 4 && uuid == CCCD_UUID_LE {
                if let Some(vh) = value_handle {
                    if handle > vh {
                        return Ok(handle);
                    }
                }
            }
            last = handle;
            i += step;
        }
        if last >= 0xffff {
            break;
        }
        start = last + 1;
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::NotFound,
        format!("glove input CCCD not found (saw {seen} attrs, value_handle={value_handle:?})"),
    ))
}

/// Read ATT PDUs until one whose opcode is in `ops` arrives, skipping stragglers
/// (a late MTU response, an early notification). Each read honours the socket's
/// SO_RCVTIMEO; `tries` bounds how many timeouts + skips we tolerate so a slow
/// or chatty link can't wedge discovery.
fn att_read_until(fd: c_int, ops: &[u8], tries: u32) -> std::io::Result<Vec<u8>> {
    let mut buf = [0u8; 512];
    let mut budget = tries;
    loop {
        match att_read(fd, &mut buf, 2000) {
            Ok(0) => {
                return Err(std::io::Error::new(
                    std::io::ErrorKind::UnexpectedEof,
                    "link closed",
                ))
            }
            Ok(n) if n >= 1 && ops.contains(&buf[0]) => return Ok(buf[..n].to_vec()),
            Ok(n) => {
                if n >= 1 {
                    debug!(got = format!("0x{:02x}", buf[0]), "skip unexpected ATT pdu");
                }
                if budget == 0 {
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::Other,
                        "too many unexpected ATT pdus",
                    ));
                }
                budget -= 1;
            }
            Err(e) if is_timeout(&e) => {
                if budget == 0 {
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::TimedOut,
                        "att_read_until timed out",
                    ));
                }
                budget -= 1;
            }
            Err(e) => return Err(e),
        }
    }
}

// ---- raw socket helpers ----------------------------------------------------

fn open_att(dst: [u8; 6], dst_type: u8) -> std::io::Result<c_int> {
    unsafe {
        let fd = libc::socket(AF_BLUETOOTH, libc::SOCK_SEQPACKET, BTPROTO_L2CAP);
        if fd < 0 {
            return Err(std::io::Error::last_os_error());
        }
        // No SMP on the glove → request the lowest security so we don't pair.
        let sec = [BT_SECURITY_LOW, 0u8];
        libc::setsockopt(
            fd,
            SOL_BLUETOOTH,
            BT_SECURITY,
            sec.as_ptr() as *const c_void,
            sec.len() as libc::socklen_t,
        );
        // Receive timeout so a dead link surfaces instead of blocking forever,
        // and so att_read_until's retry budget stays responsive.
        let tv = libc::timeval {
            tv_sec: 2,
            tv_usec: 0,
        };
        libc::setsockopt(
            fd,
            libc::SOL_SOCKET,
            libc::SO_RCVTIMEO,
            &tv as *const _ as *const c_void,
            std::mem::size_of::<libc::timeval>() as libc::socklen_t,
        );
        // Bind source to BDADDR_ANY on the ATT CID, LE-public (matches BlueZ).
        let src = SockAddrL2 {
            l2_family: AF_BLUETOOTH as u16,
            l2_psm: 0,
            l2_bdaddr: [0; 6],
            l2_cid: L2CAP_CID_ATT,
            l2_bdaddr_type: BDADDR_LE_PUBLIC,
        };
        if libc::bind(
            fd,
            &src as *const _ as *const libc::sockaddr,
            std::mem::size_of::<SockAddrL2>() as libc::socklen_t,
        ) < 0
        {
            let e = std::io::Error::last_os_error();
            libc::close(fd);
            return Err(e);
        }
        let dsa = SockAddrL2 {
            l2_family: AF_BLUETOOTH as u16,
            l2_psm: 0,
            l2_bdaddr: dst,
            l2_cid: L2CAP_CID_ATT,
            l2_bdaddr_type: dst_type,
        };
        if libc::connect(
            fd,
            &dsa as *const _ as *const libc::sockaddr,
            std::mem::size_of::<SockAddrL2>() as libc::socklen_t,
        ) < 0
        {
            let e = std::io::Error::last_os_error();
            libc::close(fd);
            return Err(e);
        }
        Ok(fd)
    }
}

fn att_write(fd: c_int, pdu: &[u8]) -> std::io::Result<()> {
    let n = unsafe { libc::write(fd, pdu.as_ptr() as *const c_void, pdu.len()) };
    if n < 0 {
        return Err(std::io::Error::last_os_error());
    }
    Ok(())
}

/// Wait up to `timeout_ms` for readability (via poll, like Python's select-based
/// timeout — more reliable than a blocking SO_RCVTIMEO read on this L2CAP
/// driver), then read one PDU. Returns EAGAIN on timeout, Ok(0) on hangup.
fn att_read(fd: c_int, buf: &mut [u8], timeout_ms: i32) -> std::io::Result<usize> {
    let mut pfd = libc::pollfd {
        fd,
        events: libc::POLLIN,
        revents: 0,
    };
    let r = unsafe { libc::poll(&mut pfd, 1, timeout_ms) };
    if r < 0 {
        return Err(std::io::Error::last_os_error());
    }
    if r == 0 {
        return Err(std::io::Error::from_raw_os_error(libc::EAGAIN));
    }
    if pfd.revents & (libc::POLLHUP | libc::POLLERR | libc::POLLNVAL) != 0
        && pfd.revents & libc::POLLIN == 0
    {
        return Ok(0); // peer gone, nothing left to read
    }
    let n = unsafe { libc::read(fd, buf.as_mut_ptr() as *mut c_void, buf.len()) };
    if n < 0 {
        return Err(std::io::Error::last_os_error());
    }
    Ok(n as usize)
}

fn is_timeout(e: &std::io::Error) -> bool {
    matches!(e.raw_os_error(), Some(libc::EAGAIN) | Some(libc::EWOULDBLOCK))
}

/// Closes the fd on scope exit (covers all early returns in connect_and_pump).
struct FdGuard(c_int);
impl Drop for FdGuard {
    fn drop(&mut self) {
        unsafe {
            libc::close(self.0);
        }
    }
}

// ---- controller preparation ------------------------------------------------

/// Take the radio away from bluetoothd/ar-mode-switcher and make it a clean
/// central. Idempotent; safe to call repeatedly.
fn setup_controller() {
    info!("controller: claiming hci0 as central (stop bluetoothd, advertising off)");
    run("systemctl", &["stop", "ar-mode-switcher"]);
    run("systemctl", &["stop", "bluetooth"]);
    run("hciconfig", &["hci0", "down"]);
    run("hciconfig", &["hci0", "up"]);
    ensure_central();
    // The controller needs a moment after the power-cycle before LE connects
    // behave; without it the first ATT exchange stalls (observed: MTU response
    // lagging >10s). Matches the proven manual recipe's settle.
    thread::sleep(Duration::from_millis(1500));
}

/// The `btmgmt` sequence that clears `HCI_ADVERTISING` and leaves the controller
/// LE-enabled and connectable-off — the state in which L2CAP central connects
/// succeed on this chip.
fn ensure_central() {
    run("btmgmt", &["-i", "hci0", "power", "off"]);
    run("btmgmt", &["-i", "hci0", "le", "on"]);
    run("btmgmt", &["-i", "hci0", "connectable", "off"]);
    run("btmgmt", &["-i", "hci0", "advertising", "off"]);
    run("btmgmt", &["-i", "hci0", "power", "on"]);
}

fn run(cmd: &str, args: &[&str]) {
    let _ = std::process::Command::new(cmd)
        .args(args)
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status();
}
