# -*- coding: utf-8 -*-
"""Deploy pulled code to UniKnect F413 (MicroPython) via COM40 raw REPL.

Key constraint: must interrupt boot.py inside its 8s sleep window so main.py
(and its _thread workers spamming AT/GNSS logs) never starts; otherwise the
console noise corrupts raw-REPL parsing.
"""
import serial, time, subprocess, sys, os, base64, re

PORT = os.environ.get('F413_PORT', 'COM40')  # USB 重插后口会变(COM40/COM49...): F413_PORT=COMxx 覆盖
BAUD = 115200
SKILL_DIR = r'C:\Users\Neko\.claude\skills\quecpython-dev-skill'
CODE_DIR = sys.argv[1] if len(sys.argv) > 1 else r'E:\2026socchina\200U_in_test\code'
FILES = sys.argv[2:] if len(sys.argv) > 2 else [
    'boot.py', 'main.py', 'helmet_ble.py', 'heartRate.py',
    'MAX30105.py', 'ws2812_light.py', 'audio_record_uploader.py']
CHUNK = 768


def log(msg):
    print(msg, flush=True)


def reset_target():
    subprocess.run([sys.executable, '-m', 'pyocd', 'commander', '-t',
                    'cortex_m', '-M', 'under-reset', '-c', 'reset'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   cwd=SKILL_DIR, timeout=60)


def grab_quiet_repl(s, attempts=3):
    for n in range(attempts):
        s.reset_input_buffer()
        reset_target()
        buf = b''
        t0 = time.time()
        # firmware does ~10s of C-level net init BEFORE boot.py runs;
        # boot.py's 8s sleep window is roughly t=10..18s after reset.
        # Spam Ctrl+C up to 25s until the boot.py KeyboardInterrupt shows.
        while time.time() - t0 < 25:
            s.write(b'\x03')
            buf += s.read(256)
            if b'boot.py' in buf and b'KeyboardInterrupt' in buf:
                break
            time.sleep(0.15)
        s.write(b'\r\n')
        time.sleep(0.5)
        buf += s.read(8192)
        hit_boot = b'boot.py' in buf and b'KeyboardInterrupt' in buf
        # quiet = no new bytes for 2s straight (cap 15s; firmware logs may trail)
        quiet = False
        t0 = time.time()
        last = time.time()
        while time.time() - t0 < 15:
            d = s.read(256)
            if d:
                last = time.time()
            elif time.time() - last >= 2:
                quiet = True
                break
        # after quiet, actively verify the REPL prompt responds
        prompt = False
        if hit_boot and quiet:
            s.reset_input_buffer()
            s.write(b'\r\n')
            time.sleep(0.6)
            prompt = b'>>>' in s.read(4096)
        log('[deploy] attempt %d: boot-interrupt=%s quiet=%s prompt=%s' %
            (n + 1, hit_boot, quiet, prompt))
        if hit_boot and quiet and prompt:
            return
    raise RuntimeError('could not grab quiet REPL after %d attempts' % attempts)


def enter_raw(s):
    s.reset_input_buffer()
    s.write(b'\x01')
    out = b''
    t0 = time.time()
    while time.time() - t0 < 3:
        out += s.read(256)
        if b'raw REPL' in out and out.rstrip().endswith(b'>'):
            return
    raise RuntimeError('raw REPL not entered: %r' % out[-120:])


def raw_exec(s, code, timeout=15):
    s.write(code.encode('utf-8'))
    s.write(b'\x04')
    out = b''
    t0 = time.time()
    ok_seen = False
    while time.time() - t0 < timeout:
        out += s.read(256)
        if not ok_seen and out.startswith(b'OK'):
            ok_seen = True
        if ok_seen and out.endswith(b'\x04\x04>'):
            body = out[2:].split(b'\x04')[0]
            err = out[2:].split(b'\x04')[1] if out[2:].count(b'\x04') >= 1 else b''
            if err.strip():
                raise RuntimeError('device exception: %s' % err.decode('utf-8', 'replace'))
            return body.decode('utf-8', 'replace')
    raise RuntimeError('raw exec timeout/desync: %r' % out[-200:])


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    log('[deploy] quiet REPL acquired')
    enter_raw(s)
    log('[deploy] raw mode entered')

    r = raw_exec(s, "import uos\nprint(uos.listdir('/flash'))")
    log('[deploy] /flash before: ' + r.strip())

    for name in FILES:
        path = os.path.join(CODE_DIR, name)
        data = open(path, 'rb').read()
        raw_exec(s, "f=open('/flash/%s','wb')\nf.close()" % name)
        sent = 0
        while sent < len(data):
            b64 = base64.b64encode(data[sent:sent + CHUNK]).decode()
            raw_exec(s,
                "import ubinascii\n"
                "f=open('/flash/%s','ab')\n"
                "f.write(ubinascii.a2b_base64('%s'))\n"
                "f.close()" % (name, b64))
            sent += CHUNK
        r = raw_exec(s, "import uos\nprint('SZ:%%d' %% uos.stat('/flash/%s')[6])" % name)
        m = re.search(r'SZ:(\d+)', r)
        got = int(m.group(1)) if m else -1
        ok = got == len(data)
        log('[deploy] %s local=%d device=%d %s' %
            (name, len(data), got, 'OK' if ok else 'MISMATCH'))
        if not ok:
            raise RuntimeError('size mismatch for ' + name)

    r = raw_exec(s, "import uos\nprint(uos.listdir('/flash'))")
    log('[deploy] /flash after: ' + r.strip())
    s.write(b'\x02')  # leave raw mode, stay at friendly REPL (no autorun)
    time.sleep(0.3)
    s.close()
    log('[deploy] DONE')


if __name__ == '__main__':
    main()
