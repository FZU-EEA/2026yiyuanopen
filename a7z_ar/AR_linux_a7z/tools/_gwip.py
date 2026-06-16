"""部署更新的 service(网关 .200→.199 + AR_HUD_NO_BLE 进 ar-hud.service),撤冗余
drop-in,重启 smart-home,验证它连上 .199 网关(online)。"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
ARHUD_SVC = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\systemd\ar-hud.service")
SH_SVC = Path(r"E:\2026socgit\a7z_ar\smart_home_slint_a7z\tools\smart-home.service")

TEST = r'''#!/bin/bash
install -m 644 /tmp/ar-hud.service.new /etc/systemd/system/ar-hud.service
install -m 644 /tmp/smart-home.service.new /etc/systemd/system/smart-home.service
# AR_HUD_NO_BLE now lives in ar-hud.service itself — drop the temp drop-in.
rm -f /etc/systemd/system/ar-hud.service.d/noble.conf
rmdir /etc/systemd/system/ar-hud.service.d 2>/dev/null
systemctl daemon-reload
systemctl restart smart-home.service
sleep 9
echo "===== is-active smart-home ====="; systemctl is-active smart-home
echo "===== smart_home.log: gateway/online ====="
grep -aiE "online|api/state|ws connect|gateway|fetch|200|401|connect" /var/log/smart_home.log 2>/dev/null | tail -12
echo "===== ar-hud GATEWAY_URL / AR_HUD_NO_BLE (env check) ====="
systemctl show ar-hud.service -p Environment --value | tr ' ' '\n' | grep -iE "GATEWAY_URL|NO_BLE"
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    sftp.put(str(ARHUD_SVC), "/tmp/ar-hud.service.new")
    sftp.put(str(SH_SVC), "/tmp/smart-home.service.new")
    with sftp.open("/tmp/_gwip.sh", "w") as f:
        f.write(TEST)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_gwip.sh", get_pty=True, timeout=60)
    print(o.read().decode("utf-8", "replace"))
    c.close()


if __name__ == "__main__":
    main()
