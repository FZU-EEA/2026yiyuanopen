# -*- coding: utf-8 -*-
"""Generic runner: paste a payload file into COM89 REPL and capture until [MARK] DONE."""
import sys
import time

import serial

payload_path = sys.argv[1]
timeout_s = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0

p = open(payload_path, 'rb').read().replace(b'\r\n', b'\n')

ser = serial.Serial('COM89', 115200, timeout=0.2)
ser.reset_input_buffer()
ser.write(b'\x03')
time.sleep(0.3)
ser.write(b'\r\n')
time.sleep(1.0)
buf = ser.read(ser.in_waiting or 1)
if b'>>>' not in buf:
    print('[HOST][DEAD] no REPL prompt, replug needed')
    ser.close()
    sys.exit(2)

ser.write(b'\x05')
time.sleep(0.5)
ser.read(ser.in_waiting or 1)
for i in range(0, len(p), 128):
    ser.write(p[i:i + 128])
    time.sleep(0.02)
    if ser.in_waiting:
        ser.read(ser.in_waiting)
ser.write(b'\x04')

t0 = time.time()
out = b''
while time.time() - t0 < timeout_s:
    n = ser.in_waiting
    if n:
        out += ser.read(n)
        if b'[MARK] DONE' in out:
            time.sleep(0.5)
            out += ser.read(ser.in_waiting or 0)
            break
    else:
        time.sleep(0.05)
ser.close()
sys.stdout.buffer.write(out.replace(b'\r', b''))
sys.stdout.buffer.write(b'\n[HOST] finished\n')
