# Second-pass sensor probe: statistical reads to tell real sensor vs floating pin
import ustruct
import utime
from machine import I2C
from misc import ADC

print('[Q0] BEGIN')
i2c = I2C(I2C.I2C0, I2C.STANDARD_MODE)
ADS = 0x48


def ads_read(ch):
    cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
    i2c.write(ADS, bytearray([0x01]), 1, bytearray(ustruct.pack('>H', cfg)), 2)
    utime.sleep_ms(3)
    rb = bytearray(2)
    i2c.read(ADS, bytearray([0x00]), 1, rb, 2, 1)
    return ustruct.unpack('>h', rb)[0]


ch = 0
while ch < 4:
    vals = []
    k = 0
    while k < 12:
        vals.append(ads_read(ch))
        utime.sleep_ms(30)
        k += 1
    mn = min(vals)
    mx = max(vals)
    avg = sum(vals) // len(vals)
    print('[Q1] AIN%d avg=%d (%d mV) min=%d max=%d spread=%d' % (
        ch, avg, avg * 4096 // 32768, mn, mx, mx - mn))
    ch += 1

# differential sanity: AIN0 vs AIN1 (mux=000) to cross-check AIN0 path
cfg = 0x8000 | (0x0 << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
i2c.write(ADS, bytearray([0x01]), 1, bytearray(ustruct.pack('>H', cfg)), 2)
utime.sleep_ms(3)
rb = bytearray(2)
i2c.read(ADS, bytearray([0x00]), 1, rb, 2, 1)
d = ustruct.unpack('>h', rb)[0]
print('[Q2] AIN0-AIN1 diff raw=%d (%d mV)' % (d, d * 4096 // 32768))

# onboard ADC long sampling
adc = ADC()
for name, chan in (('ADC0', ADC.ADC0), ('ADC1', ADC.ADC1), ('ADC2', ADC.ADC2)):
    vals = []
    k = 0
    while k < 20:
        vals.append(adc.read(chan))
        utime.sleep_ms(25)
        k += 1
    print('[Q3] %s avg=%d min=%d max=%d spread=%d' % (
        name, sum(vals) // len(vals), min(vals), max(vals), max(vals) - min(vals)))

# IMU identity recap
who = bytearray(1)
i2c.read(0x68, bytearray([0x75]), 1, who, 1, 1)
print('[Q4] IMU@0x68 WHO_AM_I=0x%02x  (0x68=MPU6050 0x70=MPU6500 0x71=MPU9250)' % who[0])
print('[MARK] DONE')
