# -*- coding: utf-8 -*-
"""EXP3: enumerate CLI 'ble' sub-commands by probing candidate words."""
import serial, time, sys

CANDIDATES = [
    'status', 'state', 'info', 'version', 'ver', 'help',
    'init', 'deinit', 'start', 'stop', 'open', 'close',
    'on', 'off', 'enable', 'disable',
    'adv', 'adv_start', 'adv_stop', 'scan', 'scan_start', 'scan_stop',
    'mac', 'addr', 'name', 'mode', 'netcfg', 'cmd', 'gatt', 'server',
    'reset', 'dump', 'stack', 'conn', 'disconnect', 'show',
]

def drain(ser, t=1.0):
    end = time.time() + t
    buf = b""
    while time.time() < end:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
            end = time.time() + 0.35
        else:
            time.sleep(0.04)
    return buf

ser = serial.Serial('COM88', 115200, timeout=0.2)
ser.reset_input_buffer()
hits = []
for w in CANDIDATES:
    cmd = ('ble %s\r\n' % w).encode()
    ser.write(cmd)
    out = drain(ser).decode('utf-8', 'replace')
    if 'is not a sub-command' in out:
        continue
    hits.append(w)
    print('=== ble %s => ACCEPTED ===' % w)
    print(out.replace('\r', ''))
ser.close()
print('[done] accepted sub-commands:', hits)
