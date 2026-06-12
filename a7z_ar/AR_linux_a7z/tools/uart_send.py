"""uart_send.py PORT BAUD [--cmd "TEXT"]... [--wait N]

Open the port, send each --cmd as a line, read for --wait seconds, print all bytes.
Use to interact with a running U-Boot shell.
"""
import argparse
import serial
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("port")
p.add_argument("baud", type=int)
p.add_argument("--cmd", action="append", default=[])
p.add_argument("--wait", type=float, default=4.0)
p.add_argument("--per-cmd-wait", type=float, default=0.6)
args = p.parse_args()

s = serial.Serial()
s.port = args.port
s.baudrate = args.baud
s.bytesize = 8
s.parity = "N"
s.stopbits = 1
s.timeout = 0.05
s.dtr = False
s.rts = False
s.open()

# Nudge the prompt
s.write(b"\r")
s.flush()
time.sleep(0.3)

for c in args.cmd:
    payload = c.encode("utf-8") + b"\r"
    s.write(payload)
    s.flush()
    time.sleep(args.per_cmd_wait)

start = time.time()
buf = bytearray()
while time.time() - start < args.wait:
    chunk = s.read(8192)
    if chunk:
        buf.extend(chunk)

sys.stdout.buffer.write(buf)
sys.stdout.buffer.write(b"\n--- end (%d bytes) ---\n" % len(buf))
s.close()
