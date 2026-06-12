# -*- coding: utf-8 -*-
"""Follow-up probe on COM89: REPL liveness re-check + iBeacon API probe."""
import sys
import time

import serial

PAYLOAD = b"""
import ble, utime
def cb(a):
    print('[EV]', a[0], a[1])
print('[U0] status:', ble.getStatus())
print('[U1] serverInit:', ble.serverInit(cb))
print('[U1] gattStart:', ble.gattStart())
utime.sleep(2)
try:
    print('[U2] readIbeaconCfg():', ble.readIbeaconCfg())
except Exception as e:
    print('[U2] readIbeaconCfg EXC:', repr(e))
try:
    print('[U2] setIbeaconData():', ble.setIbeaconData())
except Exception as e:
    print('[U2] setIbeaconData EXC:', repr(e))
print('[U3] gattStop:', ble.gattStop())
utime.sleep(2)
print('[U3] serverRelease:', ble.serverRelease())
print('[MARK] FOLLOWUP_DONE')
"""

ser = serial.Serial('COM89', 115200, timeout=0.2)
ser.reset_input_buffer()
ser.write(b'\x03')
time.sleep(0.3)
ser.write(b'\r\n')
time.sleep(1.0)
buf = ser.read(ser.in_waiting or 1)
sys.stdout.write('[HOST] liveness: %r\n' % buf[-100:])
if b'>>>' not in buf:
    print('[HOST][DEAD] REPL not responding (one-shot burned). Replug needed for further tests.')
    ser.close()
    sys.exit(2)

ser.write(b'\x05')
time.sleep(0.5)
ser.read(ser.in_waiting or 1)
p = PAYLOAD.replace(b'\r\n', b'\n')
for i in range(0, len(p), 128):
    ser.write(p[i:i + 128])
    time.sleep(0.02)
    if ser.in_waiting:
        ser.read(ser.in_waiting)
ser.write(b'\x04')

t0 = time.time()
out = b''
while time.time() - t0 < 30:
    n = ser.in_waiting
    if n:
        out += ser.read(n)
        if b'FOLLOWUP_DONE' in out:
            break
    else:
        time.sleep(0.05)
ser.close()
sys.stdout.buffer.write(out.replace(b'\r', b''))
print('\n[HOST] followup finished')
