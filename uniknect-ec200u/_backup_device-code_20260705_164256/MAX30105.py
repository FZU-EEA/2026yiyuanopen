###################################################
# MicroPython driver for Maxim MAX30105 / MAX30102
# Ported from SparkFun_MAX3010x_Pulse_and_Proximity_Sensor_Library
# Original authors: Peter Jansen and Nathan Seidle (SparkFun)
# BSD license, all text above must be included in any redistribution.
###################################################

from machine import I2C
import time

# I2C Address
MAX30105_ADDRESS = 0x57

# Status Registers
MAX30105_INTSTAT1       = 0x00
MAX30105_INTSTAT2       = 0x01
MAX30105_INTENABLE1     = 0x02
MAX30105_INTENABLE2     = 0x03

# FIFO Registers
MAX30105_FIFOWRITEPTR   = 0x04
MAX30105_FIFOOVERFLOW   = 0x05
MAX30105_FIFOREADPTR    = 0x06
MAX30105_FIFODATA       = 0x07

# Configuration Registers
MAX30105_FIFOCONFIG     = 0x08
MAX30105_MODECONFIG     = 0x09
MAX30105_PARTICLECONFIG = 0x0A
MAX30105_LED1_PULSEAMP  = 0x0C
MAX30105_LED2_PULSEAMP  = 0x0D
MAX30105_LED3_PULSEAMP  = 0x0E
MAX30105_LED_PROX_AMP   = 0x10
MAX30105_MULTILEDCONFIG1 = 0x11
MAX30105_MULTILEDCONFIG2 = 0x12

# Die Temperature Registers
MAX30105_DIETEMPINT     = 0x1F
MAX30105_DIETEMPFRAC    = 0x20
MAX30105_DIETEMPCONFIG  = 0x21

# Proximity Function Registers
MAX30105_PROXINTTHRESH  = 0x30

# Part ID Registers
MAX30105_REVISIONID     = 0xFE
MAX30105_PARTID         = 0xFF  # Should always be 0x15

# Interrupt configuration
MAX30105_INT_A_FULL_MASK        = 0x7F  # ~0b10000000
MAX30105_INT_A_FULL_ENABLE      = 0x80
MAX30105_INT_A_FULL_DISABLE     = 0x00

MAX30105_INT_DATA_RDY_MASK      = 0xBF  # ~0b01000000
MAX30105_INT_DATA_RDY_ENABLE    = 0x40
MAX30105_INT_DATA_RDY_DISABLE   = 0x00

MAX30105_INT_ALC_OVF_MASK       = 0xDF  # ~0b00100000
MAX30105_INT_ALC_OVF_ENABLE     = 0x20
MAX30105_INT_ALC_OVF_DISABLE    = 0x00

MAX30105_INT_PROX_INT_MASK      = 0xEF  # ~0b00010000
MAX30105_INT_PROX_INT_ENABLE    = 0x10
MAX30105_INT_PROX_INT_DISABLE   = 0x00

MAX30105_INT_DIE_TEMP_RDY_MASK  = 0xFD  # ~0b00000010
MAX30105_INT_DIE_TEMP_RDY_ENABLE  = 0x02
MAX30105_INT_DIE_TEMP_RDY_DISABLE = 0x00

# FIFO sample averaging
MAX30105_SAMPLEAVG_MASK = 0x1F  # ~0b11100000
MAX30105_SAMPLEAVG_1    = 0x00
MAX30105_SAMPLEAVG_2    = 0x20
MAX30105_SAMPLEAVG_4    = 0x40
MAX30105_SAMPLEAVG_8    = 0x60
MAX30105_SAMPLEAVG_16   = 0x80
MAX30105_SAMPLEAVG_32   = 0xA0

MAX30105_ROLLOVER_MASK    = 0xEF
MAX30105_ROLLOVER_ENABLE  = 0x10
MAX30105_ROLLOVER_DISABLE = 0x00

MAX30105_A_FULL_MASK = 0xF0

