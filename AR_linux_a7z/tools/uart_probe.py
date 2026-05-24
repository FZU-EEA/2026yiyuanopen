"""Open COMx 115200 8N1, deassert DTR/RTS, send a few CRs, read 6s."""
import serial
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM29"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 115200

try:
    s = serial.Serial()
    s.port = PORT
    s.baudrate = BAUD
    s.bytesize = 8
    s.parity = "N"
    s.stopbits = 1
    s.timeout = 0.2
    s.dtr = False
    s.rts = False
    s.open()
except Exception as e:
    print(f"[OPEN-FAIL] {e}")
    sys.exit(2)

print(f"[opened] {PORT} @ {BAUD} (DTR=0 RTS=0)")
for _ in range(3):
    s.write(b"\r")
    s.flush()
    time.sleep(0.3)

start = time.time()
buf = bytearray()
while time.time() - start < 6.0:
    chunk = s.read(4096)
    if chunk:
        buf.extend(chunk)

print(f"--- {len(buf)} bytes (latin-1) ---")
print(buf.decode("latin-1", errors="replace"))
print("--- end ---")
s.close()
