//! Raw L2CAP ATT glove reader — the same bluetoothd-free central path proven in
//! ar-ble-hub/src/l2cap.rs, trimmed to feed parsed `glove::Frame`s to the
//! calibration UI over a channel. See that file for the full why (extended
//! create-connection, advertising-off, poll-based reads).

use std::os::raw::{c_int, c_void};
use std::sync::mpsc::Sender;
use std::thread;
use std::time::Duration;

use tracing::{debug, error, info, warn};

use crate::glove::Frame;

const AF_BLUETOOTH: c_int = 31;
const BTPROTO_L2CAP: c_int = 0;
const SOL_BLUETOOTH: c_int = 274;
const BT_SECURITY: c_int = 4;
const BT_SECURITY_LOW: u8 = 1;
const L2CAP_CID_ATT: u16 = 4;
const BDADDR_LE_PUBLIC: u8 = 1;

const DEFAULT_GLOVE_ADDR: &str = "00:9C:17:26:50:D0";

/// input char 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002 in ATT wire (LE) order.
const GLOVE_INPUT_UUID_LE: [u8; 16] = [
    0x02, 0x00, 0x3a, 0x5b, 0x6f, 0x9d, 0x10, 0x9a, 0x3e, 0x4c, 0x21, 0x9b, 0x00, 0x7a, 0x8e, 0x5c,
];
const CCCD_UUID_LE: [u8; 2] = [0x02, 0x29];

#[repr(C)]
struct SockAddrL2 {
    l2_family: u16,
    l2_psm: u16,
    l2_bdaddr: [u8; 6],
    l2_cid: u16,
    l2_bdaddr_type: u8,
}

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

/// Forever: prepare the controller, hold the glove link, reconnect on drop,
/// forwarding each parsed frame to `tx`. Runs on a dedicated blocking thread.
pub fn run_glove_reader(tx: Sender<Frame>) {
    let addr_str = std::env::var("AR_GLOVE_ADDR").unwrap_or_else(|_| DEFAULT_GLOVE_ADDR.to_string());
    let dst = match parse_addr_le(&addr_str) {
        Some(d) => d,
        None => {
            error!(addr = %addr_str, "AR_GLOVE_ADDR is not a valid BD address");
            return;
        }
    };
    info!(glove = %addr_str, "calib glove reader: raw L2CAP ATT");
    setup_controller();
    let mut fails = 0u32;
    loop {
        match connect_and_pump(dst, &tx) {
            Ok(()) => {
                fails = 0;
                info!("glove link ended; reconnecting");
            }
            Err(e) => {
                fails += 1;
                warn!(error = %e, "glove link error; reconnecting");
            }
        }
        if fails > 0 && fails % 5 == 0 {
            ensure_central();
        }
        thread::sleep(Duration::from_secs(1));
    }
}

fn connect_and_pump(dst: [u8; 6], tx: &Sender<Frame>) -> std::io::Result<()> {
    let fd = open_att(dst, BDADDR_LE_PUBLIC)?;
    let _guard = FdGuard(fd);
    info!("glove L2CAP ATT connected");
    let cccd = discover_input_cccd(fd)?;
    att_write(fd, &[0x12, (cccd & 0xff) as u8, (cccd >> 8) as u8, 0x01, 0x00])?;
    let _ = att_read_until(fd, &[0x13], 4);
    info!("glove notifications enabled — streaming frames");

    let mut buf = [0u8; 64];
    loop {
        let n = match att_read(fd, &mut buf, 4000) {
            Ok(0) => return Ok(()),
            Ok(n) => n,
            Err(e) if is_timeout(&e) => return Ok(()),
            Err(e) => return Err(e),
        };
        if n >= 3 && buf[0] == 0x1b {
            if let Some(frame) = Frame::parse(&buf[3..n]) {
                if tx.send(frame).is_err() {
                    return Ok(()); // UI gone
                }
            }
        }
    }
}

fn discover_input_cccd(fd: c_int) -> std::io::Result<u16> {
    att_write(fd, &[0x02, 0xf7, 0x00])?; // ATT_MTU = 247
    let _ = att_read_until(fd, &[0x03], 10);

    let mut value_handle: Option<u16> = None;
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
        "glove input CCCD not found",
    ))
}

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
                    return Err(std::io::Error::new(std::io::ErrorKind::Other, "too many pdus"));
                }
                budget -= 1;
            }
            Err(e) if is_timeout(&e) => {
                if budget == 0 {
                    return Err(std::io::Error::new(std::io::ErrorKind::TimedOut, "timed out"));
                }
                budget -= 1;
            }
            Err(e) => return Err(e),
        }
    }
}

fn open_att(dst: [u8; 6], dst_type: u8) -> std::io::Result<c_int> {
    unsafe {
        let fd = libc::socket(AF_BLUETOOTH, libc::SOCK_SEQPACKET, BTPROTO_L2CAP);
        if fd < 0 {
            return Err(std::io::Error::last_os_error());
        }
        let sec = [BT_SECURITY_LOW, 0u8];
        libc::setsockopt(
            fd,
            SOL_BLUETOOTH,
            BT_SECURITY,
            sec.as_ptr() as *const c_void,
            sec.len() as libc::socklen_t,
        );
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

/// poll() then read — a blocking SO_RCVTIMEO read does not wake on data on this
/// L2CAP driver (see ar-ble-hub/src/l2cap.rs). Returns EAGAIN on timeout, Ok(0)
/// on hangup.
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
        return Ok(0);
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

struct FdGuard(c_int);
impl Drop for FdGuard {
    fn drop(&mut self) {
        unsafe {
            libc::close(self.0);
        }
    }
}

/// Claim hci0 as a central: stop the hub + bluetoothd + mode switcher, then
/// btmgmt the radio central-only. Idempotent.
fn setup_controller() {
    info!("controller: claiming hci0 as central for calibration");
    run("systemctl", &["stop", "ar-glove"]);
    run("systemctl", &["stop", "ar-mode-switcher"]);
    run("systemctl", &["stop", "bluetooth"]);
    run("hciconfig", &["hci0", "down"]);
    run("hciconfig", &["hci0", "up"]);
    ensure_central();
    thread::sleep(Duration::from_millis(1500));
}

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
