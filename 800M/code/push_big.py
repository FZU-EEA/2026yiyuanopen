"""Push large binary files to /usr via direct pyserial REPL streaming.
Splits file into hex chunks and writes them one at a time to a remote tmp file.
Avoids the PowerShell command-line length limit of qpy_device_fs_cli's push.
"""

import serial
import time
import os
import sys

PORT = "COM10"
BAUD = 115200
LOCAL_DIR = r"E:\2026socchina\800M\code\cached"
REMOTE_DIR = "/usr/cached"
CHUNK_BYTES = 256
INTER_CHUNK_DELAY = 0.08
SETTLE_AFTER = 3.0


def repl_send(s, line, settle=0.15):
    s.write(line.encode() + b"\r\n")
    s.flush()
    time.sleep(settle)


def main():
    if not os.path.isdir(LOCAL_DIR):
        print("LOCAL_DIR missing:", LOCAL_DIR)
        return 1

    files = [f for f in os.listdir(LOCAL_DIR) if f.endswith(".wav")]
    files.sort()
    if not files:
        print("no .wav in", LOCAL_DIR)
        return 1

    print("opening", PORT)
    s = serial.Serial(PORT, BAUD, timeout=0.3, dsrdtr=True)
    s.dtr = True
    time.sleep(0.4)
    s.reset_input_buffer()

    # quiet REPL
    s.write(b"\x03\x03\r\n\r\n")
    s.flush()
    time.sleep(0.3)
    s.reset_input_buffer()

    repl_send(s, "import uos, ubinascii, ql_fs")
    repl_send(s, "ql_fs.mkdirs('%s')" % REMOTE_DIR)

    for fn in files:
        local = os.path.join(LOCAL_DIR, fn)
        remote = REMOTE_DIR + "/" + fn
        size = os.path.getsize(local)
        print("---- {} ({} bytes) ----".format(fn, size))

        # open remote tmp for write
        repl_send(s, "_f = open('%s.tmp','wb')" % remote, 0.2)

        with open(local, "rb") as fp:
            written = 0
            chunk_idx = 0
            while True:
                data = fp.read(CHUNK_BYTES)
                if not data:
                    break
                hx = data.hex()
                line = "_f.write(ubinascii.unhexlify('%s'))" % hx
                s.write(line.encode() + b"\r\n")
                s.flush()
                written += len(data)
                chunk_idx += 1
                time.sleep(INTER_CHUNK_DELAY)
                if chunk_idx % 50 == 0:
                    s.reset_input_buffer()
                    print("  {}/{} bytes ({} chunks)".format(written, size, chunk_idx))
        s.reset_input_buffer()
        repl_send(s, "_f.close()", 0.3)
        # rename tmp to final
        repl_send(s, "uos.rename('%s.tmp','%s')" % (remote, remote), 0.3)
        # verify
        repl_send(s, "print('::SZ::', uos.stat('%s')[6])" % remote, SETTLE_AFTER)
        echo = s.read(2000).decode("utf-8", errors="replace")
        for ln in echo.split("\n"):
            if "::SZ::" in ln:
                print("  remote size:", ln.strip())

    s.close()
    print("done")


if __name__ == "__main__":
    sys.exit(main() or 0)
