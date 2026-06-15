//! Glove input frame: transport envelope + 24-byte payload parser.
//! Wire layout is `ar-network-spec/21-ble-glove-protocol.md` §3 (little-endian).
//!
//! Envelope (mixed-fleet robustness — reject foreign/garbled notifications and
//! give a resync anchor):
//!
//! ```text
//!   SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)
//! ```
//!
//! * `LEN`  = payload length (24 base, 36 raw-IMU variant).
//! * `CRC8` = CRC-8/SMBUS (poly 0x07, init 0x00, MSB-first) over `LEN || payload`.
//! * Any notification that fails SOF / LEN / CRC / EOF is dropped — never
//!   allowed to mutate state. At the GATT layer each PDU is already link-CRC'd,
//!   so this purely guards firmware bugs, MTU/reassembly errors, and a foreign
//!   device's frame being misrouted onto our characteristic.

use crate::input::InputEvent;
use crate::registry::Hand;

const SOF: u8 = 0xAB;
const EOF: u8 = 0x5A;
/// Minimum payload (the §3 base frame). The raw-IMU variant (36) is accepted
/// too; we only decode the base fields, which share the same offsets.
const BASE_PAYLOAD_LEN: usize = 24;

/// CRC-8/SMBUS: poly 0x07, init 0x00, no reflection, no final xor.
pub fn crc8(data: &[u8]) -> u8 {
    let mut crc = 0u8;
    for &byte in data {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 {
                (crc << 1) ^ 0x07
            } else {
                crc << 1
            };
        }
    }
    crc
}

/// On-glove discrete gesture (payload byte 2).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Gesture {
    None,
    Open,
    Fist,
    Point,
    Pinch,
    Victory,
    ThumbsUp,
    Ok,
    Grab,
    Release,
    Tap,
    Unknown(u8),
}

impl Gesture {
    fn from_u8(v: u8) -> Self {
        match v {
            0 => Self::None,
            1 => Self::Open,
            2 => Self::Fist,
            3 => Self::Point,
            4 => Self::Pinch,
            5 => Self::Victory,
            6 => Self::ThumbsUp,
            7 => Self::Ok,
            8 => Self::Grab,
            9 => Self::Release,
            10 => Self::Tap,
            other => Self::Unknown(other),
        }
    }
}

/// Decoded glove input frame (the 24-byte base payload).
#[derive(Debug, Clone, Copy)]
pub struct Frame {
    pub version: u8,
    pub hand_bit: u8,
    pub seq: u8,
    pub gesture: Gesture,
    pub flags: u8,
    /// thumb, index, middle, ring, pinky — calibrated 0..1000.
    pub bend: [u16; 5],
    /// w, x, y, z — unit quaternion, q15. Firmware ships identity (32767,0,0,0):
    /// the A7Z fuses orientation from `accel`/`gyro` itself (see roll.rs).
    pub quat: [i16; 4],
    /// peak linear-accel magnitude (mg) since last frame, for tap detect.
    pub aux: i16,
    /// raw accelerometer x,y,z in mg (raw-IMU variant, payload offset 24). Zero
    /// on the 24-byte base frame.
    pub accel: [i16; 3],
    /// raw gyro x,y,z in 0.01 deg/s (raw-IMU variant, payload offset 30). Zero
    /// on the 24-byte base frame.
    pub gyro: [i16; 3],
}

impl Frame {
    /// Validate the envelope and parse the base payload. Returns `None` on any
    /// framing failure (bad SOF/LEN/CRC/EOF or short buffer) — the caller drops
    /// the notification rather than acting on unvalidated bytes.
    pub fn parse(buf: &[u8]) -> Option<Frame> {
        // SOF | LEN | payload[LEN] | CRC | EOF
        if buf.len() < 4 || buf[0] != SOF {
            return None;
        }
        let len = buf[1] as usize;
        if len < BASE_PAYLOAD_LEN {
            return None;
        }
        let total = 2 + len + 2;
        if buf.len() < total {
            return None;
        }
        let payload = &buf[2..2 + len];
        let crc = buf[2 + len];
        let eof = buf[2 + len + 1];
        if eof != EOF || crc8(&buf[1..2 + len]) != crc {
            return None;
        }

        let p = payload;
        let u16le = |o: usize| u16::from_le_bytes([p[o], p[o + 1]]);
        let i16le = |o: usize| i16::from_le_bytes([p[o], p[o + 1]]);
        // Raw-IMU variant (LEN>=36) carries accel (off 24) + gyro (off 30).
        let imu6 = len >= 36;
        Some(Frame {
            version: p[0] >> 4,
            hand_bit: p[0] & 0x01,
            seq: p[1],
            gesture: Gesture::from_u8(p[2]),
            flags: p[3],
            bend: [u16le(4), u16le(6), u16le(8), u16le(10), u16le(12)],
            quat: [i16le(14), i16le(16), i16le(18), i16le(20)],
            aux: i16le(22),
            accel: if imu6 { [i16le(24), i16le(26), i16le(28)] } else { [0; 3] },
            gyro: if imu6 { [i16le(30), i16le(32), i16le(34)] } else { [0; 3] },
        })
    }

