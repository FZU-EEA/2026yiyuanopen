# -*- coding: utf-8 -*-
"""WS2812 data-pin finder for CN10 bottom region (D2..D7).
Drives each candidate pin with a WS2812 pattern that blinks N times (N=window
index). The user's strip lights ONLY on the pin it is wired to -> count blinks.
Reuses deploy_f413.py raw-REPL grab; resets board to resume after."""
import serial, time, subprocess, sys

PORT = 'COM49'; BAUD = 115200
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
        print('[find] attempt %d boot=%s quiet=%s prompt=%s' % (n+1, hit, quiet, prompt), flush=True)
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


def raw_exec(s, code, timeout=50):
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
import machine, time
from machine import Pin
TIMING = (400, 850, 800, 450)
NPX = 60
ON = bytes([40, 40, 40]) * NPX
OFF = bytes([0, 0, 0]) * NPX
def mkpin(nm):
    for c in (nm, "P" + nm):
        try:
            return Pin(c, Pin.OUT, Pin.PULL_NONE, value=0)
        except:
            pass
    return None
# verify single pin PE15 (CN10 pin30 / D37) continuously
p = mkpin("G8")
print("=== driving G8 / PG8 (code's LEFT strip pin) continuous ~35s -- which strip blinks? ===")
if p is None:
    print("G8 pin name rejected")
else:
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < 35000:
        try: machine.bitstream(p, 0, TIMING, ON)
        except Exception as e: print("bitstream err:", e); break
        time.sleep_ms(350)
        machine.bitstream(p, 0, TIMING, OFF)
        time.sleep_ms(350)
print("=== DONE ===")
'''


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    print('[find] quiet REPL acquired; starting blink sweep (~25s) -- WATCH THE STRIP', flush=True)
    enter_raw(s)
    body, err = raw_exec(s, PROBE)
    print('===== SWEEP LOG ====='); print(body.strip())
    if err.strip():
        print('===== EXC ====='); print(err.strip())
    s.write(b'\x02'); time.sleep(0.3); s.close()
    print('[find] resetting board to resume normal run', flush=True)
    reset_target()


if __name__ == '__main__':
    main()
