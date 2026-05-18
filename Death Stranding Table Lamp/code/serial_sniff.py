"""Quick non-intrusive serial sniff: just open port and read for N seconds, no Ctrl-C / no raw REPL."""
import sys, time, serial
port = sys.argv[1] if len(sys.argv) > 1 else "COM27"
secs = int(sys.argv[2]) if len(sys.argv) > 2 else 10
print(f"[sniff] opening {port} @115200 for {secs}s ...", flush=True)
try:
    s = serial.Serial(port, 115200, timeout=0.2)
except Exception as e:
    print(f"[sniff] open failed: {e}")
    sys.exit(1)
t0 = time.time()
buf = b""
while time.time() - t0 < secs:
    chunk = s.read(256)
    if chunk:
        buf += chunk
        try:
            sys.stdout.write(chunk.decode("utf-8", errors="replace"))
            sys.stdout.flush()
        except Exception:
            pass
s.close()
print(f"\n[sniff] {len(buf)} bytes in {secs}s")
