"""Repeatedly send CR for 15s, capture everything that arrives."""
import serial
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM29"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 115200
DURATION = float(sys.argv[3]) if len(sys.argv) > 3 else 15.0

s = serial.Serial()
s.port = PORT
s.baudrate = BAUD
s.bytesize = 8
s.parity = "N"
s.stopbits = 1
s.timeout = 0.05
s.dtr = False
s.rts = False
s.open()

start = time.time()
last_send = 0
buf = bytearray()
while time.time() - start < DURATION:
    now = time.time()
    if now - last_send >= 1.0:
        s.write(b"\r")
        s.flush()
        last_send = now
    chunk = s.read(8192)
    if chunk:
        buf.extend(chunk)

sys.stdout.buffer.write(buf)
sys.stdout.buffer.write(b"\n--- end (%d bytes) ---\n" % len(buf))
s.close()
