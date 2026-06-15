//! `KeySink` — a virtual keyboard on `/dev/uinput`, driven by `keymap::Action`.
//!
//! Implemented with raw `libc` `open`/`ioctl`/`write` (no third-party `evdev`
//! crate) so the arm64 native build stays dependency-light. We register EV_KEY
//! with the five keys the smart_home FocusScope consumes and, per `send`, emit a
//! key down + EV_SYN + key up + EV_SYN — a complete keystroke the kernel routes
//! through the input subsystem → X11 → the focused smart_home window.
//!
//! Opening `/dev/uinput` requires root (the daemon runs as root via systemd; the
//! sim is launched with `sudo`).

use std::ffi::CString;
use std::io;
use std::mem::size_of;

use crate::keymap::Action;

// ---- evdev event types / key codes (uapi/linux/input-event-codes.h) ----
const EV_SYN: u16 = 0x00;
const EV_KEY: u16 = 0x01;
const SYN_REPORT: u16 = 0x00;

const KEY_ESC: u16 = 1;
const KEY_ENTER: u16 = 28;
const KEY_SPACE: u16 = 57;
const KEY_LEFT: u16 = 105;
const KEY_RIGHT: u16 = 106;

const BUS_USB: u16 = 0x03;

// ---- uinput ioctl numbers (uapi/linux/uinput.h, asm-generic _IOC layout) ----
// UINPUT_IOCTL_BASE == 'U'. _IOW(type,nr,size) / _IO(type,nr).
const fn iow(nr: u64, size: u64) -> u64 {
    (1u64 << 30) | (size << 16) | ((b'U' as u64) << 8) | nr
}
const fn io(nr: u64) -> u64 {
    ((b'U' as u64) << 8) | nr
}
const UI_SET_EVBIT: u64 = iow(100, size_of::<libc::c_int>() as u64);
const UI_SET_KEYBIT: u64 = iow(101, size_of::<libc::c_int>() as u64);
const UI_DEV_SETUP: u64 = iow(3, size_of::<UinputSetup>() as u64);
const UI_DEV_CREATE: u64 = io(1);
const UI_DEV_DESTROY: u64 = io(2);

#[repr(C)]
#[derive(Clone, Copy)]
struct InputId {
    bustype: u16,
    vendor: u16,
    product: u16,
    version: u16,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct UinputSetup {
    id: InputId,
    name: [u8; 80],
    ff_effects_max: u32,
}

/// Mirrors `struct input_event` on 64-bit Linux: 16-byte timeval + type/code/value.
#[repr(C)]
struct UinputEvent {
    tv_sec: i64,
    tv_usec: i64,
    type_: u16,
    code: u16,
    value: i32,
}

/// A registered uinput virtual keyboard. Closed + destroyed on drop.
pub struct KeySink {
    fd: libc::c_int,
}

impl KeySink {
    /// Open `/dev/uinput`, register the five ring keys, and create the device.
    /// Returns the OS error (e.g. EACCES when not root) on any failure.
    pub fn new() -> io::Result<Self> {
        let path = CString::new("/dev/uinput").expect("static path");
        let fd = unsafe { libc::open(path.as_ptr(), libc::O_WRONLY | libc::O_NONBLOCK) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        let sink = KeySink { fd };

        sink.ioctl_set(UI_SET_EVBIT, EV_SYN as libc::c_ulong)?;
        sink.ioctl_set(UI_SET_EVBIT, EV_KEY as libc::c_ulong)?;
        for key in [KEY_LEFT, KEY_RIGHT, KEY_ENTER, KEY_SPACE, KEY_ESC] {
            sink.ioctl_set(UI_SET_KEYBIT, key as libc::c_ulong)?;
        }

        let mut setup: UinputSetup = unsafe { std::mem::zeroed() };
        setup.id.bustype = BUS_USB;
        setup.id.vendor = 0x1209;
        setup.id.product = 0xA7E0;
        setup.id.version = 1;
        let name = b"ar-ble-hub glove";
        setup.name[..name.len()].copy_from_slice(name);

        let rc = unsafe {
            libc::ioctl(
                sink.fd,
                UI_DEV_SETUP as libc::c_ulong,
                &setup as *const UinputSetup,
            )
        };
        if rc < 0 {
            return Err(io::Error::last_os_error());
        }
        let rc = unsafe { libc::ioctl(sink.fd, UI_DEV_CREATE as libc::c_ulong) };
        if rc < 0 {
            return Err(io::Error::last_os_error());
        }
        // Give udev a moment to materialise the device node before we write.
        std::thread::sleep(std::time::Duration::from_millis(200));
        Ok(sink)
    }

    fn ioctl_set(&self, req: u64, arg: libc::c_ulong) -> io::Result<()> {
        let rc = unsafe { libc::ioctl(self.fd, req as libc::c_ulong, arg) };
        if rc < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    fn write_event(&self, type_: u16, code: u16, value: i32) -> io::Result<()> {
        let ev = UinputEvent {
            tv_sec: 0,
            tv_usec: 0,
            type_,
            code,
            value,
        };
        let n = unsafe {
            libc::write(
                self.fd,
                &ev as *const UinputEvent as *const libc::c_void,
                size_of::<UinputEvent>(),
            )
        };
        if n != size_of::<UinputEvent>() as isize {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }

    /// Emit a full keystroke (down + sync + up + sync) for one action.
    pub fn send(&mut self, action: Action) -> io::Result<()> {
        let code = match action {
            Action::Left => KEY_LEFT,
            Action::Right => KEY_RIGHT,
            Action::Select => KEY_ENTER,
            Action::Summon => KEY_SPACE,
            Action::Back => KEY_ESC,
            Action::None => return Ok(()),
        };
        self.write_event(EV_KEY, code, 1)?;
        self.write_event(EV_SYN, SYN_REPORT, 0)?;
        self.write_event(EV_KEY, code, 0)?;
        self.write_event(EV_SYN, SYN_REPORT, 0)?;
        Ok(())
    }
}

impl Drop for KeySink {
    fn drop(&mut self) {
        unsafe {
            libc::ioctl(self.fd, UI_DEV_DESTROY as libc::c_ulong);
            libc::close(self.fd);
        }
    }
}
