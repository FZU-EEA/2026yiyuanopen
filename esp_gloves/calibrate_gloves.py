# -*- coding: utf-8 -*-
"""Guided glove calibration over PC serial (CH342 REPL).

Right pressure glove (COM60) and left flex glove (COM89) share the same
expansion board (ADS1115 x4 + onboard ADC0 + MPU6050). This tool captures the
per-channel OPEN (resting) and FIST (fully pressed/bent) values plus the level
IMU vector, and auto-discovers which sensor channel maps to which finger.

Two stream formats are handled automatically:
  * "D,ax,ay,az,gx,gy,gz,b0,b1,b2,b3,b4"  -> fast stream payload (~15 Hz).
    If the port is silent we inject esp_gloves/bletest/stream_sensors_repl.py
    into the REPL once; the device keeps streaming after we close the port.
  * "[glove] conn=.. b=[v0 v1 v2 v3 v4]"  -> the left glove's running firmware
    debug (~0.8 Hz); parsed in place, firmware left untouched.

Driver workflow (operator triggers each capture; wearer holds the pose):
    python calibrate_gloves.py --port COM60 --hand R raw            # live view
    python calibrate_gloves.py --port COM60 --hand R baseline       # open/rest
    python calibrate_gloves.py --port COM60 --hand R finger thumb   # press thumb
    ... index middle ring pinky ...
    python calibrate_gloves.py --port COM60 --hand R fist           # all pressed
    python calibrate_gloves.py --port COM60 --hand R level          # hold level
    python calibrate_gloves.py --port COM60 --hand R save           # -> calib json

Session state accrues in esp_gloves/calib_session_<hand>.json; `save` turns it
into calib_<hand>.json in the ar-glove Calib shape {open[5],fist[5],imu_level[3]}
plus a finger_map and per-finger spans.
"""
import argparse
import json
import os
import sys
import time

import serial

HERE = os.path.dirname(os.path.abspath(__file__))
PAYLOAD = os.path.join(HERE, "bletest", "stream_sensors_repl.py")
FINGERS = ["thumb", "index", "middle", "ring", "pinky"]


def session_path(hand):
    return os.path.join(HERE, "calib_session_%s.json" % hand)


def load_session(hand):
    p = session_path(hand)
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"hand": hand, "open": None, "fist": None, "imu_level": None,
            "map": {}, "finger_pressed": {}}


def save_session(hand, s):
    with open(session_path(hand), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)


def parse_line(line):
    """Return (bend[5], accel[3]) from either stream format, or None."""
    line = line.strip()
    if line.startswith(b"D,"):
        try:
            p = [int(x) for x in line[2:].split(b",")]
            ax, ay, az = p[0], p[1], p[2]
            b = p[6:11]
            if len(b) == 5:
                return b, (ax, ay, az)
        except Exception:
            return None
    elif b"b=[" in line and b"[glove]" in line:
        try:
            inside = line.split(b"b=[", 1)[1].split(b"]", 1)[0]
            b = [int(x) for x in inside.split()]
            if len(b) == 5:
                return b, None   # firmware debug carries no IMU
        except Exception:
            return None
    return None


def ensure_stream(ser):
    """If the port is silent, inject the fast stream payload into the REPL."""
    ser.reset_input_buffer()
    t0 = time.time()
    buf = b""
    while time.time() - t0 < 1.2:
        buf += ser.read(ser.in_waiting or 1)
        if b"D," in buf or b"b=[" in buf:
            return "live"
        time.sleep(0.05)
    # silent -> inject
    print("  [inject] port silent, loading stream payload into REPL ...")
    code = open(PAYLOAD, "rb").read().replace(b"\r\n", b"\n")
    ser.write(b"\r\x03\x03"); time.sleep(0.4); ser.read(ser.in_waiting or 1)
    ser.write(b"\x05"); time.sleep(0.3); ser.read(ser.in_waiting or 1)
    for i in range(0, len(code), 128):
        ser.write(code[i:i + 128]); time.sleep(0.02); ser.read(ser.in_waiting or 0)
    ser.write(b"\x04"); time.sleep(0.5)
    return "injected"


def capture(ser, secs):
    """Collect frames for `secs`; return list of bend[5] and last accel."""
    bends = []
    accel = None
    buf = b""
    t0 = time.time()
    while time.time() - t0 < secs:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
        while b"\n" in buf:
            idx = buf.find(b"\n")
            line = buf[:idx]; buf = buf[idx + 1:]
            r = parse_line(line)
            if r:
                bends.append(r[0])
                if r[1]:
                    accel = r[1]
        time.sleep(0.005)
    return bends, accel


