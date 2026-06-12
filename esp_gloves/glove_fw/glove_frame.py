# -*- coding: UTF-8 -*-
# glove_frame.py - ar-network-spec 21/22 frame builder for FCM360W (QuecPython v1.12)
# Frame: SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A), little-endian payload.
# FCM360W always sends the 36-byte raw-IMU variant (quat = identity placeholder,
# fusion runs on the A7Z side). Wire encoding over the CLI bridge is lowercase hex.

import ustruct
import ubinascii

PROTO_VER = 0x1

# gesture enum (spec 21 section 3.1)
GESTURE_NONE = 0
GESTURE_OPEN = 1
GESTURE_FIST = 2
GESTURE_POINT = 3
GESTURE_PINCH = 4
GESTURE_UNKNOWN = 255

# flags bits (spec 21 section 3.2)
FLAG_IMU_OK = 0x01
FLAG_CALIBRATED = 0x02
FLAG_CHARGING = 0x04
FLAG_LOW_BATT = 0x08
FLAG_GESTURE_STABLE = 0x10
FLAG_BUTTON = 0x20

# control commands (spec 21 section 7)
CMD_HAPTIC = 0x01
CMD_CALIB_BEND_START = 0x02
CMD_CALIB_CAPTURE_OPEN = 0x03
CMD_CALIB_CAPTURE_FIST = 0x04
CMD_ZERO_IMU = 0x05
CMD_SET_RATE = 0x06
CMD_SET_RAW_IMU = 0x07
CMD_SLEEP = 0x08
CMD_WAKE = 0x09


def crc8(data):
    # CRC-8/SMBUS: poly 0x07, init 0x00, MSB-first (spec 21 section 3.0)
    c = 0
    for x in data:
        c ^= x
        for _ in range(8):
            if c & 0x80:
                c = ((c << 1) ^ 0x07) & 0xFF
            else:
                c = (c << 1) & 0xFF
    return c


def _envelope(payload):
    body = bytes([len(payload)]) + payload
    return b'\xab' + body + bytes([crc8(body), 0x5a])


def build_input(hand, seq, gesture, flags, bend, acc, gyr, aux):
    """36-byte raw-IMU payload -> 40-byte framed -> 80-char hex bytes.

    hand: 0=L 1=R; bend: 5x int 0..1000; acc: 3x int mg; gyr: 3x int 0.01deg/s;
    aux: int (peak |a| mg). Returns hex-encoded frame (bytes, len 80).
    """
    hdr = (PROTO_VER << 4) | (hand & 0x01)
    payload = ustruct.pack('<BBBB5H4hh6h',
                           hdr, seq & 0xFF, gesture & 0xFF, flags & 0xFF,
                           bend[0], bend[1], bend[2], bend[3], bend[4],
                           32767, 0, 0, 0,          # quat identity placeholder
                           aux,
                           acc[0], acc[1], acc[2],
                           gyr[0], gyr[1], gyr[2])
    return ubinascii.hexlify(_envelope(payload))


def build_status(batt_pct, flags, temp_c, fw_ver, uptime_s, rate_hz, hand):
    """8-byte status payload (spec 21 section 4) -> 16-char hex bytes (no envelope:
    status goes into a readable characteristic value, length is fixed)."""
    payload = ustruct.pack('<BBbBHBB',
                           batt_pct & 0xFF, flags & 0xFF, temp_c, fw_ver & 0xFF,
                           uptime_s & 0xFFFF, rate_hz & 0xFF, hand & 0x01)
    return ubinascii.hexlify(payload)


def parse_control(hex_bytes):
    """Decode a control write (hex ASCII from the CLI event line).
    Returns (cmd, args_bytes) or (None, None) on garbage."""
    try:
        raw = ubinascii.unhexlify(hex_bytes)
    except Exception:
        return None, None
    if len(raw) < 1:
        return None, None
    return raw[0], raw[1:]
