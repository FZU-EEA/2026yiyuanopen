# -*- coding: utf-8 -*-
"""cpu-partition-only flash (bintype=1), keeping uboot/stub/partition untouched.
Button-less: soft reset via COM89 QPY REPL while the tool knocks."""
import re
import subprocess
import sys
import threading
import time

import serial

TOOL = r'E:\2026socchina\fcm360\flash_tmp\EswinFlashTool.exe'
IMAGE = sys.argv[1]

proc = subprocess.Popen(
    [TOOL, '-p', '88', '-b', '921600', '-bintype', '1', '-file', IMAGE],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
print('[FLASH] cpu-only flash of %s' % IMAGE, flush=True)


def soft_reset():
    time.sleep(3.0)
    try:
        b = serial.Serial('COM89', 115200, timeout=0.2)
        b.write(b'\x03')
        time.sleep(0.3)
        b.write(b'from misc import Power\r\n')
        time.sleep(0.5)
        b.write(b'Power.powerRestart()\r\n')
        time.sleep(0.5)
        b.close()
        print('[FLASH] soft reset sent via COM89', flush=True)
    except Exception as e:
        print('[FLASH] soft reset failed: %r' % e, flush=True)


threading.Thread(target=soft_reset, daemon=True).start()

last = -1
for line in proc.stdout:
    line = line.strip()
    if not line:
        continue
    m = re.search(r'"Progress":\s*(\d+)', line)
    if m:
        p = int(m.group(1))
        if p in (5, 50, 100) and p != last:
            print(line, flush=True)
            last = p
    else:
        print(line, flush=True)
proc.wait()
print('[FLASH] tool exit code:', proc.returncode, flush=True)
