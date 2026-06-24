# -*- coding: UTF-8 -*-
# glove_sensors.py - real expansion-board read + ON-DEVICE finger judgment.
#
# Used by _main.py (the CLI-ESWIN BLE path, same as the left glove's proven
# implementation). The glove decides "is each finger bent / pressed?" here, with
# a hysteresis tolerance band, and ships per-finger booleans (bend[i]=0/1000) +
# RAW IMU. The A7Z only fuses IMU and composes gestures (FLAG_CALIBRATED tells
# it the bend values are already final, see ar-ble-hub main.rs).
#
# Hardware (spec 22): ADS1115@0x48 AIN0..3 + onboard ADC0(GPIO14) = 5 flex/press
# channels; MPU6050@0x68 = raw IMU. Calibration from /usr/calib.json (captured
# by the PC calibrate tool): {open[5], fist[5], finger_map[5]} where channel
# order is ADS AIN0..3 then onboard ADC0.

import ujson
import ustruct
import utime
from machine import I2C
from misc import ADC

FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')
ADS = 0x48
MPU = 0x68
HI = 575          # enter active above this (normalised 0..1000)
LO = 425          # leave active below this  (HI-LO = tolerance / 宽容 band)


class Sensors(object):
    def __init__(self):
        self.i2c = I2C(I2C.I2C0, I2C.FAST_MODE)
        self.adc = ADC()
        self.op, self.fi, self.slot = self._load_calib()
        self.active = [False] * 5          # per-channel Schmitt state
        self.chvals = [0, 0, 0, 0, 0]
        self.cur = 0
        self._mpu_init()
        for ch in range(4):
            self._ads_cfg(ch); utime.sleep_ms(6)
            self.chvals[ch] = self._ads_read()
        self._ads_cfg(0); utime.sleep_ms(5)

    # ---- calibration ----
    @staticmethod
    def _load_calib():
        try:
            c = ujson.load(open('/usr/calib.json'))
            op = c['open']; fi = c['fist']
            fm = c.get('finger_map', list(FINGERS))
            slot = []
            for ch in range(5):
                name = fm[ch] if ch < len(fm) else FINGERS[ch]
                slot.append(FINGERS.index(name) if name in FINGERS else ch)
            print('[sensors] calib open=%s fist=%s map=%s' % (op, fi, fm))
            return op, fi, slot
        except Exception as e:
            print('[sensors] NO /usr/calib.json (%s) -> identity, all open' % e)
            return [0] * 5, [1000] * 5, list(range(5))

    @staticmethod
    def _norm(o, f, raw):
        if f == o:
            return 0
        v = (raw - o) * 1000 // (f - o)
        return 0 if v < 0 else (1000 if v > 1000 else v)

    # ---- I2C devices ----
    def _mpu_init(self):
        self.i2c.write(MPU, bytearray([0x6B]), 1, bytearray([0x01]), 1)
        self.i2c.write(MPU, bytearray([0x1B]), 1, bytearray([0x08]), 1)   # +-500 dps
        self.i2c.write(MPU, bytearray([0x1C]), 1, bytearray([0x00]), 1)   # +-2 g
        self.i2c.write(MPU, bytearray([0x1A]), 1, bytearray([0x03]), 1)   # DLPF 44 Hz
        utime.sleep_ms(50)

    def _ads_cfg(self, ch):
        cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
        self.i2c.write(ADS, bytearray([0x01]), 1, bytearray(ustruct.pack('>H', cfg)), 2)

    def _ads_read(self):
        rb = bytearray(2)
        self.i2c.read(ADS, bytearray([0x00]), 1, rb, 2, 1)
        return ustruct.unpack('>h', rb)[0]

    # ---- one judged frame ----
    def read_judged(self):
        """Return (bend[5] thumb..pinky 0/1000, acc[3] mg, gyr[3] 0.01dps)."""
        # ADS channel `cur` result (configured last call), queue the next
        v = self._ads_read()
        if v > -2000:
            self.chvals[self.cur] = v
        self.cur = (self.cur + 1) & 3
        self._ads_cfg(self.cur)
        # onboard ADC0 = channel 4
        try:
            self.chvals[4] = self.adc.read(ADC.ADC0)
        except Exception:
            pass
        # raw IMU
        raw = bytearray(14)
        self.i2c.read(MPU, bytearray([0x3B]), 1, raw, 14, 1)
        ax, ay, az, _t, gx, gy, gz = ustruct.unpack('>7h', raw)
        acc = (ax * 1000 // 16384, ay * 1000 // 16384, az * 1000 // 16384)
        gyr = tuple(max(-32768, min(32767, g * 50000 // 32768)) for g in (gx, gy, gz))
        # per-channel judge with hysteresis -> thumb..pinky bend
        bend = [0, 0, 0, 0, 0]
        for ch in range(5):
            n = self._norm(self.op[ch], self.fi[ch], self.chvals[ch])
            if self.active[ch]:
                if n < LO:
                    self.active[ch] = False
            elif n > HI:
                self.active[ch] = True
            bend[self.slot[ch]] = 1000 if self.active[ch] else 0
        return bend, acc, gyr
