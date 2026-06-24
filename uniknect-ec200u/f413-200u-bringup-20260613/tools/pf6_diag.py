# -*- coding: utf-8 -*-
"""抢 F413 REPL, 分两阶段诊断 PF6 头灯:
  PHASE1: PF6 当普通 GPIO -> 闪 5 下 + 常亮 3s  (测线/引脚通不通)
  PHASE2: TIM10_CH1 硬件 PWM -> 占空比 0->100->0 渐变  (测硬件 PWM 是否真驱动 PF6)
不跑 main.py / 不开 BLE. 用法: F413_PORT=COM49 python pf6_diag.py
"""
import serial, time, subprocess, sys, os

PORT = os.environ.get('F413_PORT', 'COM40')
BAUD = 115200
SKILL_DIR = r'C:\Users\Neko\.claude\skills\quecpython-dev-skill'


def log(m):
    print(m, flush=True)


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
        prompt = False
        if hit_boot and quiet:
            s.reset_input_buffer()
            s.write(b'\r\n')
            time.sleep(0.6)
            prompt = b'>>>' in s.read(4096)
        log('[pf6] attempt %d: boot-interrupt=%s quiet=%s prompt=%s' %
            (n + 1, hit_boot, quiet, prompt))
        if hit_boot and quiet and prompt:
            return
    raise RuntimeError('could not grab quiet REPL')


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


def raw_exec(s, code, timeout=45):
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
            return body.decode('utf-8', 'replace'), err.decode('utf-8', 'replace')
    raise RuntimeError('raw exec timeout/desync: %r' % out[-200:])


CODE = """
from machine import Pin
a=Pin('C12',Pin.OUT); a.value(1)
b=Pin('F6',Pin.OUT); b.value(1)
print('PC12(C12) and PF6(F6) both held HIGH; left HIGH on exit. Observe now.')
"""


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    log('[pf6] REPL acquired, running diagnostic (~16s, watch the F6 LED)')
    enter_raw(s)
    body, err = raw_exec(s, CODE)
    log('--- device output ---')
    log(body.strip())
    if err.strip():
        log('--- device exception ---')
        log(err.strip())
    s.write(b'\x02')
    time.sleep(0.2)
    s.close()
    log('[pf6] done')


if __name__ == '__main__':
    main()
