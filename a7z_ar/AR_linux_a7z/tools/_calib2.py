"""快取 calib.json + mtime,核验重做的校准是否写入。二进制安全(sftp get)。"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_calib2.json")


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = ("echo radxa | sudo -S sh -c '"
           "cp /etc/ar-glove/calib.json /tmp/_c2.json; chmod 644 /tmp/_c2.json; "
           "stat -c \"MTIME=%y\" /etc/ar-glove/calib.json'")
    i, o, e = c.exec_command(cmd, get_pty=True, timeout=30)
    print(o.read().decode("ascii", "replace").strip().splitlines()[-1])
    sftp = c.open_sftp()
    sftp.get("/tmp/_c2.json", str(OUT))
    sftp.close()
    c.close()
    print(f"[got {OUT.name} {OUT.stat().st_size}B]")


if __name__ == "__main__":
    main()
