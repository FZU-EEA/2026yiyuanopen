"""Probe A7Z for ring-screenshot prerequisites + dump cached device tree.

Checks: smart-home.service active, DISPLAY reachable, xdotool/scrot present,
the smart_home window name/id, and prints /var/lib/smart_home/last_state.json
(the cached gateway snapshot the ring renders while 192.168.3.200 is off).
"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"


def run(c, cmd, get_pty=False):
    stdin, stdout, stderr = c.exec_command(cmd, get_pty=get_pty, timeout=40)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    return out, err


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)

    print("=== services ===")
    out, _ = run(c, "systemctl is-active smart-home.service ar-glove.service 2>&1; "
                    "systemctl show -p SubState --value smart-home.service")
    print(out)

    print("=== X tooling ===")
    out, _ = run(c, "which xdotool scrot import 2>&1; echo '--- DISPLAY/auth ---'; "
                    "ls -la /var/run/lightdm/root/ 2>&1")
    print(out)

    print("=== window list (DISPLAY=:0) ===")
    out, _ = run(c, "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 "
                    "xdotool search --name '.*' getwindowname %@ 2>&1 | head -40")
    print(out)
    out, _ = run(c, "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 "
                    "wmctrl -l 2>&1")
    print("--- wmctrl ---\n" + out)

    print("=== cached state json ===")
    out, err = run(c, "echo radxa | sudo -S cat /var/lib/smart_home/last_state.json 2>/dev/null "
                      "|| cat /var/lib/smart_home/last_state.json 2>&1", get_pty=True)
    print(out[:6000])
    if err.strip():
        print("[stderr]", err[:500])

    c.close()


if __name__ == "__main__":
    main()
