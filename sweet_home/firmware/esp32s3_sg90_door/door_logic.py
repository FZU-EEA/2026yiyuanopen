try:
    from time import ticks_diff
except ImportError:
    # CPython fallback used by the desktop unit tests.
    def ticks_diff(now_ms, previous_ms):
        return now_ms - previous_ms


TARGET_CLOSED = 0
TARGET_OPEN = 1

STATE_CLOSED = "CLOSED"
STATE_OPENING = "OPENING"
STATE_OPEN = "OPEN"
STATE_CLOSING = "CLOSING"
STATE_STOPPED = "STOPPED"


def angle_to_pulse_ns(angle, min_pulse_us=600, max_pulse_us=2400):
    angle = max(0, min(180, angle))
    pulse_us = min_pulse_us + (
        (max_pulse_us - min_pulse_us) * angle // 180
    )
    return pulse_us * 1000


class DebouncedInput:
    def __init__(self, debounce_ms):
        self.debounce_ms = debounce_ms
        self.stable_high = False
        self.last_raw_high = False
        self.raw_changed_at_ms = 0
        self.initialized = False

    def reset(self, raw_high, now_ms):
        raw_high = bool(raw_high)
        self.stable_high = raw_high
        self.last_raw_high = raw_high
        self.raw_changed_at_ms = now_ms
        self.initialized = True

    def update(self, raw_high, now_ms):
        raw_high = bool(raw_high)

        if not self.initialized:
            self.reset(raw_high, now_ms)
            return False

        if raw_high != self.last_raw_high:
            self.last_raw_high = raw_high
            self.raw_changed_at_ms = now_ms

        if (
            raw_high != self.stable_high
            and ticks_diff(now_ms, self.raw_changed_at_ms) >= self.debounce_ms
        ):
            self.stable_high = raw_high
            return self.stable_high

        return False

    def is_high(self):
        return self.stable_high


class DoorMotion:
    def __init__(self, closed_angle, open_angle, step_degrees):
        if step_degrees <= 0:
            raise ValueError("step_degrees must be greater than zero")
        if not 0 <= closed_angle <= 180:
            raise ValueError("closed_angle must be between 0 and 180")
        if not 0 <= open_angle <= 180:
            raise ValueError("open_angle must be between 0 and 180")
        if closed_angle == open_angle:
            raise ValueError("open and closed angles must be different")

        self.closed_angle = closed_angle
        self.open_angle = open_angle
        self.step_degrees = step_degrees
        self.current_angle = closed_angle
        self.target_angle = closed_angle
        self.state = STATE_CLOSED

    def request(self, target):
        if target == TARGET_OPEN:
            requested_angle = self.open_angle
            moving_state = STATE_OPENING
            arrived_state = STATE_OPEN
        elif target == TARGET_CLOSED:
            requested_angle = self.closed_angle
            moving_state = STATE_CLOSING
            arrived_state = STATE_CLOSED
        else:
            raise ValueError("unknown door target")

        if self.is_moving() and self.target_angle == requested_angle:
            return False

        if self.current_angle == requested_angle:
            self.target_angle = requested_angle
            self.state = arrived_state
            return False

        self.target_angle = requested_angle
        self.state = moving_state
        return True

    def step(self):
        if not self.is_moving():
            return False

        if self.current_angle < self.target_angle:
            self.current_angle += self.step_degrees
            if self.current_angle >= self.target_angle:
                self.current_angle = self.target_angle
                self._mark_arrived()
        else:
            self.current_angle -= self.step_degrees
            if self.current_angle <= self.target_angle:
                self.current_angle = self.target_angle
                self._mark_arrived()

        return True

    def stop(self):
        if self.is_moving():
            self.target_angle = self.current_angle
            self.state = STATE_STOPPED

    def is_moving(self):
        return self.state == STATE_OPENING or self.state == STATE_CLOSING

    def _mark_arrived(self):
        if self.current_angle == self.open_angle:
            self.state = STATE_OPEN
        else:
            self.state = STATE_CLOSED
