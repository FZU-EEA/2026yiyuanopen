# -*- coding: utf-8 -*-
"""Probe COM88 CLI ble command usage (read-only queries)."""
import serial, time, sys

PORT = "COM88"

def drain(ser, t=1.5):
    end = time.time() + t
    buf = b""
    while time.time() < end:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
            end = time.time() + 0.5
        else:
            time.sleep(0.05)
    return buf

ser = serial.Serial(PORT, 115200, timeout=0.2)
ser.reset_input_buffer()

for cmd in [b"ble\r\n", b"ble help\r\n", b"ble_switch_mode\r\n", b"show ble\r\n"]:
    ser.write(cmd)
    out = drain(ser)
    print("=== send %r ===" % cmd)
    print(out.decode("utf-8", "replace"))

ser.close()
print("[done]")
