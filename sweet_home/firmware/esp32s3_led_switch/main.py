from machine import Pin
import time
import netmqtt   # BLE 配网 + 自动连 114 云端 MQTT(命令控制 + 状态上报)


LED_PIN = 4
LED_ON_INPUT_PIN = 5
LED_OFF_INPUT_PIN = 6
DEBOUNCE_MS = 40


class DebouncedInput:
    def __init__(self, gpio, debounce_ms, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        raw_high = self.pin.value() == 1
        self.stable_high = raw_high
        self.last_raw_high = raw_high
        self.raw_changed_at_ms = now_ms
        self.debounce_ms = debounce_ms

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


class ExternalLed:
    def __init__(self, gpio):
        self.pin = Pin(gpio, Pin.OUT, value=0)
        self.on = False

    def turn_on(self):
        if not self.on:
            self.pin.value(1)
            self.on = True
            print("LED ON")

    def turn_off(self):
        if self.on:
            self.pin.value(0)
            self.on = False
            print("LED OFF")


def main():
    print("ESP32-S3 external LED controller starting")
    now_ms = time.ticks_ms()
    on_input = DebouncedInput(LED_ON_INPUT_PIN, DEBOUNCE_MS, now_ms)
    off_input = DebouncedInput(LED_OFF_INPUT_PIN, DEBOUNCE_MS, now_ms)
    led = ExternalLed(LED_PIN)
    conflict_latched = False

    # ── 联网:后端(客厅·灯)下发 ON/OFF,与本地按键等效 ──
    def on_cmd(c):
        u = c.strip().upper()
        if u in ("ON", "1"):
            led.turn_on(); net.publish("ON")
        elif u in ("OFF", "0"):
            led.turn_off(); net.publish("OFF")
    net = netmqtt.Net("led", on_cmd, loc="living")
    net.start()
    net.publish("ON" if led.on else "OFF")

    print("GPIO5 HIGH pulse turns LED on; GPIO6 HIGH pulse turns LED off")

    while True:
        now_ms = time.ticks_ms()
        on_rose = on_input.update(now_ms)
        off_rose = off_input.update(now_ms)

        if on_input.is_high() and off_input.is_high():
            if not conflict_latched:
                conflict_latched = True
                print("INPUT CONFLICT: GPIO5 and GPIO6 are both HIGH")
        elif conflict_latched:
            if not on_input.is_high() and not off_input.is_high():
                conflict_latched = False
                print("Input conflict cleared; controls re-armed")
        elif on_rose:
            led.turn_on(); net.publish("ON")
        elif off_rose:
            led.turn_off(); net.publish("OFF")

        net.tick()
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
