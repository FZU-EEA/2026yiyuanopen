"""二进制安全取 calib.json:sudo 拷到 /tmp(644)→ SFTP-GET 下来。
也顺带把 切换脚本清单 / ar-mode-switcher 状态 dump 到 /tmp 文本再 GET。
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
        "cp /etc/ar-glove/calib.json /tmp/_calib.json 2>/dev/null; "
        "chmod 644 /tmp/_calib.json 2>/dev/null; "
        "{ ls -1 /usr/local/bin/ | grep -iE \"mode|switch|bike|hud|home\"; "
        "echo ---SCRIPTS---; "
        "for s in /usr/local/bin/*mode* /usr/local/bin/*switch* /usr/local/bin/*bike*; "
        "do [ -f \"$s\" ] && echo \"== $s ==\" && cat \"$s\"; done; "
        "echo ---HISTORY---; "
        "grep -hiE \"ar-hud|ar-glove|smart-home|ar-mode|systemctl\" "
        "/root/.bash_history /home/radxa/.bash_history 2>/dev/null | tail -30; "
        "echo ---MODESW---; "
        "systemctl status ar-mode-switcher.service --no-pager | head -25; "
        "} > /tmp/_switch.txt 2>&1; "
        "echo DONE'"
    )
    i, o, e = c.exec_command(prep, get_pty=True, timeout=60)
    tag = o.read().decode("ascii", "replace")
    print("[prep]", tag.strip()[-40:])

    sftp = c.open_sftp()
    for remote, local in [("/tmp/_calib.json", "_calib.json"),
                          ("/tmp/_switch.txt", "_switch.txt")]:
        try:
            sftp.get(remote, str(OUTDIR / local))
            print(f"  got {local} ({(OUTDIR / local).stat().st_size}B)")
        except Exception as ex:
            print(f"  MISS {remote}: {ex}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    main()
