"""Send Ctrl-C Ctrl-C Ctrl-D to MicroPython REPL to soft-reboot, then read for N seconds."""
import sys, time, serial
port = sys.argv[1] if len(sys.argv) > 1 else "COM27"
secs = int(sys.argv[2]) if len(sys.argv) > 2 else 25
print(f"[reboot] open {port}", flush=True)
s = serial.Serial(port, 115200, timeout=0.2)
time.sleep(0.5)
print("[reboot] sending Ctrl-C x2 then Ctrl-D", flush=True)
s.write(b"\x03\x03")
time.sleep(0.3)
s.read(4096)  # drain
s.write(b"\x04")
print(f"[reboot] reading for {secs}s ...", flush=True)
t0 = time.time()
total = 0
while time.time() - t0 < secs:
    chunk = s.read(512)
    if chunk:
        total += len(chunk)
        sys.stdout.write(chunk.decode("utf-8", errors="replace"))
        sys.stdout.flush()
s.close()
print(f"\n[reboot] {total} bytes received", flush=True)
