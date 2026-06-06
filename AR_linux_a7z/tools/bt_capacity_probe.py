"""Probe the A7Z (192.168.3.203) USB Bluetooth controller's concurrency limits.

Read-only. Identifies the BT chip and queries every HCI/mgmt signal that bounds
the max number of simultaneous LE central connections (== how many peripherals
the A7Z can subscribe to at once).

Usage: python bt_capacity_probe.py
"""
import paramiko

AR = dict(host="192.168.3.203", user="radxa", password="radxa")
SUDO = "echo radxa | sudo -S "


def connect():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(AR["host"], username=AR["user"], password=AR["password"],
              timeout=15, allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, timeout=30):
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err


SECTIONS = [
    ("kernel/distro", "uname -a"),
    ("USB BT module", "lsusb"),
    ("dmesg bluetooth/firmware", SUDO + "dmesg 2>/dev/null | grep -iE 'blue|btusb|hci0|rtl|firmware|btrtl|btintel|btusb' | tail -25"),
    ("hci adapters", "hciconfig -a 2>/dev/null"),
    ("hci0 version (LMP/chip)", "hciconfig hci0 version 2>/dev/null"),
    ("hci0 LMP features", "hciconfig hci0 features 2>/dev/null"),
    ("btmgmt info (mgmt controller caps)", SUDO + "btmgmt info 2>&1 | head -40"),
    ("bluetoothctl show", "bluetoothctl show 2>/dev/null"),
    # HCI LE Read Buffer Size v1 (OGF 0x08, OCF 0x0002): returns LE ACL pkt len + NUM buffers.
    ("HCI LE Read Buffer Size", SUDO + "hcitool -i hci0 cmd 0x08 0x0002 2>&1 | head -6"),
    # HCI LE Read White List Size (OGF 0x08, OCF 0x000F).
    ("HCI LE White List Size", SUDO + "hcitool -i hci0 cmd 0x08 0x000F 2>&1 | head -4"),
    # HCI LE Read Maximum Data Length / supported states give further hints.
    ("HCI LE Read Supported States", SUDO + "hcitool -i hci0 cmd 0x08 0x001C 2>&1 | head -4"),
    # Buffer size (classic+LE shared on some chips).
    ("HCI Read Buffer Size", SUDO + "hcitool -i hci0 cmd 0x04 0x0005 2>&1 | head -4"),
    ("current active connections", "hcitool con 2>/dev/null; echo '---'; " + SUDO + "btmgmt con 2>&1 | head"),
    ("which BT tools exist", "for t in hcitool btmgmt bluetoothctl btattach hcidump btmon; do command -v $t >/dev/null && echo \"$t: $(command -v $t)\"; done"),
]


def main():
    print(f"[*] connecting {AR['host']}")
    c = connect()
    print("[*] connected\n")
    for title, cmd in SECTIONS:
        print(f"=================== {title} ===================")
        try:
            rc, out, err = run(c, cmd)
            if out.strip():
                print(out.rstrip())
            if err.strip():
                print(f"[stderr] {err.rstrip()}")
            print(f"[rc={rc}]\n")
        except Exception as e:
            print(f"[EXC] {e}\n")
    c.close()


if __name__ == "__main__":
    main()