# Mode configuration
MAX30105_SHUTDOWN_MASK = 0x7F
MAX30105_SHUTDOWN      = 0x80
MAX30105_WAKEUP        = 0x00

MAX30105_RESET_MASK = 0xBF
MAX30105_RESET      = 0x40

MAX30105_MODE_MASK     = 0xF8
MAX30105_MODE_REDONLY  = 0x02
MAX30105_MODE_REDIRONLY = 0x03
MAX30105_MODE_MULTILED = 0x07

# Particle sensing / SpO2 configuration
MAX30105_ADCRANGE_MASK  = 0x9F
MAX30105_ADCRANGE_2048  = 0x00
MAX30105_ADCRANGE_4096  = 0x20
MAX30105_ADCRANGE_8192  = 0x40
MAX30105_ADCRANGE_16384 = 0x60

MAX30105_SAMPLERATE_MASK  = 0xE3
MAX30105_SAMPLERATE_50    = 0x00
MAX30105_SAMPLERATE_100   = 0x04
MAX30105_SAMPLERATE_200   = 0x08
MAX30105_SAMPLERATE_400   = 0x0C
MAX30105_SAMPLERATE_800   = 0x10
MAX30105_SAMPLERATE_1000  = 0x14
MAX30105_SAMPLERATE_1600  = 0x18
MAX30105_SAMPLERATE_3200  = 0x1C

MAX30105_PULSEWIDTH_MASK = 0xFC
MAX30105_PULSEWIDTH_69   = 0x00
MAX30105_PULSEWIDTH_118  = 0x01
MAX30105_PULSEWIDTH_215  = 0x02
MAX30105_PULSEWIDTH_411  = 0x03

# Multi-LED slot configuration
MAX30105_SLOT1_MASK = 0xF8
MAX30105_SLOT2_MASK = 0x8F
MAX30105_SLOT3_MASK = 0xF8
MAX30105_SLOT4_MASK = 0x8F

SLOT_NONE        = 0x00
SLOT_RED_LED     = 0x01
SLOT_IR_LED      = 0x02
SLOT_GREEN_LED   = 0x03
SLOT_NONE_PILOT  = 0x04
SLOT_RED_PILOT   = 0x05
SLOT_IR_PILOT    = 0x06
SLOT_GREEN_PILOT = 0x07

MAX_30105_EXPECTEDPARTID = 0x15

STORAGE_SIZE = 32  # Circular buffer size


