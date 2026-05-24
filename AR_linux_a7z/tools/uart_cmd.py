"""uart_cmd.py PORT BAUD [--send "text"] [--wait SECONDS] [--enter]

Opens the serial port, optionally writes a command, reads for the given
duration, prints the bytes as latin-1. DTR/RTS held low to avoid resets.
"""
import argparse
import serial
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("port")
p.add_argument("baud", type=int)
p.add_argument("--send", default=None)
p.add_argument("--wait", type=float, default=2.0)
p.add_argument("--enter", action="store_true", help="send a bare CR before --send")
args = p.parse_args()

s = serial.Serial()
s.port = args.port
s.baudrate = args.baud
s.bytesize = 8
s.parity = "N"
s.stopbits = 1
s.timeout = 0.1
s.dtr = False
s.rts = False
s.open()

if args.enter:
    s.write(b"\r")
    s.flush()
    time.sleep(0.3)

if args.send is not None:
    payload = args.send.encode("utf-8") + b"\r"
    s.write(payload)
    s.flush()

start = time.time()
buf = bytearray()
while time.time() - start < args.wait:
    chunk = s.read(8192)
    if chunk:
        buf.extend(chunk)

sys.stdout.buffer.write(buf)
sys.stdout.buffer.write(b"\n--- end (%d bytes) ---\n" % len(buf))
s.close()
