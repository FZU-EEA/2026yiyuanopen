"""黑屏修复测试(脚本文件法,避开嵌套引号):停 ar-glove+smart-home → 起 ar-hud
(带 AR_HUD_NO_BLE)→ 查 bluetooth 是否被拉起 + 截图 → 恢复 home。"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
SHOT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\bikefix-ar-hud.png")

SCRIPT = r'''#!/bin/bash
systemctl stop ar-glove smart-home 2>/dev/null
sleep 1
systemctl start ar-hud
sleep 10
echo "===== is-active: bluetooth ar-hud ar-glove smart-home ====="
systemctl is-active bluetooth ar-hud ar-glove smart-home
echo "===== ar-hud journal tail ====="
journalctl -u ar-hud.service -n 10 --no-pager -o cat 2>/dev/null | grep -vi "ICU4X" | tail -10
echo "===== screenshot ====="
DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /tmp/bikefix.png && ls -la /tmp/bikefix.png
echo "===== restore home ====="
systemctl stop ar-hud 2>/dev/null
sleep 1
systemctl start smart-home
sleep 2
systemctl start ar-glove
sleep 3
echo "restored:"; systemctl is-active smart-home ar-glove
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_bikefix_test.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_bikefix_test.sh", get_pty=True, timeout=90)
    print(o.read().decode("utf-8", "replace"))
    sftp = c.open_sftp()
    try:
        SHOT.parent.mkdir(parents=True, exist_ok=True)
        sftp.get("/tmp/bikefix.png", str(SHOT))
        print(f"[shot -> {SHOT} {SHOT.stat().st_size}B]")
    except Exception as ex:
        print(f"[shot MISS] {ex}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    main()
