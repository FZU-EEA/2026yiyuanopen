"""修正 noble.conf drop-in(用真文件,不再 inline printf 踩引号),重测隔离:
AR_HUD_NO_BLE 生效后 ar-hud 起来 bluetooth 应保持 inactive(wifi_provision 被跳)。"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"

NOBLE = "[Service]\nEnvironment=AR_HUD_NO_BLE=1\n"

TEST = r'''#!/bin/bash
install -m 644 /tmp/noble.conf /etc/systemd/system/ar-hud.service.d/noble.conf
systemctl daemon-reload
echo "===== AR_HUD_NO_BLE in env? ====="
systemctl show ar-hud.service -p Environment --value | tr ' ' '\n' | grep -i NO_BLE || echo "NOT SET"
systemctl stop ar-glove smart-home bluetooth 2>/dev/null
sleep 2
echo "===== bluetooth BEFORE ar-hud ====="; systemctl is-active bluetooth
systemctl start ar-hud
sleep 10
echo "===== bluetooth AFTER ar-hud (期望 inactive) ====="; systemctl is-active bluetooth
echo "===== ar-hud log (BLE) ====="
journalctl -u ar-hud.service -n 40 --no-pager -o cat 2>/dev/null | grep -iE "wifi_provision|NO_BLE|skipping|HUD source" | tail -8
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
    with sftp.open("/tmp/noble.conf", "w") as f:
        f.write(NOBLE)
    with sftp.open("/tmp/_bff.sh", "w") as f:
        f.write(TEST)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_bff.sh", get_pty=True, timeout=90)
    print(o.read().decode("utf-8", "replace"))
    c.close()


if __name__ == "__main__":
    main()
