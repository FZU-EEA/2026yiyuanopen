"""One-shot recovery: drop to U-Boot, boot .preDPpatch kernel with initrd + DTB.

Flow:
  1. Open COM29 (retry on disconnect since dongle is bus-powered by board).
  2. Stream output.
  3. At first 'Enter choice:' send Ctrl-C to abort extlinux pxe menu.
  4. Detect U-Boot prompt (line ending in '=> ').
  5. Send the recovery command sequence.
  6. Keep streaming for the rest of MAX_WAIT.
"""
import serial
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM29"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 115200
MAX_WAIT = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0

UUID = "45eb64a9-07f4-4917-9fa7-d2dab57df70f"

CMDS = [
    "ext4load sunxi_flash_ufs 0:3 0x40080000 /boot/vmlinuz-5.15.147-16-a733.preDPpatch",
    "ext4load sunxi_flash_ufs 0:3 0x4FA00000 /usr/lib/linux-image-5.15.147-16-a733/allwinner/sun60i-a733-cubie-a7z.dtb",
    "ext4load sunxi_flash_ufs 0:3 0x4FF00000 /boot/initrd.img-5.15.147-16-a733",
    f"setenv bootargs root=UUID={UUID} console=ttyAS0,115200n8 earlyprintk=sunxi-uart,0x2500000 rootwait clk_ignore_unused mac_addr=08:51:49:dc:08:7e mac1_addr=08:51:49:dc:08:7f loglevel=7 rw earlycon consoleblank=0 coherent_pool=2M irqchip.gicv3_pseudo_nmi=0 cgroup_enable=cpuset cgroup_memory=1 cgroup_enable=memory swapaccount=1 kasan=off",
    "booti 0x40080000 0x4FF00000:${filesize} 0x4FA00000",
]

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

def emit(b):
    sys.stdout.buffer.write(b)
    sys.stdout.buffer.flush()

def status(msg):
    sys.stderr.write(f"\n[{time.strftime('%H:%M:%S')}] {msg}\n")
    sys.stderr.flush()

status(f"recover start; PORT={PORT} BAUD={BAUD} MAX_WAIT={MAX_WAIT}")
start = time.time()
buf = bytearray()
broke_menu = False
in_uboot = False
ran_recover = False
load_idx = 0
s = None
last_open_attempt = 0.0

while time.time() - start < MAX_WAIT:
    if s is None:
        if time.time() - last_open_attempt < 0.2:
            time.sleep(0.05)
            continue
        last_open_attempt = time.time()
        try:
            s = try_open()
            status(f"opened {PORT}")
        except Exception:
            continue
    try:
        chunk = s.read(8192)
    except Exception as e:
        status(f"read-err {e!r} — reopening")
        try: s.close()
        except Exception: pass
        s = None
        continue
    if not chunk:
        continue
    buf.extend(chunk)
    emit(chunk)
    tail = bytes(buf[-2048:])
    if not broke_menu and b"Enter choice" in tail:
        time.sleep(0.2)
        try:
            s.write(b"\x03")
            s.flush()
            broke_menu = True
            status("CTRL-C sent (extlinux menu abort)")
        except Exception as e:
            status(f"write-err {e!r}")
    # U-Boot shell prompt — must be a fresh '=> ' after newline, not the
    # 'mac addr =>' false-positive from boot logs.
    if not in_uboot and (b"\n=> " in tail or b"\r\n=> " in tail or b"=>\r\n" in tail):
        # The choice prompt was aborted; assume shell now
        in_uboot = True
        status("U-BOOT shell detected")
    if in_uboot and not ran_recover and load_idx < len(CMDS):
        time.sleep(0.4)
        cmd = CMDS[load_idx]
        try:
            s.write(cmd.encode() + b"\r")
            s.flush()
            status(f"sent CMD[{load_idx}]: {cmd[:80]}{'...' if len(cmd) > 80 else ''}")
            load_idx += 1
            # Wait longer after large loads / booti
            wait = 3.5 if "ext4load" in cmd else (2.0 if "setenv" in cmd else 1.0)
            if cmd.startswith("booti"):
                ran_recover = True
                status("booti issued — streaming kernel boot")
            time.sleep(wait)
        except Exception as e:
            status(f"write-err {e!r}")
            s = None

if s is not None:
    try: s.close()
    except Exception: pass

status(f"done; broke_menu={broke_menu} in_uboot={in_uboot} ran_recover={ran_recover} elapsed={time.time()-start:.1f}s")
