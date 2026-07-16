from machine import Pin, PWM
import time
import netmqtt   # BLE 配网 + 自动连 114 云端 MQTT(命令控制 + 状态上报)


SERVO_PIN = 4
FORWARD_INPUT_PIN = 5
REVERSE_INPUT_PIN = 6

SERVO_FREQUENCY_HZ = 50
STOP_PULSE_US = 1500
FORWARD_PULSE_US = 1700
REVERSE_PULSE_US = 1300
DEBOUNCE_MS = 40

MODE_STOP = 0
MODE_FORWARD = 1
MODE_REVERSE = 2


class DebouncedLevel:
    def __init__(self, gpio, debounce_ms, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        raw_high = self.pin.value() == 1
        self.stable_high = raw_high
        self.last_raw_high = raw_high
        self.raw_changed_at_ms = now_ms
        self.debounce_ms = debounce_ms

    def update(self, now_ms):
        raw_high = self.pin.value() == 1
        if raw_high != self.last_raw_high:
            self.last_raw_high = raw_high
            self.raw_changed_at_ms = now_ms

        if (
            raw_high != self.stable_high
            and time.ticks_diff(now_ms, self.raw_changed_at_ms)
            >= self.debounce_ms
        ):
            self.stable_high = raw_high
            return True

        return False

    def is_high(self):
        return self.stable_high


class ContinuousServo:
    def __init__(self, gpio):
        self.pin = Pin(gpio, Pin.OUT, value=0)
        self.pwm = None
        self.mode = None

    def set_mode(self, mode):
        if mode == MODE_FORWARD:
            pulse_us = FORWARD_PULSE_US
            label = "FORWARD"
        elif mode == MODE_REVERSE:
            pulse_us = REVERSE_PULSE_US
            label = "REVERSE"
        else:
            mode = MODE_STOP
            pulse_us = STOP_PULSE_US
            label = "STOP"

        if mode == self.mode:
            return

        self._write_pulse_us(pulse_us)
        self.mode = mode
        print("Servo mode={}, pulse={}us".format(label, pulse_us))

    def _write_pulse_us(self, pulse_us):
        pulse_ns = pulse_us * 1000
        if self.pwm is None:
            self._start_pwm(pulse_ns)
            return

        try:
            self.pwm.duty_ns(pulse_ns)
        except RuntimeError as exc:
            if "inactive" not in str(exc).lower():
                raise
            self.pwm = None
            self._start_pwm(pulse_ns)

    def _start_pwm(self, pulse_ns):
        # Activate the ESP32 PWM timer before setting duty_ns.
        self.pwm = PWM(
            self.pin,
            freq=SERVO_FREQUENCY_HZ,
            duty_u16=0,
        )
        self.pwm.duty_ns(pulse_ns)


def select_mode(forward_high, reverse_high):
    if forward_high and not reverse_high:
        return MODE_FORWARD
    if reverse_high and not forward_high:
        return MODE_REVERSE
    return MODE_STOP


def main():
    print("ESP32-S3 continuous-rotation servo controller starting")
    now_ms = time.ticks_ms()
    forward_input = DebouncedLevel(FORWARD_INPUT_PIN, DEBOUNCE_MS, now_ms)
    reverse_input = DebouncedLevel(REVERSE_INPUT_PIN, DEBOUNCE_MS, now_ms)
    servo = ContinuousServo(SERVO_PIN)
    servo.set_mode(MODE_STOP)

    # ── 联网:云端命令 forward/reverse/stop,与本地按键等效 ──
    _NAME = {MODE_STOP: "stop", MODE_FORWARD: "forward", MODE_REVERSE: "reverse"}
    override = [None]      # 云端命令的模式;None=交回本地按键
    def on_cmd(c):
        if c == "forward": override[0] = MODE_FORWARD
        elif c == "reverse": override[0] = MODE_REVERSE
        elif c in ("stop", "off"): override[0] = MODE_STOP
        elif c == "auto": override[0] = None
    net = netmqtt.Net("servo", on_cmd)
    net.start()
    last_mode = [-1]

    print("Hold GPIO5 HIGH for forward; hold GPIO6 HIGH for reverse")
    print("Both LOW or both HIGH stops the servo")

    while True:
        now_ms = time.ticks_ms()
        forward_input.update(now_ms)
        reverse_input.update(now_ms)

        local_mode = select_mode(forward_input.is_high(), reverse_input.is_high())
        # 本地按键一动就收回云端覆盖(本地优先)
        if local_mode != MODE_STOP:
            override[0] = None
        requested_mode = local_mode if override[0] is None else override[0]
        servo.set_mode(requested_mode)
        if requested_mode != last_mode[0]:
            last_mode[0] = requested_mode
            net.publish(_NAME.get(requested_mode, "stop"))

        net.tick()
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
