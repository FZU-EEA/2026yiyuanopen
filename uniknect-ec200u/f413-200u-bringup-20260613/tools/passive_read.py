# -*- coding: utf-8 -*-
"""Passively read COM40 console (NO reset) to confirm current board/BLE state."""
import serial, time, sys

PORT = 'COM40'
BAUD = 115200
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 8

s = serial.Serial(PORT, BAUD, timeout=0.3)
s.reset_input_buffer()
t0 = time.time()
pending = b''
try:
    while time.time() - t0 < DURATION:
        d = s.read(512)
        if not d:
            continue
        pending += d
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            try:
                txt = line.rstrip(b'\r').decode('utf-8', 'replace')
            except Exception:
                txt = repr(line)
            print('[%6.2f] %s' % (time.time() - t0, txt), flush=True)
finally:
    s.close()
print('--- passive read done ---', flush=True)
