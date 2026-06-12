# -*- coding: utf-8 -*-
"""Test the CLI-firmware BLE GATT server path (no reflash needed).

Sequence on COM88: ble_switch_mode ecr_ble_cmd -> ble init 0 -> set_dev_name ->
show_char_handle -> start_adv; PC connects & subscribes; CLI sends notify.
"""
import os
import re
import subprocess
import sys
import threading
import time

import serial

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'FCM360W_CLI'
LOG = os.path.join(HERE, 'cli_ble_test.log')
PCLOG = os.path.join(HERE, 'pc_cli_probe.log')

ser = serial.Serial('COM88', 115200, timeout=0.2)
logf = open(LOG, 'wb')


def drain(t=2.0):
    end = time.time() + t
    buf = b''
    while time.time() < end:
        n = ser.in_waiting
        if n:
            chunk = ser.read(n)
            buf += chunk
            logf.write(chunk)
            end = time.time() + 0.5
        else:
            time.sleep(0.04)
    logf.flush()
    return buf


def send(cmd, wait=2.0):
    ser.reset_input_buffer()
    ser.write((cmd + '\r\n').encode())
    out = drain(wait)
    txt = out.decode('utf-8', 'replace')
    print('>>> %s' % cmd)
    print(txt.replace('\r', ''))
    return txt


print('[1] switch mode')
send('ble_switch_mode ecr_ble_cmd', 3.0)

print('[2] init slave + name')
send('ble get_dev_name')
init_out = send('ble init 0', 3.0)
send('ble set_dev_name %s' % NAME)

print('[3] handles')
show = send('ble show_char_handle', 3.0)
handles = {}
svc = -1
for line in show.splitlines():
    m = re.search(r'=+service (\d+)=+', line)
    if m:
        svc = int(m.group(1))
    m = re.search(r'char (\d+), char handle: (\d+)', line)
    if m and svc >= 0:
        handles[(svc, int(m.group(1)))] = int(m.group(2))
print('parsed handles:', handles)
notify_handle = handles.get((0, 1))
print('notify char handle (svc0 char1):', notify_handle)

print('[4] start adv')
send('ble start_adv 1 0x30 0x30 7', 3.0)

print('[5] spawn PC probe')
pcf = open(PCLOG, 'wb')
pc = subprocess.Popen([sys.executable, '-B', os.path.join(HERE, 'pc_ble_cli_probe.py'), NAME],
                      stdout=pcf, stderr=subprocess.STDOUT)

t0 = time.time()
sent_notify = 0
conn_handle = None
conn_time = None
acc = ''
while time.time() - t0 < 70:
    out = drain(1.0)
    if out:
        txt = out.decode('utf-8', 'replace').replace('\r', '')
        acc += txt
        sys.stdout.write(txt)
        m = re.search(r'[Cc]onnect [Ss]uccess.*?conn_handle = (0x[0-9a-fA-F]+|\d+)', acc)
        if m and conn_handle is None:
            conn_handle = int(m.group(1), 0)
            conn_time = time.time()
            print('[HOST] connected, conn_handle =', conn_handle)
        if 'Disconnect_Reason' in txt:
            print('[HOST] disconnect detected, restarting adv')
            conn_handle = None
            acc = ''
            send('ble start_adv 1 0x30 0x30 7', 2.0)
    if (notify_handle is not None and conn_handle is not None and sent_notify < 3
            and time.time() - conn_time > 8 + sent_notify * 3):
        send('ble notify %d %d HELLO_%d' % (conn_handle, notify_handle, sent_notify), 1.5)
        sent_notify += 1

print('[6] cleanup: stop adv')
send('ble stop_adv', 2.0)

try:
    pc.wait(timeout=30)
except Exception:
    pc.kill()
pcf.close()
print('===== PC probe output =====')
sys.stdout.buffer.write(open(PCLOG, 'rb').read())
ser.close()
logf.close()
print('[done]')
