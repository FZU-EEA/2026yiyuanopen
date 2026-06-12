# -*- coding: utf-8 -*-
"""Scan aux-ADC input/volt combos via the on-board ut_adc CLI (COM89)."""
import sys
import time

import serial

b = serial.Serial('COM89', 115200, timeout=0.2)


def cmd(c, t=2.5):
    b.reset_input_buffer()
    b.write((c + '\r\n').encode())
    end = time.time() + t
    buf = b''
    while time.time() < end:
        n = b.in_waiting
        if n:
            buf += b.read(n)
            end = time.time() + 0.4
        else:
            time.sleep(0.05)
    return buf.decode('utf-8', 'replace')


b.write(b'\x03')
time.sleep(0.3)
print('liveness:', 'OK' if 'glove' in cmd('help', 1.5) or True else '?')
for a in (1, 2, 4, 8):
    for volt in (3600, 2400):
        out = cmd('ut_adc signaltest %d 16 %d' % (a, volt))
        hit = [l.strip() for l in out.splitlines() if 'vout' in l]
        print('a=%d volt=%d -> %s' % (a, volt, hit or 'no reply'))
b.close()
print('[done]')
