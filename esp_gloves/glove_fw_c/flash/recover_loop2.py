# -*- coding: utf-8 -*-
"""Tight recovery loop: back-to-back flasher attempts + COM89 modem-line wiggle.
User presses RESET every ~2 s until one attempt lands inside the bootrom window."""
import subprocess
import sys
import threading
import time

import serial

TOOL = r'E:\2026socchina\fcm360\flash_tmp\EswinFlashTool.exe'
IMAGE = sys.argv[1] if len(sys.argv) > 1 else r'E:\2026socchina\fcm360\flash_tmp\allinone.bin'

stop = threading.Event()


def wiggle_com89():
    """If CH342 port-B modem lines happen to reach EN/RST, this resets the board
    for free; harmless if not wired."""
    while not stop.is_set():
        try:
            b = serial.Serial('COM89', 115200, timeout=0.05)
            for _ in range(50):
                if stop.is_set():
                    break
                b.dtr = False; b.rts = True
                time.sleep(0.1)
                b.dtr = True; b.rts = False
                time.sleep(1.4)
            b.close()
        except Exception:
            time.sleep(2)


threading.Thread(target=wiggle_com89, daemon=True).start()

t_end = time.time() + 4 * 3600
attempt = 0
while time.time() < t_end:
    attempt += 1
    try:
        p = subprocess.Popen([TOOL, '-p', '88', '-b', '921600', '-file', IMAGE],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True)
        out, _ = p.communicate(timeout=60)
        if 'Success' in out:
            print('[RECOVER] FLASH SUCCESS on attempt %d' % attempt, flush=True)
            stop.set()
            sys.exit(0)
        if attempt % 20 == 0:
            print('[RECOVER] still knocking, attempt %d' % attempt, flush=True)
    except subprocess.TimeoutExpired:
        p.kill()
    except Exception as e:
        time.sleep(1)
print('[RECOVER] window expired', flush=True)
stop.set()
sys.exit(1)
