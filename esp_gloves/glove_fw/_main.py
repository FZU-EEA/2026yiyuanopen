# -*- coding: UTF-8 -*-
# _main.py - glove connectivity bring-up for FCM360W (QuecPython v1.12)
#
# What this does today (connectivity skeleton, sensors stubbed):
#   1. (optional) debug WiFi AP
#   2. BLE GATT server via the CLI bridge: unlock -> init -> adv (glove_ble.py)
#   3. once the central subscribes: stream test input frames at RATE_HZ
#   4. 1 Hz status refresh; control commands dispatched to a handler
#
# Deploy: copy glove_fw/*.py to /usr/ ; this file runs automatically as _main.py.
# Hardware prerequisite: the two UART bridge wires (spec 22 section 1.2):
#   J2-5 (UART2 TX) -> J1-2 (UART0 RX)   [unplug while CH342 USB debugging!]
#   J1-3 (UART0 TX) -> J2-4 (UART2 RX)

import utime

from usr import glove_frame as gf
from usr.glove_ble import BleCli
from usr.glove_sensors import Sensors

# ---------------- configuration ----------------
HAND = 0                 # 0 = glove_L, 1 = glove_R  (only difference between gloves)
DEV_NAME = 'glove_L' if HAND == 0 else 'glove_R'
RATE_HZ = 25             # input frame rate; raise to 50 after the throughput test
ENABLE_DEBUG_AP = False  # True = also start the bench-debug WiFi AP
FW_VER = 1

state = {
    'rate_hz': RATE_HZ,
    'streaming_paused': False,
    # On-device judged (calib + hysteresis) + raw IMU: bend[i] is already the
    # final 0/1000 decision, so FLAG_CALIBRATED tells the A7Z not to re-normalise.
    'flags': gf.FLAG_IMU_OK | gf.FLAG_CALIBRATED,
}


def on_control(hex_payload):
    """Central -> glove commands (spec 21 section 7, hex-ASCII transport)."""
    cmd, args = gf.parse_control(hex_payload)
    if cmd is None:
        print('[ctl] bad payload:', hex_payload)
        return
    print('[ctl] cmd=0x%02x args=%s' % (cmd, args))
    if cmd == gf.CMD_SET_RATE and len(args) >= 1:
        hz = args[0]
        if 20 <= hz <= 100:
            state['rate_hz'] = hz
    elif cmd == gf.CMD_SLEEP:
        state['streaming_paused'] = True
    elif cmd == gf.CMD_WAKE:
        state['streaming_paused'] = False
    elif cmd == gf.CMD_HAPTIC:
        pass   # TODO: PWM motor (pin from GPIO 6-10/12-16/19 pool)
    elif cmd in (gf.CMD_CALIB_BEND_START, gf.CMD_CALIB_CAPTURE_OPEN,
                 gf.CMD_CALIB_CAPTURE_FIST):
        pass   # TODO: wire to sensors module calibration (spec 22 section 2.5)
    elif cmd == gf.CMD_ZERO_IMU:
        pass   # fusion lives on the A7Z; only aux-baseline reset here
    # CMD_SET_RAW_IMU intentionally ignored: raw variant is always on


def read_sensors_stub(t):
    """Placeholder until the sensors module lands (spec 22 section 2).
    Produces a finger-wave so the A7Z side has something visible to parse."""
    bend = []
    for i in range(5):
        v = 500 + ((t * 40 + i * 200) % 1000) - 500   # integer triangle-ish wave
        if v < 0:
            v = -v
        bend.append(v)
    acc = (0, 0, 1000)        # 1 g on Z, mg
    gyr = (0, 0, 0)           # 0.01 deg/s
    aux = 0
    return bend, acc, gyr, aux


def main():
    print('[main] glove %s connectivity bring-up' % DEV_NAME)

    if ENABLE_DEBUG_AP:
        from usr import wifi_ap
        wifi_ap.start_ap()

    ble = BleCli(DEV_NAME)
    ble.on_control = on_control
    ble.on_link_change = lambda up: print('[main] link', 'UP' if up else 'DOWN')

    while not ble.start():
        print('[main] BLE bring-up failed, retry in 3 s')
        utime.sleep(3)
    print('[main] advertising as %s' % DEV_NAME)

    # Real sensors + on-device finger judgment (calib + hysteresis).
    sensors = Sensors()

    seq = 0
    tick = 0
    boot_ms = utime.ticks_ms()
    last_status_ms = 0
    sent = 0

    while True:
        t0 = utime.ticks_ms()

        if ble.cmd_fail_streak >= 5:
            print('[main] CLI link unhealthy, full re-init')
            ble.cmd_fail_streak = 0
            ble.start()

        if ble.subscribed and not state['streaming_paused']:
            bend, acc, gyr = sensors.read_judged()
            frame = gf.build_input(HAND, seq, gf.GESTURE_NONE, state['flags'],
                                   bend, acc, gyr, 0)
            if ble.notify(frame):
                seq = (seq + 1) & 0xFF
                sent += 1

        # 1 Hz status refresh (readable characteristic, spec 22 section 3.6)
        if ble.conn >= 0 and utime.ticks_diff(t0, last_status_ms) >= 1000:
            last_status_ms = t0
            up_s = utime.ticks_diff(t0, boot_ms) // 1000
            ble.set_status(gf.build_status(100, state['flags'], 25, FW_VER,
                                           up_s, state['rate_hz'], HAND))
            print('[main] up=%ds conn=%d sub=%d sent=%d' %
                  (up_s, ble.conn, ble.subscribed and 1 or 0, sent))

        tick += 1
        # pace the loop to rate_hz (sensor+UART time already inside the period)
        spent = utime.ticks_diff(utime.ticks_ms(), t0)
        period = 1000 // state['rate_hz']
        if spent < period:
            utime.sleep_ms(period - spent)


if __name__ == '__main__':
    main()
