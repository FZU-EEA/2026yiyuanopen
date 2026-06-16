"""Phase0 侦察:停 ar-glove 独占 hci0,裸扫找头盔 BLE 地址(200helmet/XR_HUD_ESP32)。
输出落文件。扫完 ar-glove 仍停(接着做 spike);要恢复跑 _recover.py。
"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_helmet_scan.out.txt")

SCRIPT = r'''#!/bin/bash
set +e
systemctl stop ar-glove ar-mode-switcher 2>/dev/null
systemctl stop bluetooth 2>/dev/null
btmgmt power off            >/dev/null 2>&1
btmgmt le on                >/dev/null 2>&1
btmgmt bredr off            >/dev/null 2>&1
btmgmt connectable off      >/dev/null 2>&1
btmgmt advertising off      >/dev/null 2>&1
btmgmt power on             >/dev/null 2>&1
echo "=== btmgmt find -l (LE scan ~12s) ==="
timeout 13 btmgmt find -l 2>&1
echo "=== done; powering off to release ==="
btmgmt power off            >/dev/null 2>&1
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_hscan.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_hscan.sh", get_pty=True, timeout=60)
    text = o.read().decode("utf-8", "replace")
    c.close()
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    # ASCII-safe 摘要:地址行 + helmet 名
    import re
    hits = [l for l in text.splitlines()
            if re.search(r"helmet|XR_HUD|ESP32", l, re.I) or "dev_found" in l]
    print(f"[wrote {len(text)} chars -> {OUT.name}]")
    print(f"[dev_found / helmet 行数: {len(hits)}]")
    for l in hits[:25]:
        print(l.encode('ascii', 'replace').decode('ascii'))


if __name__ == "__main__":
    main()
