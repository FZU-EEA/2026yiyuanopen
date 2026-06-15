//! Minimal glove input-frame parser — just the fields calibration needs (raw
//! per-finger flex + raw accel). Envelope/offsets match ar-ble-hub's glove.rs
//! and ar-network-spec/21-ble-glove-protocol.md §3 (little-endian).
//!
//!   SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)

const SOF: u8 = 0xAB;
const EOF: u8 = 0x5A;
const BASE_PAYLOAD_LEN: usize = 24;

/// CRC-8/SMBUS: poly 0x07, init 0x00, no reflection, no final xor.
fn crc8(data: &[u8]) -> u8 {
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

/// The two raw vectors calibration samples.
#[derive(Debug, Clone, Copy)]
pub struct Frame {
    /// thumb..pinky raw flex (uncalibrated; the firmware ships raw, A7Z solves).
    pub bend: [u16; 5],
    /// raw accelerometer x,y,z in mg (raw-IMU variant; zero on the 24-byte base).
    pub accel: [i16; 3],
}

impl Frame {
    /// Validate the envelope and parse the base payload; `None` on any framing
    /// failure (bad SOF/LEN/CRC/EOF or short buffer).
    pub fn parse(buf: &[u8]) -> Option<Frame> {
        if buf.len() < 4 || buf[0] != SOF {
            return None;
        }
        let len = buf[1] as usize;
        if len < BASE_PAYLOAD_LEN || buf.len() < 2 + len + 2 {
            return None;
        }
        let crc = buf[2 + len];
        let eof = buf[2 + len + 1];
        if eof != EOF || crc8(&buf[1..2 + len]) != crc {
            return None;
        }
        let p = &buf[2..2 + len];
        let u16le = |o: usize| u16::from_le_bytes([p[o], p[o + 1]]);
        let i16le = |o: usize| i16::from_le_bytes([p[o], p[o + 1]]);
        let imu6 = len >= 36;
        Some(Frame {
            bend: [u16le(4), u16le(6), u16le(8), u16le(10), u16le(12)],
            accel: if imu6 {
                [i16le(24), i16le(26), i16le(28)]
            } else {
                [0; 3]
            },
        })
    }
}
