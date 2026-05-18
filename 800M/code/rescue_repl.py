"""Spam Ctrl+C on COM21 to break into REPL when replFlag=1 locks it out,
then rewrite /usr/system_config.json with replFlag:0.

Run IMMEDIATELY after re-plug (within the first few seconds while main.py is
starting its 3s hw-settle sleep --- that's our interrupt window).
"""

import serial
import time

PORT = "COM21"
BAUD = 115200


def main():
    print("opening", PORT)
    s = serial.Serial(PORT, BAUD, timeout=0.2, dsrdtr=True, rtscts=False)
    s.dtr = True
    s.rts = True
    time.sleep(0.3)
    s.reset_input_buffer()
    s.reset_output_buffer()

    print("spamming Ctrl+C for 3s to interrupt user app...")
    end = time.time() + 3.0
    while time.time() < end:
        s.write(b"\x03\x03\x03\r\n")
        s.flush()
        time.sleep(0.05)
    time.sleep(0.3)
    s.reset_input_buffer()

    print("probe REPL responsiveness:")
    s.write(b"\r\nprint('::RESCUE_PROBE::')\r\n")
    s.flush()
    time.sleep(0.6)
    reply = s.read(512).decode("utf-8", errors="replace")
    print(" reply:", repr(reply[-200:]))
    if "RESCUE_PROBE" not in reply:
        print("REPL still refusing. Abort.")
        s.close()
        return

    print("rewriting /usr/system_config.json ...")
    cmds = [
        "import uos",
        "f=open('/usr/system_config.json','w')",
        "f.write('{\"replFlag\": 0}')",
        "f.close()",
        "print('::REPLFLAG_0_WRITTEN::')",
    ]
    for c in cmds:
        s.write(c.encode() + b"\r\n")
        s.flush()
        time.sleep(0.2)
    time.sleep(1.0)
    reply = s.read(1024).decode("utf-8", errors="replace")
    print(" reply:", reply[-300:])
    s.close()


if __name__ == "__main__":
    main()
