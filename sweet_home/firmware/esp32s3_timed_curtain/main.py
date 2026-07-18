from machine import Pin, PWM
import time
import netmqtt   # BLE 配网 + 自动连 114 云端 MQTT(命令控制 + 状态上报)


# Only edit these values for the no-limit-switch TT motor test.
MOTOR_PWM_GPIO = 4
MOTOR_IN1_GPIO = 7
MOTOR_IN2_GPIO = 8
MOTOR_STBY_GPIO = 9
FORWARD_TRIGGER_GPIO = 6
REVERSE_TRIGGER_GPIO = 5
FORWARD_RUN_MS = 3000
REVERSE_RUN_MS = 3000
MOTOR_PWM_FREQUENCY_HZ = 20_000
MOTOR_DUTY_U16 = 22500
MOTOR_STOP_MODE = "COAST"  # COAST = free stop, BRAKE = short brake
INITIAL_CURTAIN_POSITION = "UNKNOWN"
ENFORCE_OPEN_CLOSE_ALTERNATION = True  # True = open/close must alternate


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
    def __init__(self, pwm_gpio, in1_gpio, in2_gpio, stby_gpio):
        self.pwm_pin = Pin(pwm_gpio, Pin.OUT, value=0)
        self.in1 = Pin(in1_gpio, Pin.OUT, value=0)
        self.in2 = Pin(in2_gpio, Pin.OUT, value=0)
        self.stby = Pin(stby_gpio, Pin.OUT, value=0)
        self.pwm = PWM(
            self.pwm_pin,
            freq=MOTOR_PWM_FREQUENCY_HZ,
            duty_u16=0,
        )
        self.mode = None
        self.deadline_ms = None
        self.stop()

    def request(self, mode, duration_ms, duty_u16, now_ms):
        if self.is_busy():
            print("Motor busy: ignored {} request".format(
                self._mode_name(mode),
            ))
            return False

        if (
            mode not in (_FORWARD, _REVERSE)
            or duration_ms <= 0
            or duty_u16 <= 0
            or duty_u16 > 65535
        ):
            self.stop()
            return False

        return self._start(mode, duration_ms, duty_u16, now_ms)

    def is_busy(self):
        return self.mode in (_FORWARD, _REVERSE)

    def _start(self, mode, duration_ms, duty_u16, now_ms):
        self.stby.value(1)
        if mode == _FORWARD:
            self.in1.value(0)
            self.in2.value(1)
            label = "FORWARD"
        else:
            self.in1.value(1)
            self.in2.value(0)
            label = "REVERSE"

        self._write_duty_u16(duty_u16)
        self.mode = mode
        self.deadline_ms = time.ticks_add(now_ms, duration_ms)
        print("Motor mode={}, run={}ms, duty_u16={}".format(
            label,
            duration_ms,
            duty_u16,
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
        self._write_stop_outputs()
        self.mode = _STOP
        self.deadline_ms = None
        if not already_stopped:
            print("Motor mode=STOP, mode={}".format(MOTOR_STOP_MODE))

    def _write_stop_outputs(self):
        stop_mode = MOTOR_STOP_MODE.upper()
        if stop_mode == "BRAKE":
            self.stby.value(1)
            self.in1.value(1)
            self.in2.value(1)
            self._write_duty_u16(65535)
            return

        self._write_duty_u16(0)
        self.in1.value(0)
        self.in2.value(0)
        self.stby.value(0)

    @staticmethod
    def _mode_name(mode):
        return "FORWARD" if mode == _FORWARD else "REVERSE"

    def _write_duty_u16(self, duty_u16):
        try:
            self.pwm.duty_u16(duty_u16)
        except RuntimeError as exc:
            if "inactive" not in str(exc).lower():
                raise
            self.pwm = PWM(
                self.pwm_pin,
                freq=MOTOR_PWM_FREQUENCY_HZ,
                duty_u16=0,
            )
            self.pwm.duty_u16(duty_u16)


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
        if not ENFORCE_OPEN_CLOSE_ALTERNATION:
            return action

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
    motor = TimedMotor(
        MOTOR_PWM_GPIO,
        MOTOR_IN1_GPIO,
        MOTOR_IN2_GPIO,
        MOTOR_STBY_GPIO,
    )
    curtain = CurtainStateMachine(INITIAL_CURTAIN_POSITION)
    now_ms = time.ticks_ms()
    forward_trigger = DebouncedTrigger(FORWARD_TRIGGER_GPIO, now_ms)
    reverse_trigger = DebouncedTrigger(REVERSE_TRIGGER_GPIO, now_ms)

    # ── 联网:后端(客厅·窗帘)ON/OPEN=开、OFF/CLOSE=关、STOP=停;与本地触发等效,不改原逻辑 ──
    def on_cmd(c):
        t = time.ticks_ms(); u = c.strip().upper()
        if u in ("ON", "OPEN"):
            if curtain.position != _CURTAIN_OPEN:
                motor.request(_FORWARD, FORWARD_RUN_MS, MOTOR_DUTY_U16, t)
        elif u in ("OFF", "CLOSE", "CLOSED"):
            if curtain.position != _CURTAIN_CLOSED:
                motor.request(_REVERSE, REVERSE_RUN_MS, MOTOR_DUTY_U16, t)
        elif u == "STOP":
            motor.stop()
    net = netmqtt.Net("curtain", on_cmd, loc="living")
    net.start()
    _last_pub = [None]
    def pub_state():                            # 状态回传:OPEN→ON, CLOSED→OFF(tasmota,后端解码)
        p = curtain.position
        s = "ON" if p == _CURTAIN_OPEN else ("OFF" if p == _CURTAIN_CLOSED else None)
        if s is not None and s != _last_pub[0]:
            _last_pub[0] = s; net.publish(s)
    pub_state()

    print("No-limit-switch TB6612 timed curtain controller")
    print("Curtain initial position={}".format(curtain.position_name()))
    print("TB6612 PWMA=GPIO{}, AIN1=GPIO{}, AIN2=GPIO{}, STBY=GPIO{}".format(
        MOTOR_PWM_GPIO,
        MOTOR_IN1_GPIO,
        MOTOR_IN2_GPIO,
        MOTOR_STBY_GPIO,
    ))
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
                MOTOR_DUTY_U16,
                now_ms,
            )
        elif action == _REVERSE:
            motor.request(
                _REVERSE,
                REVERSE_RUN_MS,
                MOTOR_DUTY_U16,
                now_ms,
            )
        net.tick()
        pub_state()
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
