# -*- coding: utf-8 -*-
# glove_fw_judged.py - on-device finger JUDGMENT payload (QuecPython, FCM360W).
#
# The judgment ("is each finger bent / pressed?") happens HERE on the glove, per
# the A7Z architecture: the glove ships per-finger booleans + RAW IMU; the A7Z
# only fuses IMU and composes gestures. Flex (left) and pressure (right) gloves
# share this code -- the only difference is the captured calibration.
#
#   1. load /usr/calib.json  {open[5], fist[5], finger_map[5]}  (from the PC
#      calibrate tool; channel order = ADS AIN0..3 then onboard ADC0).
#   2. read ADS1115 x4 + onboard ADC0 + MPU6050 (~15 Hz).
#   3. per channel: norm raw -> 0..1000 (open->0, fist->1000), then a Schmitt
#      trigger with a tolerance band (enter>HI, exit<LO) -> stable boolean.
#   4. place each channel's boolean into thumb..pinky order via finger_map.
#   5. build the ar-network-spec 21 frame: bend[i]=0/1000, FLAG_CALIBRATED|
#      FLAG_IMU_OK, gesture=0, RAW accel/gyro -> print "F,<hex>".
#
# Output line:  F,<80-hex-char frame>,<bits>     (bits = human-readable, t..p)
# A dumb forwarder (pc_glove_bridge or the on-device UART2->UART0 jumper) sends
# the hex to the CLI BLE notify characteristic unchanged.
import ujson
import ustruct
import ubinascii
import utime
from machine import I2C
from misc import ADC

HAND = 1                 # 0 = glove_L (left/flex), 1 = glove_R (right/pressure)
HI = 575                 # enter active above this (normalised 0..1000)
LO = 425                 # leave active below this  (HI-LO = tolerance band)
RATE_MS = 0              # free-run (QPY I2C-paced, ~15 Hz); raise to throttle
FLAG_IMU_OK = 0x01
FLAG_CALIBRATED = 0x02
FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')

ADS = 0x48
MPU = 0x68
i2c = I2C(I2C.I2C0, I2C.FAST_MODE)
adc = ADC()


# ---------- calibration ----------
def load_calib():
    try:
        c = ujson.load(open('/usr/calib.json'))
        op = c['open']; fi = c['fist']
        fm = c.get('finger_map', list(FINGERS))
        # channel -> output slot (thumb..pinky)
        slot = []
        for ch in range(5):
            name = fm[ch] if ch < len(fm) else FINGERS[ch]
            slot.append(FINGERS.index(name) if name in FINGERS else ch)
        print('[judge] calib loaded open=%s fist=%s map=%s' % (op, fi, fm))
        return op, fi, slot
    except Exception as e:
        print('[judge] NO calib (/usr/calib.json):', e, '-> identity, all open')
        return [0] * 5, [1000] * 5, list(range(5))


def norm(o, f, raw):
    if f == o:
        return 0
    v = (raw - o) * 1000 // (f - o)
    return 0 if v < 0 else (1000 if v > 1000 else v)


# ---------- sensors ----------
def mpu_init():
    i2c.write(MPU, bytearray([0x6B]), 1, bytearray([0x01]), 1)
    i2c.write(MPU, bytearray([0x1B]), 1, bytearray([0x08]), 1)   # +-500 dps
    i2c.write(MPU, bytearray([0x1C]), 1, bytearray([0x00]), 1)   # +-2 g
    i2c.write(MPU, bytearray([0x1A]), 1, bytearray([0x03]), 1)   # DLPF 44 Hz
    utime.sleep_ms(50)


def ads_cfg(ch):
    cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
    i2c.write(ADS, bytearray([0x01]), 1, bytearray(ustruct.pack('>H', cfg)), 2)


# ---------- frame ----------
def crc8(data):
    c = 0
    for x in data:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def build_frame(hand, seq, bend, acc, gyr):
    hdr = (0x1 << 4) | (hand & 0x01)
    payload = ustruct.pack('<BBBB5H4hh6h',
                           hdr, seq & 0xFF, 0, FLAG_IMU_OK | FLAG_CALIBRATED,
                           bend[0], bend[1], bend[2], bend[3], bend[4],
                           32767, 0, 0, 0, 0,
                           acc[0], acc[1], acc[2], gyr[0], gyr[1], gyr[2])
    body = bytes([len(payload)]) + payload
    frame = b'\xab' + body + bytes([crc8(body), 0x5a])
    return ubinascii.hexlify(frame)


def main():
    op, fi, slot = load_calib()
    mpu_init()
    ads_raw = bytearray(2)
    mpu_raw = bytearray(14)
    chvals = [0, 0, 0, 0, 0]
    active = [False] * 5         # per-channel Schmitt state
    # prime ADS channels
    for ch in range(4):
        ads_cfg(ch); utime.sleep_ms(6)
        i2c.read(ADS, bytearray([0x00]), 1, ads_raw, 2, 1)
        chvals[ch] = ustruct.unpack('>h', ads_raw)[0]
    ads_cfg(0); utime.sleep_ms(5)
    cur = 0
    seq = 0
    print('[judge] streaming judged frames (HI=%d LO=%d hand=%d)' % (HI, LO, HAND))
    while True:
        # ADS channel `cur` result, queue next
        i2c.read(ADS, bytearray([0x00]), 1, ads_raw, 2, 1)
        v = ustruct.unpack('>h', ads_raw)[0]
        if v > -2000:
            chvals[cur] = v
        cur = (cur + 1) & 3
        ads_cfg(cur)
        # onboard ADC0 = channel 4
        try:
            chvals[4] = adc.read(ADC.ADC0)
        except Exception:
            pass
        # IMU (raw)
        i2c.read(MPU, bytearray([0x3B]), 1, mpu_raw, 14, 1)
        ax, ay, az, _t, gx, gy, gz = ustruct.unpack('>7h', mpu_raw)
        acc = (ax * 1000 // 16384, ay * 1000 // 16384, az * 1000 // 16384)
        # gyro raw(+-500dps) -> 0.01 dps
        gyr = tuple(max(-32768, min(32767, g * 50000 // 32768)) for g in (gx, gy, gz))
        # per-channel judge with hysteresis
        bend = [0, 0, 0, 0, 0]
        bits = ['0'] * 5
        for ch in range(5):
            n = norm(op[ch], fi[ch], chvals[ch])
            if active[ch]:
                if n < LO:
                    active[ch] = False
            else:
                if n > HI:
                    active[ch] = True
            sl = slot[ch]
            bend[sl] = 1000 if active[ch] else 0
            bits[sl] = '1' if active[ch] else '0'
        frame = build_frame(HAND, seq, bend, acc, gyr)
        seq = (seq + 1) & 0xFF
        print('F,%s,%s' % (frame.decode(), ''.join(bits)))
        utime.sleep_ms(RATE_MS)


main()