def median_per_ch(bends):
    if not bends:
        return None
    out = []
    for i in range(5):
        col = sorted(b[i] for b in bends)
        out.append(col[len(col) // 2])
    return out


def open_port(port, baud):
    return serial.Serial(port, baud, timeout=0.05)


def cmd_raw(ser, args):
    ensure_stream(ser)
    print("live values (Ctrl-C to stop):  [b0 b1 b2 b3 b4]  accel")
    try:
        while True:
            bends, acc = capture(ser, 0.5)
            if bends:
                print("   ", bends[-1], " accel", acc)
    except KeyboardInterrupt:
        print("\nstopped")


def cmd_baseline(ser, hand, s, secs):
    ensure_stream(ser)
    print("HOLD: hand relaxed / open, still. capturing %ds ..." % secs)
    bends, acc = capture(ser, secs)
    med = median_per_ch(bends)
    if not med:
        print("!! no data captured"); return
    s["open"] = med
    if acc:
        s["imu_level"] = list(acc)
    save_session(hand, s)
    print("open/rest per channel:", med, " accel:", acc, " (%d frames)" % len(bends))


def cmd_finger(ser, hand, s, name, secs):
    if name not in FINGERS:
        print("finger must be one of", FINGERS); return
    if not s.get("open"):
        print("!! run `baseline` first (need resting reference)"); return
    ensure_stream(ser)
    print("HOLD: press/bend ONLY the %s, hard. capturing %ds ..." % (name.upper(), secs))
    bends, _ = capture(ser, secs)
    peak = median_per_ch(bends)
    if not peak:
        print("!! no data"); return
    base = s["open"]
    delta = [peak[i] - base[i] for i in range(5)]
    # the channel with the largest absolute deviation is this finger's sensor
    ch = max(range(5), key=lambda i: abs(delta[i]))
    s.setdefault("map", {})[str(ch)] = name
    s.setdefault("finger_pressed", {})[name] = peak[ch]
    save_session(hand, s)
    print("deltas vs rest:", delta)
    print("-> %s = channel b%d  (rest %d -> pressed %d, delta %+d)"
          % (name, ch, base[ch], peak[ch], delta[ch]))


def cmd_fist(ser, hand, s, secs):
    ensure_stream(ser)
    print("HOLD: press/bend ALL fingers (full fist). capturing %ds ..." % secs)
    bends, _ = capture(ser, secs)
    med = median_per_ch(bends)
    if not med:
        print("!! no data"); return
    s["fist"] = med
    save_session(hand, s)
    print("fist per channel:", med, " (%d frames)" % len(bends))


def cmd_level(ser, hand, s, secs):
    ensure_stream(ser)
    print("HOLD: hand flat & level, still. capturing %ds ..." % secs)
    bends, acc = capture(ser, secs)
    if acc:
        s["imu_level"] = list(acc)
        save_session(hand, s)
        print("imu_level accel:", acc)
    else:
        print("!! no IMU in this stream (left firmware debug has none); skip")


def cmd_save(hand, s):
    if not s.get("open") or not s.get("fist"):
        print("!! need both `baseline` and `fist` before save"); return
    fmap = {int(k): v for k, v in s.get("map", {}).items()}
    calib = {
        "hand": hand,
        "open": s["open"],
        "fist": s["fist"],
        "imu_level": s.get("imu_level") or [0, 0, 1000],
        "finger_map": [fmap.get(i, "ch%d" % i) for i in range(5)],
        "finger_pressed": s.get("finger_pressed", {}),
    }
    out = os.path.join(HERE, "calib_%s.json" % hand)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(calib, f, indent=2, ensure_ascii=False)
    print("wrote", out)
    print(json.dumps(calib, indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM60")
    ap.add_argument("--hand", default="R", choices=["L", "R"])
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--secs", type=float, default=4.0)
    ap.add_argument("cmd", choices=["raw", "baseline", "finger", "fist", "level", "save", "show"])
    ap.add_argument("name", nargs="?", help="finger name for `finger`")
    a = ap.parse_args()

    s = load_session(a.hand)
    if a.cmd == "save":
        cmd_save(a.hand, s); return
    if a.cmd == "show":
        print(json.dumps(s, indent=2, ensure_ascii=False)); return

    ser = open_port(a.port, a.baud)
    try:
        if a.cmd == "raw":
            cmd_raw(ser, a)
        elif a.cmd == "baseline":
            cmd_baseline(ser, a.hand, s, a.secs)
        elif a.cmd == "finger":
            cmd_finger(ser, a.hand, s, a.name, a.secs)
        elif a.cmd == "fist":
            cmd_fist(ser, a.hand, s, a.secs)
        elif a.cmd == "level":
            cmd_level(ser, a.hand, s, a.secs)
    finally:
        ser.close()


if __name__ == "__main__":
    main()
