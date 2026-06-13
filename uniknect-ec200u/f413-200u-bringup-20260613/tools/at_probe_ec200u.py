# -*- coding: utf-8 -*-
"""Read-only EC200U peripheral/state probe via USB AT port (COM45).
Independent of the F413 uart1 AT channel; safe to run concurrently."""
import serial, time

PORT = 'COM45'
BAUD = 115200

CMDS = [
    ("ATI", "model/firmware"),
    ("AT+CGMR", "firmware rev"),
    ("AT+CPIN?", "SIM state"),
    ("AT+QCCID", "SIM ICCID"),
    ("AT+CIMI", "IMSI"),
    ("AT+CSQ", "signal RSSI/BER"),
    ("AT+QNWINFO", "network info (RAT/band/operator)"),
    ("AT+COPS?", "operator"),
    ("AT+CREG?", "GSM reg"),
    ("AT+CEREG?", "LTE reg"),
    ("AT+CGACT?", "PDP context active"),
    ("AT+CGPADDR=1", "PDP IP"),
    ("AT+QISTATE", "TCP/UDP sockets in use"),
    ("AT+QGPS?", "GNSS power state"),
    ("AT+QGPSCFG=\"gnssconfig\"", "GNSS constellations"),
    ("AT+QGPSLOC=2", "GNSS fix"),
    ("AT+QBTLEADDR?", "BLE address"),
    ("AT+QBTGATSReg?", "BLE GATT services (may be unsupported)"),
    ("AT+QTEMP", "module temperature"),
    ("AT+QADC=0", "ADC0 mV"),
    ("AT+QADC=1", "ADC1 mV"),
    ("AT+QSCLK?", "sleep mode"),
    ("AT+QURCCFG?", "URC routing"),
]


def send(s, cmd, wait=1.2):
    s.reset_input_buffer()
    s.write((cmd + "\r\n").encode())
    t0 = time.time()
    buf = b""
    while time.time() - t0 < wait:
        d = s.read(256)
        if d:
            buf += d
            if buf.rstrip().endswith(b"OK") or buf.rstrip().endswith(b"ERROR") or b"+CME ERROR" in buf:
                time.sleep(0.05)
                buf += s.read(512)
                break
    return buf.decode("utf-8", "replace")


def main():
    s = serial.Serial(PORT, BAUD, timeout=0.2)
    print("=== EC200U live AT probe via %s ===" % PORT, flush=True)
    for cmd, desc in CMDS:
        out = send(s, cmd)
        clean = " | ".join(x.strip() for x in out.splitlines() if x.strip() and x.strip() != cmd)
        print("[{:<28}] {:<30} -> {}".format(cmd, desc, clean), flush=True)
    s.close()
    print("=== done ===", flush=True)


if __name__ == "__main__":
    main()
