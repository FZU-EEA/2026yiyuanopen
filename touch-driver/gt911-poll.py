#!/usr/bin/env python3
"""GT911 I2C polling touch driver via uinput."""
import os, struct, fcntl, time

# I2C
I2C_BUS = 4
I2C_ADDR = 0x14
I2C_SLAVE_FORCE = 0x0706
REG_STATUS = 0x814E
REG_POINT1 = 0x8150
MAX_X = 800
MAX_Y = 1280

# uinput ioctls
UI_SET_EVBIT  = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_SET_PROPBIT = 0x4004556E
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

# input event types/codes
EV_SYN = 0x00; EV_KEY = 0x01; EV_ABS = 0x03
SYN_REPORT = 0x00; BTN_TOUCH = 0x14A
ABS_X = 0x00; ABS_Y = 0x01
ABS_MT_SLOT = 0x2F; ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36; ABS_MT_TRACKING_ID = 0x39
INPUT_PROP_DIRECT = 0x01

def i2c_open():
    fd = os.open(f"/dev/i2c-{I2C_BUS}", os.O_RDWR)
    fcntl.ioctl(fd, I2C_SLAVE_FORCE, I2C_ADDR)
    return fd

def r16(fd, reg, n):
    os.write(fd, struct.pack(">H", reg))
    return os.read(fd, n)

def w16(fd, reg, data):
    os.write(fd, struct.pack(">H", reg) + data)

def setup_uinput():
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)

    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
    fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH)
    for a in (ABS_X, ABS_Y, ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID):
        fcntl.ioctl(fd, UI_SET_ABSBIT, a)
    fcntl.ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT)

    # Build uinput_user_dev: name(80) + id(BUS,VENDOR,PRODUCT,VERSION=4xH) + ff(I) + absmax(64xI) + absmin(64xI) + absfuzz(64xI) + absflat(64xI)
    name = b"gt911-poll-touch\x00" + b"\x00" * 63  # 80 bytes
    bustype = 0x18  # BUS_I2C
    idstruct = struct.pack("<HHHH", bustype, 0xDEAD, 0xBEEF, 1)
    ff = struct.pack("<i", 0)

    absmax = [0]*64; absmin = [0]*64; absfuzz = [0]*64; absflat = [0]*64
    absmax[ABS_X] = MAX_X; absmax[ABS_Y] = MAX_Y
    absmax[ABS_MT_SLOT] = 9
    absmax[ABS_MT_POSITION_X] = MAX_X; absmax[ABS_MT_POSITION_Y] = MAX_Y
    absmax[ABS_MT_TRACKING_ID] = 65535

    dev = name[:80] + idstruct + ff
    dev += struct.pack("<64i", *absmax)
    dev += struct.pack("<64i", *absmin)
    dev += struct.pack("<64i", *absfuzz)
    dev += struct.pack("<64i", *absflat)

    os.write(fd, dev)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    time.sleep(0.5)
    return fd

def emit(fd, etype, ecode, evalue):
    tv_sec = int(time.time())
    tv_usec = int((time.time() % 1) * 1000000)
    event = struct.pack("<IIHHi", tv_sec, tv_usec, etype, ecode, evalue)
    os.write(fd, event)

def main():
    print("GT911 polling touch driver starting...", flush=True)
    i2c = i2c_open()
    pid = r16(i2c, 0x8140, 4)
    print(f"Product ID: {pid}", flush=True)

    ui = setup_uinput()
    print("uinput device created, polling...", flush=True)

    was_touching = False
    w16(i2c, REG_STATUS, b"\x00")

    try:
        while True:
            try:
                s = r16(i2c, REG_STATUS, 1)[0]
                buf_ready = (s >> 7) & 1
                count = s & 0x0F

                if buf_ready and count > 0:
                    data = r16(i2c, REG_POINT1, 8)
                    raw_x = data[0] | (data[1] << 8)
                    raw_y = data[2] | (data[3] << 8)
                    # GT911 landscape -> screen portrait: swap + mirror X
                    x = MAX_X - raw_y
                    y = raw_x

                    emit(ui, EV_ABS, ABS_MT_SLOT, 0)
                    emit(ui, EV_ABS, ABS_MT_TRACKING_ID, 0)
                    emit(ui, EV_ABS, ABS_MT_POSITION_X, x)
                    emit(ui, EV_ABS, ABS_MT_POSITION_Y, y)
                    emit(ui, EV_ABS, ABS_X, x)
                    emit(ui, EV_ABS, ABS_Y, y)
                    emit(ui, EV_KEY, BTN_TOUCH, 1)
                    emit(ui, EV_SYN, SYN_REPORT, 0)
                    was_touching = True
                    w16(i2c, REG_STATUS, b"\x00")

                elif buf_ready and count == 0 and was_touching:
                    emit(ui, EV_ABS, ABS_MT_SLOT, 0)
                    emit(ui, EV_ABS, ABS_MT_TRACKING_ID, -1)
                    emit(ui, EV_KEY, BTN_TOUCH, 0)
                    emit(ui, EV_SYN, SYN_REPORT, 0)
                    was_touching = False
                    w16(i2c, REG_STATUS, b"\x00")

            except OSError:
                pass
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        fcntl.ioctl(ui, UI_DEV_DESTROY)
        os.close(ui)
        os.close(i2c)

if __name__ == "__main__":
    main()
