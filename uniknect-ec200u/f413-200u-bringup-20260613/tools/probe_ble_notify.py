# -*- coding: utf-8 -*-
"""Introspect quectel.BLE on the live F413 to find notify()'s real signature.
Reuses deploy_f413.py's raw-REPL grab. Read-only probe; resets board after."""
import serial, time, subprocess, sys

PORT = 'COM40'; BAUD = 115200
SKILL_DIR = r'C:\Users\Neko\.claude\skills\quecpython-dev-skill'


def reset_target():
    subprocess.run([sys.executable, '-m', 'pyocd', 'commander', '-t', 'cortex_m',
                    '-M', 'under-reset', '-c', 'reset'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   cwd=SKILL_DIR, timeout=60)


def grab_quiet_repl(s, attempts=3):
    for n in range(attempts):
        s.reset_input_buffer(); reset_target()
        buf = b''; t0 = time.time()
        while time.time() - t0 < 25:
            s.write(b'\x03'); buf += s.read(256)
            if b'boot.py' in buf and b'KeyboardInterrupt' in buf:
                break
            time.sleep(0.15)
        s.write(b'\r\n'); time.sleep(0.5); buf += s.read(8192)
        hit = b'boot.py' in buf and b'KeyboardInterrupt' in buf
        quiet = False; t0 = time.time(); last = time.time()
        while time.time() - t0 < 15:
            d = s.read(256)
            if d: last = time.time()
            elif time.time() - last >= 2: quiet = True; break
        prompt = False
        if hit and quiet:
            s.reset_input_buffer(); s.write(b'\r\n'); time.sleep(0.6)
            prompt = b'>>>' in s.read(4096)
        print('[probe] attempt %d boot=%s quiet=%s prompt=%s' % (n+1, hit, quiet, prompt), flush=True)
        if hit and quiet and prompt:
            return
    raise RuntimeError('no quiet REPL')


def enter_raw(s):
    s.reset_input_buffer(); s.write(b'\x01'); out = b''; t0 = time.time()
    while time.time() - t0 < 3:
        out += s.read(256)
        if b'raw REPL' in out and out.rstrip().endswith(b'>'):
            return
    raise RuntimeError('raw REPL not entered: %r' % out[-120:])


def raw_exec(s, code, timeout=20):
    s.write(code.encode('utf-8')); s.write(b'\x04')
    out = b''; t0 = time.time(); ok = False
    while time.time() - t0 < timeout:
        out += s.read(256)
        if not ok and out.startswith(b'OK'): ok = True
        if ok and out.endswith(b'\x04\x04>'):
            body = out[2:].split(b'\x04')[0]
            err = out[2:].split(b'\x04')[1] if out[2:].count(b'\x04') >= 1 else b''
            return body.decode('utf-8', 'replace'), err.decode('utf-8', 'replace')
    raise RuntimeError('raw exec timeout: %r' % out[-200:])


PROBE = r'''
import quectel
print("BLE_repr=" + repr(quectel.BLE))
try:
    print("methods=" + repr([n for n in dir(quectel.BLE) if not n.startswith("_")]))
except Exception as e:
    print("dir_err=" + repr(e))
b = None
try:
    b = quectel.BLE()
    print("inst=ok")
except Exception as e:
    print("inst_err=" + repr(e))
if b is not None:
    for n in range(0, 7):
        a = tuple([0] * n)
        try:
            r = b.notify(*a)
            print("notify/%d -> %r" % (n, r))
        except Exception as e:
            print("notify/%d EXC %r" % (n, e))
'''


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    print('[probe] quiet REPL acquired', flush=True)
    enter_raw(s)
    body, err = raw_exec(s, PROBE)
    print('===== PROBE OUTPUT =====')
    print(body.strip())
    if err.strip():
        print('===== PROBE STDERR/EXC =====')
        print(err.strip())
    s.write(b'\x02'); time.sleep(0.3)
    s.close()
    print('[probe] done; resetting board to resume normal run', flush=True)
    reset_target()


if __name__ == '__main__':
    main()
