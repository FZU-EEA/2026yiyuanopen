#!/usr/bin/env python3
"""GT911 touch input rotator: reads landscape from kernel goodix-ts and
republishes it as portrait via uinput.

Why this exists
---------------
The kernel ``Goodix-TS`` driver creates a touchscreen input device at
``/dev/input/event1`` reporting **landscape 1280x800** coordinates (the
chip's native orientation). The physical LCD panel however is mounted
**portrait 800x1280** and flutter-pi rotates the rendered surface 90°
via ``-o landscape_left`` and applies an inverse transform to incoming
touch events under the assumption that input coordinates match the
**raw DRM mode** (800x1280). With kernel goodix-ts as the only input
source, flutter-pi's transform is wrong because input is already
landscape but it expects portrait.

Earlier we tried to bypass this by:
  (a) unbinding the kernel ``Goodix-TS`` driver and
  (b) talking to the chip directly over I2C from this script,
      republishing portrait coordinates via uinput.

That broke for two reasons:
  1. The kernel driver leaks GPIO 42 (the GT911 RESET pin) on unbind,
     so re-binding it later fails with EBUSY and the chip ends up in
     a wedged state where it only sends 0x80 idle heartbeats.
  2. The original ``struct.pack('<IIHHi', ...)`` emit was 16 bytes,
     but on 64-bit kernels ``struct input_event`` is 24 bytes, so the
     uinput writes were silently dropped — but that bug was masked
     because pygame v8 read the touch through a separate FIFO and
     never actually consumed the uinput device.

Current design (this file)
--------------------------
Let the kernel ``Goodix-TS`` driver own the chip — it manages GPIO,
reset, scanning, and battery state correctly. Read the cooked
landscape touch events out of ``/dev/input/event1`` instead of doing
raw I2C, rotate them to portrait, and republish via a uinput device
named ``gt911-poll-touch`` with portrait 800x1280 bounds. Grab the
source device with ``EVIOCGRAB`` so flutter-pi only sees our portrait
device, not the original landscape one.

This is robust against suspend/resume, hot-replug of i2c subsystem,
and other lifecycle events because the kernel driver — not us — is
the one talking to the actual hardware.

Coordinate transform
--------------------
Source: kernel goodix-ts in landscape, lx ∈ [0, 1280], ly ∈ [0, 800]
Sink:   our uinput in portrait,        px ∈ [0, 800],  py ∈ [0, 1280]

The rotation that empirically matches this panel was determined
by the original pygame UI's i2c polling script:

    px = PX_MAX - ly     (= 800 - ly,  mirror short axis)
    py = lx              (long axis becomes portrait vertical)

Crucially this means kernel ABS_X events become our ABS_Y events
and kernel ABS_Y events become our (mirrored) ABS_X events. The
mapping is stateless — we never need to remember the previous
coordinate to compute the new one.

If a future panel mounts the chip differently, there are only 8
possibilities (4 rotations × 2 mirrors). Flip ``MIRROR_X`` and
``MIRROR_Y`` and re-test.
"""

# Tunables: change these if a future panel is mounted differently.
# True/False here is much easier to flip than rewriting the math.
SWAP_AXES = True      # Always True for 90°/270° rotations
MIRROR_X  = True      # px = 800 - ly  (vs px = ly)
MIRROR_Y  = False     # py = lx        (vs py = 1280 - lx)

import os
import struct
import fcntl
import time
import select
import sys

# ---------------------------------------------------------------------------
# Source device — kernel goodix-ts
# ---------------------------------------------------------------------------
SRC_DEVICE_NAME = "goodix-ts"   # what /proc/bus/input/devices reports

# Source coordinate space (landscape, what kernel reports)
LX_MAX = 1280
LY_MAX = 800

# Sink coordinate space (portrait, what we want flutter-pi to see)
PX_MAX = 800
PY_MAX = 1280

