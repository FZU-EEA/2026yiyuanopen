# -*- coding: utf-8 -*-
"""抢 F413 REPL, 直接连续读光敏 ADC(PC5) 并带主机时间戳流式打印.
不跑 main.py / 不开 BLE / 无 24s 启动等待, 纯标定用. 用户可从容盖住/照亮传感器.
用法: F413_PORT=COM49 python ldr_stream.py [秒数]
"""
import serial, time, subprocess, sys, os

PORT = os.environ.get('F413_PORT', 'COM40')
BAUD = 115200
SKILL_DIR = r'C:\Users\Neko\.claude\skills\quecpython-dev-skill'
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 60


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
        log('[ldr] attempt %d: boot-interrupt=%s quiet=%s prompt=%s' %
            (n + 1, hit_boot, quiet, prompt))
        if hit_boot and quiet and prompt:
            return
    raise RuntimeError('could not grab quiet REPL')


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    grab_quiet_repl(s)
    log('[ldr] REPL acquired, starting ADC C5 stream for %ds' % DURATION)
    s.reset_input_buffer()
    s.write(b'import machine,time\r\n')
    time.sleep(0.3)
    s.write(b"a=machine.ADC(machine.Pin('C5'))\r\n")
    time.sleep(0.3)
    s.read(4096)  # discard echoes
    # 单行 exec: 设备端无限循环每 300ms 打印 12bit LDR 值
    s.write(b'exec("while 1:\\n print((a.read_u16()>>4)&0xFFF)\\n time.sleep_ms(300)")\r\n')
    time.sleep(0.4)
    s.read(4096)  # discard the echoed command line
    log('[ldr] t(s)   ldr')
    t0 = time.time()
    pending = b''
    lo, hi = 9999, -1
    try:
        while time.time() - t0 < DURATION:
            d = s.read(256)
            if not d:
                continue
            pending += d
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                txt = line.strip().decode('utf-8', 'ignore')
                if txt.isdigit():
                    v = int(txt)
                    if v < lo:
                        lo = v
                    if v > hi:
                        hi = v
                    log('[ldr] %6.1f  %d' % (time.time() - t0, v))
    finally:
        s.write(b'\x03')  # stop the loop
        time.sleep(0.2)
        s.close()
    log('[ldr] done. min=%d max=%d (12bit, 0..4095)' % (lo, hi))


if __name__ == '__main__':
    main()
