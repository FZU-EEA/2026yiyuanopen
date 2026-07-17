from machine import Pin, PWM
import time


# Only edit these values for the no-limit-switch motor test.
SERVO_GPIO = 4
FORWARD_TRIGGER_GPIO = 5
REVERSE_TRIGGER_GPIO = 6
FORWARD_RUN_MS = 3500
REVERSE_RUN_MS = 3000
STOP_PULSE_US = 1450
FORWARD_SPEED_OFFSET_US = 175
REVERSE_SPEED_OFFSET_US = 175
INITIAL_CURTAIN_POSITION = "UNKNOWN"


_PWM_FREQUENCY_HZ = 50
_DEBOUNCE_MS = 40

_STOP = 0
_FORWARD = 1
_REVERSE = 2

_CURTAIN_UNKNOWN = 0
_CURTAIN_OPEN = 1
_CURTAIN_CLOSED = 2


class DebouncedTrigger:
    def __init__(self, gpio, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        raw_high = self.pin.value() == 1
        self._raw_high = raw_high
        self._stable_high = raw_high
        self._raw_changed_at_ms = now_ms
        self._armed = not raw_high

    def poll(self, now_ms):
        raw_high = self.pin.value() == 1
        if raw_high != self._raw_high:
            self._raw_high = raw_high
            self._raw_changed_at_ms = now_ms

        if (
            raw_high == self._stable_high
            or time.ticks_diff(now_ms, self._raw_changed_at_ms) < _DEBOUNCE_MS
        ):
            return False

        self._stable_high = raw_high
        if not raw_high:
            self._armed = True
            return False

        if self._armed:
            self._armed = False
            return True
        return False

    def is_high(self):
        return self._stable_high

    def require_release(self, now_ms):
        self._raw_high = self.pin.value() == 1
        self._stable_high = True
        self._raw_changed_at_ms = now_ms
        self._armed = False


class TimedMotor:
    def __init__(self, signal_gpio):
        self.pin = Pin(signal_gpio, Pin.OUT, value=0)
        self.pwm = PWM(
            self.pin,
            freq=_PWM_FREQUENCY_HZ,
            duty_u16=0,
        )
        self.mode = None
        self.deadline_ms = None
        self.stop()

    def request(self, mode, duration_ms, speed_offset_us, now_ms):
        if self.is_busy():
            print("Motor busy: ignored {} request".format(
                self._mode_name(mode),
            ))
            return False

        if (
            mode not in (_FORWARD, _REVERSE)
            or duration_ms <= 0
            or speed_offset_us <= 0
        ):
            self.stop()
            return False

        return self._start(mode, duration_ms, speed_offset_us, now_ms)

    def is_busy(self):
        return self.mode in (_FORWARD, _REVERSE)

    def _start(self, mode, duration_ms, speed_offset_us, now_ms):
        if mode == _FORWARD:
            pulse_us = STOP_PULSE_US + speed_offset_us
            label = "FORWARD"
        else:
            pulse_us = STOP_PULSE_US - speed_offset_us
            label = "REVERSE"

        if pulse_us <= 0:
            self.stop()
            return False

        self._write_pulse_us(pulse_us)
        self.mode = mode
        self.deadline_ms = time.ticks_add(now_ms, duration_ms)
        print("Motor mode={}, run={}ms, pulse={}us".format(
            label,
            duration_ms,
            pulse_us,
        ))
        return True

    def update(self, now_ms):
        if (
            self.deadline_ms is not None
            and time.ticks_diff(now_ms, self.deadline_ms) >= 0
        ):
            completed_mode = self.mode
            self.stop()
            return completed_mode
        return None

    def stop(self):
        already_stopped = (
            self.mode == _STOP
            and self.deadline_ms is None
        )
        if already_stopped:
            return
        self._write_pulse_us(STOP_PULSE_US)
        self.mode = _STOP
        self.deadline_ms = None
        print("Motor mode=STOP, pulse={}us".format(STOP_PULSE_US))

    @staticmethod
    def _mode_name(mode):
        return "FORWARD" if mode == _FORWARD else "REVERSE"

    def _write_pulse_us(self, pulse_us):
        pulse_ns = pulse_us * 1000
        try:
            self.pwm.duty_ns(pulse_ns)
        except RuntimeError as exc:
            if "inactive" not in str(exc).lower():
                raise
            self.pwm = PWM(
                self.pin,
                freq=_PWM_FREQUENCY_HZ,
                duty_u16=0,
            )
            self.pwm.duty_ns(pulse_ns)


def select_action(
    forward_high,
    reverse_high,
    forward_triggered,
    reverse_triggered,
    motor_busy=False,
):
    if motor_busy:
        return None
    if forward_high and reverse_high:
        return _STOP
    if forward_triggered and reverse_triggered:
        return _STOP
    if forward_triggered:
        return _FORWARD
    if reverse_triggered:
        return _REVERSE
    return None


class CurtainStateMachine:
    def __init__(self, initial_position):
        positions = {
            "UNKNOWN": _CURTAIN_UNKNOWN,
            "OPEN": _CURTAIN_OPEN,
            "CLOSED": _CURTAIN_CLOSED,
        }
        try:
            self.position = positions[initial_position.upper()]
        except (AttributeError, KeyError):
            raise ValueError(
                "INITIAL_CURTAIN_POSITION must be UNKNOWN, OPEN, or CLOSED"
            )

    def select_action(
        self,
        forward_high,
        reverse_high,
        forward_triggered,
        reverse_triggered,
        motor_busy,
    ):
        action = select_action(
            forward_high,
            reverse_high,
            forward_triggered,
            reverse_triggered,
            motor_busy,
        )
        if action == _FORWARD and self.position == _CURTAIN_OPEN:
            print("Curtain already OPEN: ignored OPEN request")
            return None
        if action == _REVERSE and self.position == _CURTAIN_CLOSED:
            print("Curtain already CLOSED: ignored CLOSE request")
            return None
        return action

    def complete(self, motor_mode):
        if motor_mode == _FORWARD:
            self.position = _CURTAIN_OPEN
        elif motor_mode == _REVERSE:
            self.position = _CURTAIN_CLOSED
        else:
            return
        print("Curtain position={}".format(self.position_name()))

    def position_name(self):
        if self.position == _CURTAIN_OPEN:
            return "OPEN"
        if self.position == _CURTAIN_CLOSED:
            return "CLOSED"
        return "UNKNOWN"


def main():
    # Make STOP the first hardware command issued by the program.
    motor = TimedMotor(SERVO_GPIO)
    curtain = CurtainStateMachine(INITIAL_CURTAIN_POSITION)
    now_ms = time.ticks_ms()
    forward_trigger = DebouncedTrigger(FORWARD_TRIGGER_GPIO, now_ms)
    reverse_trigger = DebouncedTrigger(REVERSE_TRIGGER_GPIO, now_ms)

    print("No-limit-switch timed motor controller")
    print("Curtain initial position={}".format(curtain.position_name()))
    print("GPIO{} -> FORWARD {}ms".format(
        FORWARD_TRIGGER_GPIO,
        FORWARD_RUN_MS,
    ))
    print("GPIO{} -> REVERSE {}ms".format(
        REVERSE_TRIGGER_GPIO,
        REVERSE_RUN_MS,
    ))

    while True:
        now_ms = time.ticks_ms()
        was_busy = motor.is_busy()
        completed_mode = motor.update(now_ms)
        if completed_mode is not None:
            curtain.complete(completed_mode)
        if was_busy and not motor.is_busy():
            forward_trigger.require_release(now_ms)
            reverse_trigger.require_release(now_ms)

        forward_triggered = forward_trigger.poll(now_ms)
        reverse_triggered = reverse_trigger.poll(now_ms)

        action = curtain.select_action(
            forward_trigger.is_high(),
            reverse_trigger.is_high(),
            forward_triggered,
            reverse_triggered,
            motor.is_busy(),
        )

        if action == _STOP:
            motor.stop()
        elif action == _FORWARD:
            motor.request(
                _FORWARD,
                FORWARD_RUN_MS,
                FORWARD_SPEED_OFFSET_US,
                now_ms,
            )
        elif action == _REVERSE:
            motor.request(
                _REVERSE,
                REVERSE_RUN_MS,
                REVERSE_SPEED_OFFSET_US,
                now_ms,
            )
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
