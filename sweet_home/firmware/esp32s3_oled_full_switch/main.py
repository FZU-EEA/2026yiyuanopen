from machine import Pin, SoftI2C
import time

from ssd1306 import SSD1306_I2C


# Confirm that GPIO8 and GPIO9 are exposed on the exact ESP32-S3 board.
OLED_SDA_PIN = 8
OLED_SCL_PIN = 9
OLED_WIDTH = 128
OLED_HEIGHT = 64
OLED_ADDRESSES = (0x3C, 0x3D)

OLED_ON_INPUT_PIN = 5
OLED_OFF_INPUT_PIN = 6
DEBOUNCE_MS = 40
I2C_FREQUENCY_HZ = 400_000

COMMAND_NONE = 0
COMMAND_ON = 1
COMMAND_OFF = 2
COMMAND_CONFLICT = 3
COMMAND_REARMED = 4


class DebouncedInput:
    def __init__(self, gpio, debounce_ms, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        self.debounce_ms = debounce_ms
        raw_high = self.pin.value() == 1
        self.stable_high = raw_high
        self.last_raw_high = raw_high
        self.raw_changed_at_ms = now_ms

    def update(self, now_ms):
        raw_high = self.pin.value() == 1
        rose = False

        if raw_high != self.last_raw_high:
            self.last_raw_high = raw_high
            self.raw_changed_at_ms = now_ms

        if (
            raw_high != self.stable_high
            and time.ticks_diff(now_ms, self.raw_changed_at_ms)
            >= self.debounce_ms
        ):
            self.stable_high = raw_high
            rose = self.stable_high

        return rose

    def is_high(self):
        return self.stable_high


class InputArbiter:
    def __init__(self):
        self.conflict_latched = False

    def update(self, on_high, off_high, on_rose, off_rose):
        if on_high and off_high:
            if not self.conflict_latched:
                self.conflict_latched = True
                return COMMAND_CONFLICT
            return COMMAND_NONE

        if self.conflict_latched:
            if not on_high and not off_high:
                self.conflict_latched = False
                return COMMAND_REARMED
            return COMMAND_NONE

        if on_rose:
            return COMMAND_ON
        if off_rose:
            return COMMAND_OFF
        return COMMAND_NONE


def find_oled_address(i2c, addresses=OLED_ADDRESSES):
    """Return the first supported SSD1306 address found on the I2C bus."""
    found = i2c.scan()
    for address in addresses:
        if address in found:
            return address
    raise OSError("SSD1306 not found at 0x3C or 0x3D; scan={}".format(found))


class OledDisplay:
    def __init__(self, sda_gpio, scl_gpio):
        self.i2c = SoftI2C(
            sda=Pin(sda_gpio),
            scl=Pin(scl_gpio),
            freq=I2C_FREQUENCY_HZ,
        )
        self.address = find_oled_address(self.i2c)
        self.display = SSD1306_I2C(
            OLED_WIDTH,
            OLED_HEIGHT,
            self.i2c,
            addr=self.address,
        )
        self.is_on = False
        self.turn_off()
        print("SSD1306 ready at 0x{:02X}".format(self.address))

    def turn_on(self):
        self.display.fill(1)
        self.display.show()
        self.is_on = True
        print("OLED FULL ON")

    def turn_off(self):
        self.display.fill(0)
        self.display.show()
        self.is_on = False
        print("OLED FULL OFF")


def main():
    print("ESP32-S3 OLED full-screen controller starting")
    now_ms = time.ticks_ms()
    on_input = DebouncedInput(OLED_ON_INPUT_PIN, DEBOUNCE_MS, now_ms)
    off_input = DebouncedInput(OLED_OFF_INPUT_PIN, DEBOUNCE_MS, now_ms)
    oled = OledDisplay(OLED_SDA_PIN, OLED_SCL_PIN)
    arbiter = InputArbiter()

    print("GPIO5 HIGH pulse: full ON; GPIO6 HIGH pulse: full OFF")

    while True:
        now_ms = time.ticks_ms()
        on_rose = on_input.update(now_ms)
        off_rose = off_input.update(now_ms)

        command = arbiter.update(
            on_input.is_high(),
            off_input.is_high(),
            on_rose,
            off_rose,
        )

        if command == COMMAND_ON:
            oled.turn_on()
        elif command == COMMAND_OFF:
            oled.turn_off()
        elif command == COMMAND_CONFLICT:
            print("INPUT CONFLICT: GPIO5 and GPIO6 are both HIGH")
        elif command == COMMAND_REARMED:
            print("Input conflict cleared; controls re-armed")

        time.sleep_ms(2)


if __name__ == "__main__":
    main()
