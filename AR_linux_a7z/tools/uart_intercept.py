"""At extlinux 'Enter choice:', send Ctrl-C to drop to U-Boot shell.

If we land at `=>`, run a sequence to manually boot the kernel with a
forced UART-only console and init=/bin/sh.
"""
import serial
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM29"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 115200
MAX_WAIT = float(sys.argv[3]) if len(sys.argv) > 3 else 240.0

s = None
last_open_attempt = 0.0

def try_open():
    s = serial.Serial()
    s.port = PORT
    s.baudrate = BAUD
    s.bytesize = 8
    s.parity = "N"
    s.stopbits = 1
    s.timeout = 0.02
    s.dtr = False
    s.rts = False
    s.open()
    return s

sys.stderr.write(f"[start] watching {PORT}, will Ctrl-C the extlinux menu\n")
sys.stderr.flush()

start = time.time()
buf = bytearray()
broke_menu = False
in_uboot = False
ran_recover = False

while time.time() - start < MAX_WAIT:
    if s is None:
        if time.time() - last_open_attempt < 0.2:
            time.sleep(0.05)
            continue
        last_open_attempt = time.time()
        try:
            s = try_open()
            sys.stderr.write(f"\n[opened] {PORT}\n")
            sys.stderr.flush()
        except Exception:
            continue
    try:
        chunk = s.read(8192)
    except Exception as e:
        sys.stderr.write(f"\n[read-err] {e!r} — reopening\n")
        try: s.close()
        except Exception: pass
        s = None
        continue
    if chunk:
        buf.extend(chunk)
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        tail = buf[-2048:]
        if not broke_menu and b"Enter choice" in tail:
            time.sleep(0.2)
            try:
                # Ctrl-C should abort extlinux pxe menu back to U-Boot shell
                s.write(b"\x03")
                s.flush()
                time.sleep(0.3)
                s.write(b"\r")
                s.flush()
                broke_menu = True
                sys.stderr.write("\n[CTRL-C] sent to abort extlinux menu\n")
                sys.stderr.flush()
            except Exception as e:
                sys.stderr.write(f"[write-err] {e!r}\n")
        if not in_uboot and (b"=>" in tail or b"sunxi#" in tail or b"a7z#" in tail):
            in_uboot = True
            sys.stderr.write("\n[U-BOOT-SHELL]\n")
            sys.stderr.flush()
        if in_uboot and not ran_recover:
            time.sleep(0.5)
            ran_recover = True
            # Print env + list /boot to plan the manual boot
            for cmd in [
                b"version\r",
                b"printenv bootargs\r",
                b"ext4ls sunxi_flash_ufs 0:2 /boot/\r",
            ]:
                s.write(cmd)
                s.flush()
                time.sleep(0.6)
            sys.stderr.write("\n[probed env]\n")
            sys.stderr.flush()

if s is not None:
    try: s.close()
    except Exception: pass

sys.stderr.write(f"\n[done] broke_menu={broke_menu} in_uboot={in_uboot} elapsed={time.time()-start:.1f}s\n")