class MAX30105:
    def __init__(self):
        self._i2c = None
        self._i2caddr = MAX30105_ADDRESS
        self.active_leds = 0
        self._revision_id = 0
        # Circular buffer for sensor readings
        self._sense_red   = [0] * STORAGE_SIZE
        self._sense_ir    = [0] * STORAGE_SIZE
        self._sense_green = [0] * STORAGE_SIZE
        self._sense_head  = 0
        self._sense_tail  = 0

    def begin(self, i2c, i2caddr=MAX30105_ADDRESS):
        """Initialize the sensor. Pass an initialised machine.I2C object.
        Returns True on success, False if the part ID doesn't match."""
        self._i2c = i2c
        self._i2caddr = i2caddr

        if self.read_part_id() != MAX_30105_EXPECTEDPARTID:
            return False

        self._read_revision_id()
        return True

    # ------------------------------------------------------------------
    # Interrupt configuration
    # ------------------------------------------------------------------

    def get_int1(self):
        return self._read_register8(MAX30105_INTSTAT1)

    def get_int2(self):
        return self._read_register8(MAX30105_INTSTAT2)

    def enable_afull(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_A_FULL_MASK, MAX30105_INT_A_FULL_ENABLE)

    def disable_afull(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_A_FULL_MASK, MAX30105_INT_A_FULL_DISABLE)

    def enable_datardy(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_DATA_RDY_MASK, MAX30105_INT_DATA_RDY_ENABLE)

    def disable_datardy(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_DATA_RDY_MASK, MAX30105_INT_DATA_RDY_DISABLE)

    def enable_alcovf(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_ALC_OVF_MASK, MAX30105_INT_ALC_OVF_ENABLE)

    def disable_alcovf(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_ALC_OVF_MASK, MAX30105_INT_ALC_OVF_DISABLE)

    def enable_proxint(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_PROX_INT_MASK, MAX30105_INT_PROX_INT_ENABLE)

    def disable_proxint(self):
        self._bit_mask(MAX30105_INTENABLE1, MAX30105_INT_PROX_INT_MASK, MAX30105_INT_PROX_INT_DISABLE)

    def enable_dietempdy(self):
        self._bit_mask(MAX30105_INTENABLE2, MAX30105_INT_DIE_TEMP_RDY_MASK, MAX30105_INT_DIE_TEMP_RDY_ENABLE)

    def disable_dietempdy(self):
        self._bit_mask(MAX30105_INTENABLE2, MAX30105_INT_DIE_TEMP_RDY_MASK, MAX30105_INT_DIE_TEMP_RDY_DISABLE)

    # ------------------------------------------------------------------
    # Mode control
    # ------------------------------------------------------------------

    def soft_reset(self):
        self._bit_mask(MAX30105_MODECONFIG, MAX30105_RESET_MASK, MAX30105_RESET)
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 100:
            if (self._read_register8(MAX30105_MODECONFIG) & MAX30105_RESET) == 0:
                break
            time.sleep_ms(1)

    def shut_down(self):
        self._bit_mask(MAX30105_MODECONFIG, MAX30105_SHUTDOWN_MASK, MAX30105_SHUTDOWN)

    def wake_up(self):
        self._bit_mask(MAX30105_MODECONFIG, MAX30105_SHUTDOWN_MASK, MAX30105_WAKEUP)

    # ------------------------------------------------------------------
    # Configuration setters
    # ------------------------------------------------------------------

    def set_led_mode(self, mode):
        self._bit_mask(MAX30105_MODECONFIG, MAX30105_MODE_MASK, mode)

    def set_adc_range(self, adc_range):
        self._bit_mask(MAX30105_PARTICLECONFIG, MAX30105_ADCRANGE_MASK, adc_range)

    def set_sample_rate(self, sample_rate):
        self._bit_mask(MAX30105_PARTICLECONFIG, MAX30105_SAMPLERATE_MASK, sample_rate)

    def set_pulse_width(self, pulse_width):
        self._bit_mask(MAX30105_PARTICLECONFIG, MAX30105_PULSEWIDTH_MASK, pulse_width)

    def set_pulse_amplitude_red(self, amplitude):
        self._write_register8(MAX30105_LED1_PULSEAMP, amplitude)

    def set_pulse_amplitude_ir(self, amplitude):
        self._write_register8(MAX30105_LED2_PULSEAMP, amplitude)

    def set_pulse_amplitude_green(self, amplitude):
        self._write_register8(MAX30105_LED3_PULSEAMP, amplitude)

    def set_pulse_amplitude_proximity(self, amplitude):
        self._write_register8(MAX30105_LED_PROX_AMP, amplitude)

    def set_proximity_threshold(self, thresh_msb):
        self._write_register8(MAX30105_PROXINTTHRESH, thresh_msb)

    def set_proxint_thresh(self, val):
        self._write_register8(MAX30105_PROXINTTHRESH, val)

    # ------------------------------------------------------------------
    # Multi-LED slot configuration
    # ------------------------------------------------------------------

    def enable_slot(self, slot_number, device):
        if slot_number == 1:
            self._bit_mask(MAX30105_MULTILEDCONFIG1, MAX30105_SLOT1_MASK, device)
        elif slot_number == 2:
            self._bit_mask(MAX30105_MULTILEDCONFIG1, MAX30105_SLOT2_MASK, device << 4)
        elif slot_number == 3:
            self._bit_mask(MAX30105_MULTILEDCONFIG2, MAX30105_SLOT3_MASK, device)
        elif slot_number == 4:
            self._bit_mask(MAX30105_MULTILEDCONFIG2, MAX30105_SLOT4_MASK, device << 4)

    def disable_slots(self):
        self._write_register8(MAX30105_MULTILEDCONFIG1, 0)
        self._write_register8(MAX30105_MULTILEDCONFIG2, 0)

    # ------------------------------------------------------------------
    # FIFO configuration
    # ------------------------------------------------------------------

    def set_fifo_average(self, number_of_samples):
        self._bit_mask(MAX30105_FIFOCONFIG, MAX30105_SAMPLEAVG_MASK, number_of_samples)

    def enable_fifo_rollover(self):
        self._bit_mask(MAX30105_FIFOCONFIG, MAX30105_ROLLOVER_MASK, MAX30105_ROLLOVER_ENABLE)

    def disable_fifo_rollover(self):
        self._bit_mask(MAX30105_FIFOCONFIG, MAX30105_ROLLOVER_MASK, MAX30105_ROLLOVER_DISABLE)

    def set_fifo_almost_full(self, number_of_samples):
        self._bit_mask(MAX30105_FIFOCONFIG, MAX30105_A_FULL_MASK, number_of_samples)

    def clear_fifo(self):
        self._write_register8(MAX30105_FIFOWRITEPTR, 0)
        self._write_register8(MAX30105_FIFOOVERFLOW,  0)
        self._write_register8(MAX30105_FIFOREADPTR,  0)

    def get_write_pointer(self):
        return self._read_register8(MAX30105_FIFOWRITEPTR)

    def get_read_pointer(self):
        return self._read_register8(MAX30105_FIFOREADPTR)

    # ------------------------------------------------------------------
    # Die temperature
    # ------------------------------------------------------------------

    def read_temperature(self):
        """Returns die temperature in Celsius."""
        self._write_register8(MAX30105_DIETEMPCONFIG, 0x01)
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 100:
            response = self._read_register8(MAX30105_INTSTAT2)
            if (response & MAX30105_INT_DIE_TEMP_RDY_ENABLE) > 0:
                break
            time.sleep_ms(1)

        temp_int  = self._read_register8(MAX30105_DIETEMPINT)
        temp_frac = self._read_register8(MAX30105_DIETEMPFRAC)
        # temp_int is a signed 8-bit value
        if temp_int > 127:
            temp_int -= 256
        return temp_int + (temp_frac * 0.0625)

    def read_temperature_f(self):
        """Returns die temperature in Fahrenheit."""
        temp = self.read_temperature()
        return temp * 1.8 + 32.0

    # ------------------------------------------------------------------
    # Device ID / revision
    # ------------------------------------------------------------------

    def read_part_id(self):
        return self._read_register8(MAX30105_PARTID)

    def _read_revision_id(self):
        self._revision_id = self._read_register8(MAX30105_REVISIONID)

    def get_revision_id(self):
        return self._revision_id

    # ------------------------------------------------------------------
    # High-level setup
    # ------------------------------------------------------------------

    def setup(self, power_level=0x1F, sample_average=4, led_mode=3,
              sample_rate=400, pulse_width=411, adc_range=4096):
        """Configure the sensor with common settings.

        power_level    : LED amplitude 0x00–0xFF (default 0x1F ≈ 6.4 mA)
        sample_average : 1, 2, 4, 8, 16, 32
        led_mode       : 1 = Red only, 2 = Red+IR, 3 = Red+IR+Green (MAX30105)
        sample_rate    : 50–3200 Sa/s
        pulse_width    : 69, 118, 215, 411 µs
        adc_range      : 2048, 4096, 8192, 16384
        """
        self.soft_reset()

        # FIFO averaging
        avg_map = {
            1: MAX30105_SAMPLEAVG_1,
            2: MAX30105_SAMPLEAVG_2,
            4: MAX30105_SAMPLEAVG_4,
            8: MAX30105_SAMPLEAVG_8,
            16: MAX30105_SAMPLEAVG_16,
            32: MAX30105_SAMPLEAVG_32,
        }
        self.set_fifo_average(avg_map.get(sample_average, MAX30105_SAMPLEAVG_4))
        self.enable_fifo_rollover()

        # LED mode
        if led_mode == 3:
            self.set_led_mode(MAX30105_MODE_MULTILED)
        elif led_mode == 2:
            self.set_led_mode(MAX30105_MODE_REDIRONLY)
        else:
            self.set_led_mode(MAX30105_MODE_REDONLY)
        self.active_leds = led_mode

        # ADC range
        if adc_range < 4096:
            self.set_adc_range(MAX30105_ADCRANGE_2048)
        elif adc_range < 8192:
            self.set_adc_range(MAX30105_ADCRANGE_4096)
        elif adc_range < 16384:
            self.set_adc_range(MAX30105_ADCRANGE_8192)
        else:
            self.set_adc_range(MAX30105_ADCRANGE_16384)

        # Sample rate
        if sample_rate < 100:
            self.set_sample_rate(MAX30105_SAMPLERATE_50)
        elif sample_rate < 200:
            self.set_sample_rate(MAX30105_SAMPLERATE_100)
        elif sample_rate < 400:
            self.set_sample_rate(MAX30105_SAMPLERATE_200)
        elif sample_rate < 800:
            self.set_sample_rate(MAX30105_SAMPLERATE_400)
        elif sample_rate < 1000:
            self.set_sample_rate(MAX30105_SAMPLERATE_800)
        elif sample_rate < 1600:
            self.set_sample_rate(MAX30105_SAMPLERATE_1000)
        elif sample_rate < 3200:
            self.set_sample_rate(MAX30105_SAMPLERATE_1600)
        else:
            self.set_sample_rate(MAX30105_SAMPLERATE_3200)

        # Pulse width
        if pulse_width < 118:
            self.set_pulse_width(MAX30105_PULSEWIDTH_69)
        elif pulse_width < 215:
            self.set_pulse_width(MAX30105_PULSEWIDTH_118)
        elif pulse_width < 411:
            self.set_pulse_width(MAX30105_PULSEWIDTH_215)
        else:
            self.set_pulse_width(MAX30105_PULSEWIDTH_411)

        # LED amplitudes
        self.set_pulse_amplitude_red(power_level)
        self.set_pulse_amplitude_ir(power_level)
        self.set_pulse_amplitude_green(power_level)
        self.set_pulse_amplitude_proximity(power_level)

        # Multi-LED slot assignments
        self.enable_slot(1, SLOT_RED_LED)
        if led_mode > 1:
            self.enable_slot(2, SLOT_IR_LED)
        if led_mode > 2:
            self.enable_slot(3, SLOT_GREEN_LED)

        self.clear_fifo()

    # ------------------------------------------------------------------
    # Data collection
    # ------------------------------------------------------------------

    def available(self):
        """Return how many new samples are in the circular buffer."""
        number_of_samples = self._sense_head - self._sense_tail
        if number_of_samples < 0:
            number_of_samples += STORAGE_SIZE
        return number_of_samples

    def get_red(self):
        """Return the most recent Red value (blocks up to 250 ms)."""
        if self.safe_check(250):
            return self._sense_red[self._sense_head]
        return 0

    def get_ir(self):
        """Return the most recent IR value (blocks up to 250 ms)."""
        if self.safe_check(250):
            return self._sense_ir[self._sense_head]
        return 0

    def get_green(self):
        """Return the most recent Green value (blocks up to 250 ms)."""
        if self.safe_check(250):
            return self._sense_green[self._sense_head]
        return 0

    def get_fifo_red(self):
        return self._sense_red[self._sense_tail]

    def get_fifo_ir(self):
        return self._sense_ir[self._sense_tail]

    def get_fifo_green(self):
        return self._sense_green[self._sense_tail]

    def next_sample(self):
        """Advance the tail pointer of the circular buffer."""
        if self.available():
            self._sense_tail = (self._sense_tail + 1) % STORAGE_SIZE

    def check(self):
        """Poll sensor FIFO and fill internal circular buffer.
        Returns the number of new samples read."""
        read_ptr  = self.get_read_pointer()
        write_ptr = self.get_write_pointer()

        number_of_samples = 0
        if read_ptr == write_ptr:
            return 0

        number_of_samples = write_ptr - read_ptr
        if number_of_samples < 0:
            number_of_samples += 32

        bytes_to_read = number_of_samples * self.active_leds * 3

        # Point the sensor to the FIFO data register
        self._i2c.writeto(self._i2caddr, bytes([MAX30105_FIFODATA]))

        # Read in chunks (I2C buffer limit on some platforms is 32 bytes)
        I2C_BUFFER_LENGTH = 32
        bytes_left = bytes_to_read

        while bytes_left > 0:
            to_get = bytes_left
            if to_get > I2C_BUFFER_LENGTH:
                to_get = I2C_BUFFER_LENGTH - (I2C_BUFFER_LENGTH % (self.active_leds * 3))

            bytes_left -= to_get
            raw = self._i2c.readfrom(self._i2caddr, to_get)

            idx = 0
            while idx < len(raw):
                self._sense_head = (self._sense_head + 1) % STORAGE_SIZE

                # Red (3 bytes, MSB first, only lower 18 bits valid)
                temp = (raw[idx] << 16) | (raw[idx+1] << 8) | raw[idx+2]
                temp &= 0x3FFFF
                self._sense_red[self._sense_head] = temp
                idx += 3

                if self.active_leds > 1:
                    temp = (raw[idx] << 16) | (raw[idx+1] << 8) | raw[idx+2]
                    temp &= 0x3FFFF
                    self._sense_ir[self._sense_head] = temp
                    idx += 3

                if self.active_leds > 2:
                    temp = (raw[idx] << 16) | (raw[idx+1] << 8) | raw[idx+2]
                    temp &= 0x3FFFF
                    self._sense_green[self._sense_head] = temp
                    idx += 3

        return number_of_samples

    def safe_check(self, max_time_ms):
        """Poll for new data, give up after max_time_ms milliseconds.
        Returns True if new data found, False on timeout."""
        mark = time.ticks_ms()
        while True:
            if time.ticks_diff(time.ticks_ms(), mark) > max_time_ms:
                return False
            if self.check() > 0:
                return True
            time.sleep_ms(1)

    # ------------------------------------------------------------------
    # Low-level I2C helpers
    # ------------------------------------------------------------------

    def _read_register8(self, reg):
        self._i2c.writeto(self._i2caddr, bytes([reg]))
        data = self._i2c.readfrom(self._i2caddr, 1)
        return data[0]

    def _write_register8(self, reg, value):
        self._i2c.writeto(self._i2caddr, bytes([reg, value]))

    def _bit_mask(self, reg, mask, thing):
        original = self._read_register8(reg)
        original &= mask
        self._write_register8(reg, original | thing)

    # ------------------------------------------------------------------
    # Convenience aliases (camelCase ↔ snake_case)
    # ------------------------------------------------------------------
    def getRed(self):   return self.get_red()
    def getIR(self):    return self.get_ir()
    def getGreen(self): return self.get_green()
    def getFIFORed(self):   return self.get_fifo_red()
    def getFIFOIR(self):    return self.get_fifo_ir()
    def getFIFOGreen(self): return self.get_fifo_green()
    def nextSample(self):   return self.next_sample()
    def safeCheck(self, ms): return self.safe_check(ms)
    def softReset(self):    return self.soft_reset()
    def shutDown(self):     return self.shut_down()
    def wakeUp(self):       return self.wake_up()
    def clearFIFO(self):    return self.clear_fifo()
    def getWritePointer(self): return self.get_write_pointer()
    def getReadPointer(self):  return self.get_read_pointer()
    def readTemperature(self): return self.read_temperature()
    def readTemperatureF(self): return self.read_temperature_f()
    def getRevisionID(self):   return self.get_revision_id()
    def readPartID(self):      return self.read_part_id()
