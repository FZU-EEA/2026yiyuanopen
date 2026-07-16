from machine import Pin, PWM
import time
import netmqtt   # BLE 配网 + 自动连 114 云端 MQTT(命令控制 + 状态上报)

from door_logic import (
    DebouncedInput,
    DoorMotion,
    TARGET_CLOSED,
    TARGET_OPEN,
    angle_to_pulse_ns,
)


# Raw GPIO numbers for a common ESP32-S3 DevKit. Confirm that the actual board
# exposes GPIO4, GPIO5, and GPIO6 before wiring it.
SERVO_PIN = 4
OPEN_INPUT_PIN = 5
CLOSE_INPUT_PIN = 6

CLOSED_ANGLE = 0
OPEN_ANGLE = 90
ANGLE_STEP_DEGREES = 1

DEBOUNCE_MS = 40
SERVO_STEP_INTERVAL_MS = 15
SERVO_HOLD_AFTER_ARRIVAL_MS = 700
DETACH_SERVO_AFTER_ARRIVAL = True

SERVO_FREQUENCY_HZ = 50
SERVO_MIN_PULSE_US = 600
SERVO_MAX_PULSE_US = 2400


class InputChannel:
    def __init__(self, gpio, debounce_ms, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        self.debounce = DebouncedInput(debounce_ms)
        self.debounce.reset(self.pin.value() == 1, now_ms)
        self.rose = False

    def update(self, now_ms):
        self.rose = self.debounce.update(self.pin.value() == 1, now_ms)

    def is_high(self):
        return self.debounce.is_high()


class ServoOutput:
    def __init__(self, gpio):
        self.pin = Pin(gpio, Pin.OUT, value=0)
        self.pwm = None

    def write_angle(self, angle):
        pulse_ns = angle_to_pulse_ns(
            angle,
            SERVO_MIN_PULSE_US,
            SERVO_MAX_PULSE_US,
        )
        if self.pwm is None:
            self._start_pwm(pulse_ns)
        else:
            try:
                self.pwm.duty_ns(pulse_ns)
            except RuntimeError as exc:
                if "inactive" not in str(exc).lower():
                    raise
                self.pwm = None
                self._start_pwm(pulse_ns)

    def _start_pwm(self, pulse_ns):
        # ESP32 MicroPython v1.28 checks duty_ns before the PWM timer is active
        # when duty_ns is passed to the constructor. Start at zero duty first,
        # then set the servo pulse after the timer has been allocated.
        self.pwm = PWM(
            self.pin,
            freq=SERVO_FREQUENCY_HZ,
            duty_u16=0,
        )
        self.pwm.duty_ns(pulse_ns)

    def detach(self):
        if self.pwm is not None:
            self.pwm.deinit()
            self.pwm = None
            self.pin.init(Pin.OUT, value=0)


class DoorController:
    def __init__(self, now_ms):
        self.motion = DoorMotion(
            CLOSED_ANGLE,
            OPEN_ANGLE,
            ANGLE_STEP_DEGREES,
        )
        self.servo = ServoOutput(SERVO_PIN)
        self.last_step_at_ms = now_ms
        self.arrived_at_ms = now_ms
        self.detach_pending = DETACH_SERVO_AFTER_ARRIVAL

        # There is no position feedback, so startup explicitly commands CLOSED.
        self.servo.write_angle(CLOSED_ANGLE)
        print("Startup target=CLOSED, angle={}".format(CLOSED_ANGLE))

    def request_door(self, target, now_ms):
        if not self.motion.request(target):
            print("Ignored request; current state={}".format(self.motion.state))
            return False

        self.servo.write_angle(self.motion.current_angle)
        self.detach_pending = False
        self.last_step_at_ms = now_ms
        print(
            "Door request accepted; state={}, target angle={}".format(
                self.motion.state,
                self.motion.target_angle,
            )
        )
        return True

    def stop_for_conflict(self):
        was_moving = self.motion.is_moving()
        self.motion.stop()
        self.detach_pending = False
        self.servo.detach()

        if was_moving:
            print("Motion stopped at angle={}".format(self.motion.current_angle))

    def update(self, now_ms):
        if self.motion.is_moving() and time.ticks_diff(
            now_ms, self.last_step_at_ms
        ) >= SERVO_STEP_INTERVAL_MS:
            self.last_step_at_ms = now_ms
            self.motion.step()
            self.servo.write_angle(self.motion.current_angle)

            if not self.motion.is_moving():
                self.arrived_at_ms = now_ms
                self.detach_pending = DETACH_SERVO_AFTER_ARRIVAL
                print(
                    "Door arrived; state={}, angle={}".format(
                        self.motion.state,
                        self.motion.current_angle,
                    )
                )

        if self.detach_pending and time.ticks_diff(
            now_ms, self.arrived_at_ms
        ) >= SERVO_HOLD_AFTER_ARRIVAL_MS:
            self.servo.detach()
            self.detach_pending = False
            print("Servo PWM detached to reduce idle current and jitter")


def main():
    print("ESP32-S3 SG90 door controller starting")
    now_ms = time.ticks_ms()

    open_input = InputChannel(OPEN_INPUT_PIN, DEBOUNCE_MS, now_ms)
    close_input = InputChannel(CLOSE_INPUT_PIN, DEBOUNCE_MS, now_ms)
    controller = DoorController(now_ms)
    conflict_latched = False

    # ── 联网:后端(客厅·门)ON=开/OFF=关;也认 open/close ──
    def on_cmd(c):
        u = c.strip().upper(); t = time.ticks_ms()
        if u in ("ON", "OPEN"):
            controller.request_door(TARGET_OPEN, t); net.publish("ON")
        elif u in ("OFF", "CLOSE", "CLOSED"):
            controller.request_door(TARGET_CLOSED, t); net.publish("OFF")
    net = netmqtt.Net("door", on_cmd, loc="living")
    net.start()

    print("GPIO5 HIGH opens; GPIO6 HIGH closes")

    while True:
        now_ms = time.ticks_ms()
        open_input.update(now_ms)
        close_input.update(now_ms)

        if open_input.is_high() and close_input.is_high():
            if not conflict_latched:
                conflict_latched = True
                controller.stop_for_conflict()
                print("INPUT CONFLICT: D5 and D6 are both HIGH; no action")
        elif conflict_latched:
            # Both inputs must return LOW before another command is accepted.
            if not open_input.is_high() and not close_input.is_high():
                conflict_latched = False
                print("Input conflict cleared; controls re-armed")
        elif open_input.rose:
            controller.request_door(TARGET_OPEN, now_ms); net.publish("ON")
        elif close_input.rose:
            controller.request_door(TARGET_CLOSED, now_ms); net.publish("OFF")

        controller.update(now_ms)
        net.tick()
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
