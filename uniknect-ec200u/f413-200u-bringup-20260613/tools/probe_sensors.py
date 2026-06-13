# -*- coding: utf-8 -*-
"""Live probe of UniKnect Gen1-PRO on-board sensors via F413 REPL (COM40):
I2C bus scan + photoresistor ADC + AHT20 (temp/humi) + LIS2DH12 (G-Sensor).
Reuses deploy_f413.py raw-REPL grab; resets board to resume normal run after."""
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
import machine, time
out = []
try:
    ldr = machine.ADC(machine.Pin("C5"))
    v = ldr.read_u16()
    out.append("LDR(photoresistor) ADC C5 read_u16=%d  ~%.2fV" % (v, (v >> 4) * 3.3 / 4095))
except Exception as e:
    out.append("LDR ERR: %r" % e)
i2c = None
for f in (100000, 400000):
    try:
        i2c = machine.I2C(1, freq=f)
        found = i2c.scan()
        out.append("I2C(1)@%d scan=%s" % (f, [hex(a) for a in found]))
    except Exception as e:
        out.append("I2C(1)@%d scan ERR: %r" % (f, e))
try:
    from ahtx0 import AHT20
    a = AHT20(i2c)
    out.append("AHT20(0x38) temp=%.1fC humi=%.1f%%" % (a.temperature, a.relative_humidity))
except Exception as e:
    out.append("AHT20 ERR: %r" % e)
try:
    from lis2dh12 import LIS2DH12
    g = LIS2DH12(i2c)
    time.sleep_ms(300)
    out.append("LIS2DH12(G-Sensor) acc=%s" % (g.acceleration,))
except Exception as e:
    out.append("LIS2DH12 ERR: %r" % e)
try:
    from MAX30105 import MAX30105
    m = MAX30105()
    ok = m.begin(i2c, 0x57)
    out.append("MAX30102(0x57) begin=%s" % ok)
    if ok:
        m.setup(power_level=0x1F, sample_average=4, led_mode=2, sample_rate=100, pulse_width=411, adc_range=4096)
        time.sleep_ms(150)
        out.append("MAX30102 IR=%d RED=%d" % (m.getIR(), m.getRed()))
except Exception as e:
    out.append("MAX30102 ERR: %r" % e)
print("\n".join(out))
'''


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    print('[probe] quiet REPL acquired', flush=True)
    enter_raw(s)
    body, err = raw_exec(s, PROBE)
    print('===== SENSOR PROBE =====')
    print(body.strip())
    if err.strip():
        print('===== EXC ====='); print(err.strip())
    s.write(b'\x02'); time.sleep(0.3); s.close()
    print('[probe] resetting board to resume normal run', flush=True)
    reset_target()


if __name__ == '__main__':
    main()
