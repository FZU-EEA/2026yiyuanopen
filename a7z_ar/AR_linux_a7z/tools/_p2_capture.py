"""Bug2 trace 捕获:读 ar-glove.log 里最近的 AR_GLOVE_TRACE 行(归一化 bend + 手势)。
ANSI 去色,写本地文件。可多次跑(不关 trace)。trace 关闭见 _p2_off.py。
"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_trace.out.txt")


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = ("echo radxa | sudo -S sh -c '"
           "sed \"s/\\x1b\\[[0-9;]*m//g\" /var/log/ar-glove.log "
           "| grep -E \"bend \\(normalised\\)|gesture fired\" "
           "| tail -700 > /tmp/_trace.txt; chmod 644 /tmp/_trace.txt; "
           "wc -l < /tmp/_trace.txt'")
    i, o, e = c.exec_command(cmd, get_pty=True, timeout=40)
    print("[trace lines]", o.read().decode("ascii", "replace").strip().splitlines()[-1])
    sftp = c.open_sftp()
    sftp.get("/tmp/_trace.txt", str(OUT))
    sftp.close()
    c.close()
    print(f"[got {OUT.name} {OUT.stat().st_size}B]")


if __name__ == "__main__":
    main()
