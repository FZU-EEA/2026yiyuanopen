"""抓 ar-glove / ar-hud 日志尾(ANSI 去色)到 /tmp 文本再 SFTP-GET。
判 Bug1:ar-glove 09:47 退出原因(SIGTERM vs channel closed)。
"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUTDIR = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools")


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    prep = (
        "echo radxa | sudo -S sh -c '"
        "sed \"s/\\x1b\\[[0-9;]*m//g\" /var/log/ar-glove.log | tail -45 > /tmp/_gtail.txt 2>&1; "
        "sed \"s/\\x1b\\[[0-9;]*m//g\" /var/log/ar-hud.log | tail -25 > /tmp/_htail.txt 2>&1; "
        "chmod 644 /tmp/_gtail.txt /tmp/_htail.txt; echo DONE'"
    )
    i, o, e = c.exec_command(prep, get_pty=True, timeout=40)
    print("[prep]", o.read().decode("ascii", "replace").strip()[-30:])
    sftp = c.open_sftp()
    for r, l in [("/tmp/_gtail.txt", "_gtail.txt"), ("/tmp/_htail.txt", "_htail.txt")]:
        try:
            sftp.get(r, str(OUTDIR / l))
            print(f"  got {l} ({(OUTDIR / l).stat().st_size}B)")
        except Exception as ex:
            print(f"  MISS {r}: {ex}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    main()
