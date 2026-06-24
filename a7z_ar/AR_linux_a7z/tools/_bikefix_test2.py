"""AR_HUD_NO_BLE 隔离测:验 env 生效 + ar-hud 起来后 bluetooth 是否被拉起。"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"

SCRIPT = r'''#!/bin/bash
systemctl daemon-reload
echo "===== AR_HUD_NO_BLE in ar-hud env? ====="
systemctl show ar-hud.service -p Environment --value | tr ' ' '\n' | grep -i NO_BLE || echo "NOT SET"
systemctl stop ar-glove smart-home bluetooth 2>/dev/null
sleep 2
echo "===== bluetooth BEFORE ar-hud ====="
systemctl is-active bluetooth
systemctl start ar-hud
sleep 10
echo "===== bluetooth AFTER ar-hud ====="
systemctl is-active bluetooth
echo "===== ar-hud log (BLE-related) ====="
journalctl -u ar-hud.service -n 40 --no-pager -o cat 2>/dev/null | grep -iE "wifi_provision|NO_BLE|skipping|HUD source|gateway client enabled" | tail -10
echo "===== restore home ====="
systemctl stop ar-hud 2>/dev/null; sleep 1
systemctl start smart-home; sleep 2; systemctl start ar-glove; sleep 3
echo "restored:"; systemctl is-active smart-home ar-glove
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_bft2.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_bft2.sh", get_pty=True, timeout=90)
    print(o.read().decode("utf-8", "replace"))
    c.close()


if __name__ == "__main__":
    main()
