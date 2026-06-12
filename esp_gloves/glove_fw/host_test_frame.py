# -*- coding: utf-8 -*-
"""Host-side test for glove_frame.py: build a frame like the device would,
then decode it exactly like the A7Z consumer (hex -> envelope -> fields)."""
import binascii
import struct
import sys

sys.modules['ustruct'] = struct
sys.modules['ubinascii'] = binascii

import glove_frame as gf  # noqa: E402

hexed = gf.build_input(hand=0, seq=42, gesture=gf.GESTURE_PINCH,
                       flags=gf.FLAG_IMU_OK | gf.FLAG_GESTURE_STABLE,
                       bend=[100, 200, 300, 400, 500],
                       acc=(12, -34, 1000), gyr=(-100, 200, -300), aux=77)
assert len(hexed) == 80, 'hex length %d != 80' % len(hexed)

raw = binascii.unhexlify(hexed)
assert len(raw) == 40
assert raw[0] == 0xAB and raw[-1] == 0x5A, 'SOF/EOF wrong'
length = raw[1]
assert length == 36, 'LEN=%d' % length
payload = raw[2:2 + length]
crc = raw[2 + length]
assert gf.crc8(raw[1:2 + length]) == crc, 'CRC mismatch'

(hdr, seq, gesture, flags, b0, b1, b2, b3, b4,
 qw, qx, qy, qz, aux, ax, ay, az, gx, gy, gz) = struct.unpack('<BBBB5H4hh6h', payload)
assert hdr == 0x10, 'hdr=0x%02x' % hdr               # ver1, hand L
assert seq == 42 and gesture == 4
assert (b0, b1, b2, b3, b4) == (100, 200, 300, 400, 500)
assert (qw, qx, qy, qz) == (32767, 0, 0, 0)
assert (ax, ay, az) == (12, -34, 1000)
assert (gx, gy, gz) == (-100, 200, -300)
assert aux == 77

st = gf.build_status(95, gf.FLAG_IMU_OK, 26, 1, 3600, 25, 0)
assert len(st) == 16
batt, fl, temp, fw, up, rate, hand = struct.unpack('<BBbBHBB', binascii.unhexlify(st))
assert (batt, fl, temp, fw, up, rate, hand) == (95, 1, 26, 1, 3600, 25, 0)

cmd, args = gf.parse_control(b'0640')
assert cmd == gf.CMD_SET_RATE and args == b'\x40'

print('input frame  :', hexed.decode())
print('status frame :', st.decode())
print('ALL FRAME TESTS PASSED')
