# -*- coding: utf-8 -*-
"""Probe COM88: confirm it is the CLI console (standalone mode)."""
import serial, time, sys

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM88"

def drain(ser, t=1.0):
    end = time.time() + t
    buf = b""
    while time.time() < end:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
            end = time.time() + 0.4
        else:
            time.sleep(0.05)
    return buf

ser = serial.Serial(PORT, 115200, timeout=0.2)
print("[open] %s ok" % PORT)
ser.reset_input_buffer()

for cmd in [b"\r\n", b"help\r\n", b"get_version\r\n", b"get_mac\r\n", b"btmac\r\n"]:
    ser.write(cmd)
    out = drain(ser, 1.2)
    print("=== send %r ===" % cmd)
    try:
        print(out.decode("utf-8", "replace"))
    except Exception as e:
        print(repr(out))

ser.close()
print("[done]")
