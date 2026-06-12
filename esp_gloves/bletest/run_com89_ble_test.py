# -*- coding: utf-8 -*-
"""Host driver: run full BLE test on FCM360W via COM89 REPL (one-shot session).

- Liveness check first (Ctrl+C -> expect >>>). If dead, ask for USB replug.
- Paste device_payload.py via friendly REPL paste mode (Ctrl+E ... Ctrl+D).
- Stream device output; on [MARK] ADV_WINDOW_BEGIN spawn pc_ble_probe.py subprocess.
- Passively log COM88 CLI output in parallel.
"""
import os
import subprocess
import sys
import threading
import time

import serial

HERE = os.path.dirname(os.path.abspath(__file__))
REPL_PORT = 'COM89'
CLI_PORT = 'COM88'
PAYLOAD = os.path.join(HERE, 'device_payload.py')
LOG = os.path.join(HERE, 'com89_ble_test.log')
CLILOG = os.path.join(HERE, 'com88_during_test.log')
PCLOG = os.path.join(HERE, 'pc_ble_probe.log')
TOTAL_TIMEOUT = 200.0

stop_flag = threading.Event()


def cli_logger():
    try:
        s = serial.Serial(CLI_PORT, 115200, timeout=0.2)
    except Exception as e:
        print('[HOST] CLI open failed:', e)
        return
    with open(CLILOG, 'wb') as f:
        while not stop_flag.is_set():
            n = s.in_waiting
            if n:
                f.write(s.read(n))
                f.flush()
            else:
                time.sleep(0.05)
    s.close()


def main():
    payload = open(PAYLOAD, 'rb').read().replace(b'\r\n', b'\n')

    ser = serial.Serial(REPL_PORT, 115200, timeout=0.2)
    print('[HOST] %s open ok' % REPL_PORT)
    ser.reset_input_buffer()

    # liveness check
    ser.write(b'\x03')  # Ctrl+C
    time.sleep(0.3)
    ser.write(b'\r\n')
    time.sleep(0.8)
    buf = ser.read(ser.in_waiting or 1)
    print('[HOST] liveness raw: %r' % buf[-120:])
    if b'>>>' not in buf:
        # try one more newline
        ser.write(b'\r\n')
        time.sleep(0.8)
        buf2 = ser.read(ser.in_waiting or 1)
        print('[HOST] liveness raw2: %r' % buf2[-120:])
        if b'>>>' not in buf2:
            print('[HOST][FATAL] no REPL prompt on %s — likely one-shot already burned. REPLUG USB and rerun.' % REPL_PORT)
            ser.close()
            sys.exit(2)
    print('[HOST] REPL alive, entering paste mode')

    cli_t = threading.Thread(target=cli_logger, daemon=True)
    cli_t.start()

    ser.write(b'\x05')  # Ctrl+E paste mode
    time.sleep(0.5)
    ser.read(ser.in_waiting or 1)

    # send payload in chunks
    CHUNK = 128
    for i in range(0, len(payload), CHUNK):
        ser.write(payload[i:i + CHUNK])
        time.sleep(0.02)
        # drain echo to avoid buffer overflow
        if ser.in_waiting:
            ser.read(ser.in_waiting)
    ser.write(b'\x04')  # Ctrl+D execute
    print('[HOST] payload sent (%d bytes), executing...' % len(payload))

    logf = open(LOG, 'wb')
    pcproc = None
    pcfile = None
    line_buf = b''
    t0 = time.time()
    done = False
    while time.time() - t0 < TOTAL_TIMEOUT:
        n = ser.in_waiting
        if n:
            data = ser.read(n)
            logf.write(data)
            logf.flush()
            line_buf += data
            while b'\n' in line_buf:
                line, line_buf = line_buf.split(b'\n', 1)
                txt = line.decode('utf-8', 'replace').rstrip()
                if txt:
                    print('[DEV]', txt)
                if 'ADV_WINDOW_BEGIN' in txt and pcproc is None:
                    print('[HOST] spawning PC BLE probe...')
                    pcfile = open(PCLOG, 'wb')
                    pcproc = subprocess.Popen(
                        [sys.executable, '-B', os.path.join(HERE, 'pc_ble_probe.py')],
                        stdout=pcfile, stderr=subprocess.STDOUT)
                if 'ALL_DONE' in txt:
                    done = True
            if done:
                break
        else:
            time.sleep(0.05)
    logf.close()
    stop_flag.set()
    print('[HOST] device phase done=%s elapsed=%.1fs' % (done, time.time() - t0))

    if pcproc is not None:
        try:
            pcproc.wait(timeout=60)
        except Exception:
            pcproc.kill()
        pcfile.close()
        print('[HOST] ===== PC probe output =====')
        out = open(PCLOG, 'rb').read().decode('utf-8', 'replace')
        print(out)
    else:
        print('[HOST] PC probe never spawned (ADV_WINDOW_BEGIN not seen)')

    ser.close()
    print('[HOST] finished. logs: %s , %s , %s' % (LOG, CLILOG, PCLOG))


if __name__ == '__main__':
    main()
