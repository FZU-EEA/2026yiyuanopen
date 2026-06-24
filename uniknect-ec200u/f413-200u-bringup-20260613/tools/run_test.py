# -*- coding: utf-8 -*-
"""Reset F413 and capture COM40 runtime log with host timestamps."""
import serial, time, subprocess, sys, os

PORT = os.environ.get('F413_PORT', 'COM40')  # USB 重插后口会变(COM40/COM49...): F413_PORT=COMxx 覆盖
BAUD = 115200
SKILL_DIR = r'C:\Users\Neko\.claude\skills\quecpython-dev-skill'
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 300
OUT = sys.argv[2] if len(sys.argv) > 2 else r'E:\2026socchina\200U_in_test\runtime_test.log'

s = serial.Serial(PORT, BAUD, timeout=0.3)
s.reset_input_buffer()
subprocess.run([sys.executable, '-m', 'pyocd', 'commander', '-t', 'cortex_m',
                '-M', 'under-reset', '-c', 'reset'],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
               cwd=SKILL_DIR, timeout=60)
print('target reset, capturing %ds to %s' % (DURATION, OUT), flush=True)
t0 = time.time()
pending = b''
with open(OUT, 'wb') as f:
    while time.time() - t0 < DURATION:
        d = s.read(512)
        if not d:
            continue
        pending += d
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            stamp = ('[%7.2f] ' % (time.time() - t0)).encode()
            f.write(stamp + line.rstrip(b'\r') + b'\n')
        f.flush()
    if pending:
        f.write(('[%7.2f] ' % (time.time() - t0)).encode() + pending + b'\n')
s.close()
print('capture done', flush=True)
