# Sensor bus probe for FCM360W glove board (run via COM89 REPL paste mode)
# - I2C bus scan (0x08..0x77)
# - MPU6050: WHO_AM_I, wake, accel/gyro sample
# - ADS1115: 4-channel single-shot reads
# - onboard ADC: ADC0/1/2 multi-read with spread (find the onboard flex)
import ustruct
import utime
from machine import I2C
from misc import ADC

print('[P0] BEGIN')

i2c = I2C(I2C.I2C0, I2C.STANDARD_MODE)

# ---------- I2C scan ----------
found = []
buf1 = bytearray(1)
a = 0x08
while a <= 0x77:
    try:
        r = i2c.read(a, bytearray([0x00]), 1, buf1, 1, 1)  # stopBit MUST be 1
        if r == 0:
            found.append(a)
    except Exception as e:
        print('[P1] scan exc @0x%02x: %s' % (a, e))
    a += 1
print('[P1] i2c devices:', ['0x%02x' % x for x in found])

# ---------- MPU6050 ----------
MPU = 0x68
if MPU in found:
    who = bytearray(1)
    i2c.read(MPU, bytearray([0x75]), 1, who, 1, 1)
    print('[P2] MPU6050 WHO_AM_I: 0x%02x (expect 0x68)' % who[0])
    i2c.write(MPU, bytearray([0x6B]), 1, bytearray([0x01]), 1)   # wake, PLL clk
    i2c.write(MPU, bytearray([0x1B]), 1, bytearray([0x08]), 1)   # gyro +-500dps
    i2c.write(MPU, bytearray([0x1C]), 1, bytearray([0x00]), 1)   # acc +-2g
    i2c.write(MPU, bytearray([0x1A]), 1, bytearray([0x03]), 1)   # DLPF 44Hz
    utime.sleep_ms(50)
    raw = bytearray(14)
    for k in range(3):
        r = i2c.read(MPU, bytearray([0x3B]), 1, raw, 14, 1)
        ax, ay, az, t, gx, gy, gz = ustruct.unpack('>7h', raw)
        print('[P2] read=%d acc(mg)=(%d,%d,%d) gyr(raw)=(%d,%d,%d) temp=%d' % (
            r, ax * 1000 // 16384, ay * 1000 // 16384, az * 1000 // 16384,
            gx, gy, gz, t // 340 + 36))
        utime.sleep_ms(100)
else:
    print('[P2] MPU6050 0x68 NOT on bus')

# ---------- ADS1115 ----------
ADS = 0x48
if ADS in found:
    cfgbuf = bytearray(2)
    i2c.read(ADS, bytearray([0x01]), 1, cfgbuf, 2, 1)
    print('[P3] ADS1115 config reg: 0x%02x%02x' % (cfgbuf[0], cfgbuf[1]))
    ch = 0
    while ch < 4:
        cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
        w = bytearray(ustruct.pack('>H', cfg))
        i2c.write(ADS, bytearray([0x01]), 1, w, 2)
        utime.sleep_ms(3)
        rb = bytearray(2)
        i2c.read(ADS, bytearray([0x00]), 1, rb, 2, 1)
        v = ustruct.unpack('>h', rb)[0]
        mv = v * 4096 // 32768   # PGA +-4.096V -> mV
        print('[P3] AIN%d raw=%d (%d mV)' % (ch, v, mv))
        ch += 1
else:
    print('[P3] ADS1115 0x48 NOT on bus')

# ---------- onboard ADC ----------
adc = ADC()
for name, chan in (('ADC0', ADC.ADC0), ('ADC1', ADC.ADC1), ('ADC2', ADC.ADC2)):
    vals = []
    ok = True
    for k in range(8):
        try:
            vals.append(adc.read(chan))
        except Exception as e:
            print('[P4] %s exc: %s' % (name, e))
            ok = False
            break
        utime.sleep_ms(20)
    if ok and vals:
        mn = min(vals)
        mx = max(vals)
        avg = sum(vals) // len(vals)
        print('[P4] %s avg=%dmV min=%d max=%d spread=%d' % (name, avg, mn, mx, mx - mn))

print('[MARK] DONE')
