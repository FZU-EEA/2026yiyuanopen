# -*- coding: utf-8 -*-
"""Button-less flash: EswinFlashTool knocks on COM88 while COM89 REPL soft-resets."""
import subprocess
import sys
import threading
import time

import serial

TOOL = r'E:\2026socchina\fcm360\flash_tmp\EswinFlashTool.exe'
IMAGE = sys.argv[1] if len(sys.argv) > 1 else r'E:\2026socchina\fcm360\flash_tmp\allinone.bin'
# port A (flash) number + port B (REPL/CLI soft-reset) COM name.
#   left  glove: A=88 B=COM89  (defaults)
#   right glove: A=61 B=COM60  -> `python do_flash.py <img> 61 COM60`
FLASH_PORT = sys.argv[2] if len(sys.argv) > 2 else '88'
RESET_COM = sys.argv[3] if len(sys.argv) > 3 else 'COM89'

def soft_reset():
    """Works on every firmware we ship: QPY (Power.powerRestart) and the
    glove/CC CLI (`reboot`), both living on UART0 or ignoring noise."""
    time.sleep(3.0)
    try:
        b = serial.Serial(RESET_COM, 115200, timeout=0.2)
        b.write(b'\x03')
        time.sleep(0.2)
        b.write(b'reboot\r\n')                       # SDK/CC CLI path
        time.sleep(0.3)
        b.write(b'from misc import Power\r\n')       # QPY path
        time.sleep(0.3)
        b.write(b'Power.powerRestart()\r\n')
        time.sleep(0.3)
        b.close()
        print('[FLASH] soft reset sent via %s' % RESET_COM, flush=True)
    except Exception as e:
        print('[FLASH] soft reset failed: %r' % e, flush=True)


import re
ok = False
for attempt in range(10):
    proc = subprocess.Popen(
        [TOOL, '-p', FLASH_PORT, '-b', '921600', '-syncTimeout', '30000',
         '-file', IMAGE],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    print('[FLASH] attempt %d' % attempt, flush=True)
    threading.Thread(target=soft_reset, daemon=True).start()
    last_progress = -1
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        if '"Progress"' in line:
            m = re.search(r'"Progress":\s*(\d+)', line)
            p = int(m.group(1)) if m else -1
            if p in (5, 50, 100) and p != last_progress:
                print(line, flush=True)
                last_progress = p
        else:
            print(line, flush=True)
        if '"Message": "Success"' in line:
            ok = True
    proc.wait()
    if ok:
        break
print('[FLASH] result:', 'SUCCESS' if ok else 'FAILED', flush=True)
sys.exit(0 if ok else 1)
