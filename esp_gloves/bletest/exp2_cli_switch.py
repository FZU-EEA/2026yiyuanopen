# -*- coding: utf-8 -*-
"""EXP2 step1: send ble_switch_mode on COM88 CLI and observe."""
import serial, time, sys

mode = sys.argv[1] if len(sys.argv) > 1 else 'ecr_ble_cmd'

def drain(ser, t=2.0):
    end = time.time() + t
    buf = b""
    while time.time() < end:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
            end = time.time() + 0.6
        else:
            time.sleep(0.05)
    return buf

ser = serial.Serial('COM88', 115200, timeout=0.2)
ser.reset_input_buffer()
cmd = ('ble_switch_mode %s\r\n' % mode).encode()
ser.write(cmd)
out = drain(ser, 3.0)
print('=== send %r ===' % cmd)
sys.stdout.buffer.write(out.replace(b'\r', b''))
ser.close()
print('\n[done]')
