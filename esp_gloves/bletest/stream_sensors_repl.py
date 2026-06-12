# QPY payload: continuous sensor stream to REPL stdout
# Line: D,<ax_mg>,<ay_mg>,<az_mg>,<gx_raw>,<gy_raw>,<gz_raw>,<b0>,<b1>,<b2>,<b3>,<b4>
# b0..b3 = ADS1115 AIN0..3 raw (round-robin: one channel refreshed per frame),
# b4 = onboard ADC0 mV (every frame).
# QPY I2C transaction overhead ~18 ms/op -> per frame: ADS read + ADS mux write
# + MPU read = 3 ops (~14 Hz frame rate, each ADS finger ~3.5 Hz refresh).
import ustruct
import utime
from machine import I2C
from misc import ADC

i2c = I2C(I2C.I2C0, I2C.FAST_MODE)   # 400 kHz: both ADS1115 and MPU6500 support it
adc = ADC()
MPU = 0x68
ADS = 0x48

# MPU6500 init (validated)
i2c.write(MPU, bytearray([0x6B]), 1, bytearray([0x01]), 1)
i2c.write(MPU, bytearray([0x1B]), 1, bytearray([0x08]), 1)   # +-500 dps
i2c.write(MPU, bytearray([0x1C]), 1, bytearray([0x00]), 1)   # +-2 g
i2c.write(MPU, bytearray([0x1A]), 1, bytearray([0x03]), 1)   # DLPF 44 Hz
utime.sleep_ms(50)


def ads_cfg(ch):
    # continuous mode, 860SPS, PGA +-4.096V, MUX = AINch vs GND
    cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
    i2c.write(ADS, bytearray([0x01]), 1, bytearray(ustruct.pack('>H', cfg)), 2)


mpu_raw = bytearray(14)
ads_raw = bytearray(2)
bends = [0, 0, 0, 0]

# warm-up: prime every channel once so no bogus zeros reach the stream
ch = 0
while ch < 4:
    ads_cfg(ch)
    utime.sleep_ms(6)
    i2c.read(ADS, bytearray([0x00]), 1, ads_raw, 2, 1)
    bends[ch] = ustruct.unpack('>h', ads_raw)[0]
    ch += 1
ads_cfg(0)
utime.sleep_ms(5)
cur = 0          # channel currently converting in the ADS

print('[STREAM] BEGIN')
while True:
    # result for channel `cur` (configured last frame, >=1 conversion elapsed)
    i2c.read(ADS, bytearray([0x00]), 1, ads_raw, 2, 1)
    v = ustruct.unpack('>h', ads_raw)[0]
    bends[cur] = v if v > -2000 else bends[cur]
    cur = (cur + 1) & 3
    ads_cfg(cur)                                  # start next channel
    i2c.read(MPU, bytearray([0x3B]), 1, mpu_raw, 14, 1)
    ax, ay, az, tt, gx, gy, gz = ustruct.unpack('>7h', mpu_raw)
    b4 = adc.read(ADC.ADC0)
    print('D,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d' % (
        ax * 1000 // 16384, ay * 1000 // 16384, az * 1000 // 16384,
        gx, gy, gz, bends[0], bends[1], bends[2], bends[3], b4))