# ---------------------------------------------------------------------------
# uinput / evdev constants
# ---------------------------------------------------------------------------
UI_SET_EVBIT   = 0x40045564
UI_SET_KEYBIT  = 0x40045565
UI_SET_ABSBIT  = 0x40045567
UI_SET_PROPBIT = 0x4004556E
UI_DEV_CREATE  = 0x5501
UI_DEV_DESTROY = 0x5502

EVIOCGRAB = 0x40044590

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

SYN_REPORT = 0x00
BTN_TOUCH  = 0x14A

ABS_X              = 0x00
ABS_Y              = 0x01
ABS_MT_SLOT        = 0x2F
ABS_MT_POSITION_X  = 0x35
ABS_MT_POSITION_Y  = 0x36
ABS_MT_TRACKING_ID = 0x39

INPUT_PROP_DIRECT = 0x01

# struct input_event on 64-bit linux: long sec, long usec, u16 type, u16 code, s32 value
EV_FMT = "<qqHHi"
EV_SIZE = struct.calcsize(EV_FMT)
assert EV_SIZE == 24, f"unexpected event size {EV_SIZE}"


def log(msg):
    sys.stderr.write(f"[gt911-relay] {msg}\n")
    sys.stderr.flush()


def find_source_event_path(name):
    """Walk /proc/bus/input/devices and return /dev/input/eventN for the
    first device whose Name matches `name`."""
    # /proc/bus/input/devices may contain non-UTF-8 bytes (Phys/Uniq lines
    # come straight from kernel device tree strings); read in latin-1 so
    # decoding never raises.
    with open("/proc/bus/input/devices", encoding="latin-1") as fp:
        block = []
        for line in fp:
            if line.strip() == "":
                # End of a device block
                joined = "".join(block)
                if f'Name="{name}"' in joined:
                    for ln in block:
                        if ln.startswith("H: Handlers="):
                            # Line looks like "H: Handlers=event1 cpufreq dmcfreq"
                            # so the first token after split is "Handlers=event1".
                            # Strip "Handlers=" prefix then look for evN.
                            payload = ln.split("=", 1)[1]
                            for tok in payload.split():
                                if tok.startswith("event"):
                                    return f"/dev/input/{tok}"
                block = []
            else:
                block.append(line)
    return None


def setup_uinput():
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
    fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH)
    for a in (ABS_X, ABS_Y, ABS_MT_SLOT,
              ABS_MT_POSITION_X, ABS_MT_POSITION_Y,
              ABS_MT_TRACKING_ID):
        fcntl.ioctl(fd, UI_SET_ABSBIT, a)
    fcntl.ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT)

    name = b"gt911-poll-touch\x00" + b"\x00" * 63
    idstruct = struct.pack("<HHHH", 0x18, 0xDEAD, 0xBEEF, 1)
    ff = struct.pack("<i", 0)

    absmax = [0] * 64
    absmin = [0] * 64
    absfuzz = [0] * 64
    absflat = [0] * 64
    absmax[ABS_X] = PX_MAX
    absmax[ABS_Y] = PY_MAX
    absmax[ABS_MT_SLOT] = 9
    absmax[ABS_MT_POSITION_X] = PX_MAX
    absmax[ABS_MT_POSITION_Y] = PY_MAX
    absmax[ABS_MT_TRACKING_ID] = 65535

    dev = name[:80] + idstruct + ff
    dev += struct.pack("<64i", *absmax)
    dev += struct.pack("<64i", *absmin)
    dev += struct.pack("<64i", *absfuzz)
    dev += struct.pack("<64i", *absflat)
    os.write(fd, dev)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    time.sleep(0.3)
    return fd


def emit(fd, etype, ecode, evalue):
    sec = int(time.time())
    usec = int((time.time() % 1) * 1_000_000)
    os.write(fd, struct.pack(EV_FMT, sec, usec, etype, ecode, evalue))


