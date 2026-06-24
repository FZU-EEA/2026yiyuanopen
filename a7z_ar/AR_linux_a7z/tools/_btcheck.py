"""确认 Bug1 最后一环:09:47:32 切 bike 时 bluetooth.service 是否被拉起
(从而触发 ar-glove 的 Conflicts=bluetooth → SIGTERM)。输出落文件。"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_btcheck.out.txt")


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = (
        "echo radxa | sudo -S sh -c '"
        "journalctl _PID=1 --since \"2026-06-16 09:47:30\" --until \"2026-06-16 09:47:35\" "
        "--no-pager -o short-iso 2>/dev/null > /tmp/_bt.txt; "
        "echo ===BT-UNIT=== >> /tmp/_bt.txt; "
        "journalctl -u bluetooth.service -n 12 --no-pager -o short-iso 2>/dev/null >> /tmp/_bt.txt; "
        "chmod 644 /tmp/_bt.txt; echo DONE'"
    )
    i, o, e = c.exec_command(cmd, get_pty=True, timeout=40)
    print("[prep]", o.read().decode("ascii", "replace").strip()[-25:])
    sftp = c.open_sftp()
    sftp.get("/tmp/_bt.txt", str(OUT))
    sftp.close()
    c.close()
    print(f"  got {OUT.name} ({OUT.stat().st_size}B)")


if __name__ == "__main__":
    main()