    /// `flags` bit 1 — per-finger bend calibration is valid.
    pub fn calibrated(&self) -> bool {
        self.flags & 0b0000_0010 != 0
    }

    /// Map this frame to zero or more input events (skeleton heuristic — a
    /// real sink would track edges/state per hand).
    ///
    /// Superseded by `keymap::KeyMap` for the ring bridge (C1); retained for the
    /// pointer-style helmet/HUD path and its offset tests.
    #[allow(dead_code)]
    pub fn to_input(&self, hand: Hand) -> Vec<InputEvent> {
        let mut out = Vec::new();
        out.push(InputEvent::PointerHint {
            hand,
            qx: self.quat[1],
            qy: self.quat[2],
        });
        match self.gesture {
            Gesture::Pinch | Gesture::Tap => out.push(InputEvent::Click { hand }),
            Gesture::Grab => out.push(InputEvent::DragStart { hand }),
            Gesture::Release => out.push(InputEvent::DragEnd { hand }),
            _ => {}
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Wrap a payload in the SOF/LEN/CRC/EOF envelope (mirrors firmware).
    fn envelope(payload: &[u8]) -> Vec<u8> {
        let mut v = vec![SOF, payload.len() as u8];
        v.extend_from_slice(payload);
        let crc = crc8(&v[1..]); // CRC over LEN || payload
        v.push(crc);
        v.push(EOF);
        v
    }

    fn sample_payload() -> Vec<u8> {
        // ver=1 hand=R(1), seq=7, gesture=PINCH(4), flags=0b0011
        let mut p = vec![0u8; 24];
        p[0] = (0x1 << 4) | 0x01;
        p[1] = 7;
        p[2] = 4;
        p[3] = 0b0000_0011;
        p[4..6].copy_from_slice(&1000u16.to_le_bytes()); // thumb fully flexed
        p[14..16].copy_from_slice(&32767i16.to_le_bytes()); // quat_w ~ 1.0
        p
    }

    #[test]
    fn parses_valid_envelope_offsets_per_spec() {
        let f = Frame::parse(&envelope(&sample_payload())).expect("valid frame parses");
        assert_eq!(f.version, 1);
        assert_eq!(f.hand_bit, 1);
        assert_eq!(f.seq, 7);
        assert_eq!(f.gesture, Gesture::Pinch);
        assert!(f.calibrated());
        assert_eq!(f.bend[0], 1000);
        assert_eq!(f.quat[0], 32767);
    }

    /// 36-byte raw-IMU payload: base 24 + accel(24..29) + gyro(30..35).
    fn sample_payload_imu() -> Vec<u8> {
        let mut p = sample_payload();
        p.resize(36, 0);
        p[24..26].copy_from_slice(&100i16.to_le_bytes());
        p[26..28].copy_from_slice(&(-200i16).to_le_bytes());
        p[28..30].copy_from_slice(&1000i16.to_le_bytes());
        p[30..32].copy_from_slice(&5i16.to_le_bytes());
        p[32..34].copy_from_slice(&(-6i16).to_le_bytes());
        p[34..36].copy_from_slice(&7i16.to_le_bytes());
        p
    }

    #[test]
    fn parses_raw_imu_variant() {
        let f = Frame::parse(&envelope(&sample_payload_imu())).expect("imu frame parses");
        assert_eq!(f.accel, [100, -200, 1000]);
        assert_eq!(f.gyro, [5, -6, 7]);
        assert_eq!(f.bend[0], 1000); // base fields still correct alongside IMU
    }

    #[test]
    fn base_24b_frame_has_zero_imu() {
        let f = Frame::parse(&envelope(&sample_payload())).expect("base parses");
        assert_eq!(f.accel, [0, 0, 0]);
        assert_eq!(f.gyro, [0, 0, 0]);
    }

    #[test]
    fn rejects_bad_crc() {
        let mut frame = envelope(&sample_payload());
        let crc_idx = frame.len() - 2;
        frame[crc_idx] ^= 0xFF; // corrupt CRC
        assert!(Frame::parse(&frame).is_none());
    }

    #[test]
    fn rejects_bad_sof_and_eof_and_short() {
        let good = envelope(&sample_payload());

        let mut bad_sof = good.clone();
        bad_sof[0] = 0x00;
        assert!(Frame::parse(&bad_sof).is_none());

        let mut bad_eof = good.clone();
        let eof_idx = bad_eof.len() - 1;
        bad_eof[eof_idx] = 0x00;
        assert!(Frame::parse(&bad_eof).is_none());

        assert!(Frame::parse(&good[..good.len() - 1]).is_none()); // truncated
    }

    #[test]
    fn rejects_payload_corruption_via_crc() {
        let mut frame = envelope(&sample_payload());
        frame[2] ^= 0x01; // flip a payload bit → CRC no longer matches
        assert!(Frame::parse(&frame).is_none());
    }
}