def main():
    log("starting evdev rotator")

    # Find the kernel touchscreen — wait up to 30 s in case the kernel
    # driver hasn't probed yet (e.g. on early boot).
    src_path = None
    for _ in range(150):
        src_path = find_source_event_path(SRC_DEVICE_NAME)
        if src_path:
            break
        time.sleep(0.2)
    if not src_path:
        log(f"no input device named '{SRC_DEVICE_NAME}' found, giving up")
        sys.exit(1)
    log(f"source: {src_path}")

    src_fd = os.open(src_path, os.O_RDONLY)
    # Take exclusive ownership so flutter-pi (or anything else) can't
    # read the raw landscape device.
    fcntl.ioctl(src_fd, EVIOCGRAB, 1)
    log("source grabbed exclusively")

    sink_fd = setup_uinput()
    log("sink uinput device created (gt911-poll-touch, portrait 800x1280)")

    log(f"transform: SWAP_AXES={SWAP_AXES} MIRROR_X={MIRROR_X} MIRROR_Y={MIRROR_Y}")

    # Compute the kernel-axis → portrait-axis mapping ONCE, store as
    # tuples so the hot path is just dict-lookup + maybe-mirror.
    #
    # When SWAP_AXES is True:  kernel ABS_X → our ABS_Y, kernel ABS_Y → our ABS_X
    # When SWAP_AXES is False: kernel ABS_X → our ABS_X, kernel ABS_Y → our ABS_Y
    if SWAP_AXES:
        AXIS_MAP = {
            ABS_X: (ABS_Y, MIRROR_Y, PY_MAX),
            ABS_Y: (ABS_X, MIRROR_X, PX_MAX),
            ABS_MT_POSITION_X: (ABS_MT_POSITION_Y, MIRROR_Y, PY_MAX),
            ABS_MT_POSITION_Y: (ABS_MT_POSITION_X, MIRROR_X, PX_MAX),
        }
    else:
        AXIS_MAP = {
            ABS_X: (ABS_X, MIRROR_X, PX_MAX),
            ABS_Y: (ABS_Y, MIRROR_Y, PY_MAX),
            ABS_MT_POSITION_X: (ABS_MT_POSITION_X, MIRROR_X, PX_MAX),
            ABS_MT_POSITION_Y: (ABS_MT_POSITION_Y, MIRROR_Y, PY_MAX),
        }

    # Forward loop. Block on read from src_fd; the kernel coalesces
    # touch events into reports terminated by SYN_REPORT.
    buf = b""
    try:
        while True:
            chunk = os.read(src_fd, EV_SIZE * 32)
            if not chunk:
                continue
            buf += chunk
            while len(buf) >= EV_SIZE:
                rec, buf = buf[:EV_SIZE], buf[EV_SIZE:]
                _sec, _usec, etype, ecode, evalue = struct.unpack(EV_FMT, rec)

                if etype == EV_ABS:
                    mapping = AXIS_MAP.get(ecode)
                    if mapping is not None:
                        out_code, mirror, vmax = mapping
                        v = (vmax - evalue) if mirror else evalue
                        v = max(0, min(vmax, v))
                        emit(sink_fd, EV_ABS, out_code, v)
                    else:
                        # ABS_MT_SLOT, ABS_MT_TRACKING_ID, etc — pass through
                        emit(sink_fd, EV_ABS, ecode, evalue)
                elif etype == EV_KEY:
                    emit(sink_fd, EV_KEY, ecode, evalue)
                elif etype == EV_SYN:
                    emit(sink_fd, EV_SYN, ecode, evalue)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            fcntl.ioctl(src_fd, EVIOCGRAB, 0)
        except OSError:
            pass
        os.close(src_fd)
        try:
            fcntl.ioctl(sink_fd, UI_DEV_DESTROY)
        except OSError:
            pass
        os.close(sink_fd)


if __name__ == "__main__":
    main()
