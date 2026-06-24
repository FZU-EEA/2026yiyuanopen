"""召唤环截一帧(在线态),验 P1.4:中心核显真实网关数据、无「网关离线」警告行。"""
from __future__ import annotations
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
WIN = "0x00400003"
ENV = "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\ring-online.png")

SCRIPT = f'''#!/bin/bash
export {ENV}
xdotool windowactivate --sync {WIN} || true
sleep 0.5
xdotool key --clearmodifiers space; sleep 0.5
scrot -o /tmp/ring_online.png && ls -la /tmp/ring_online.png
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_ringshot.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command("bash /tmp/_ringshot.sh", timeout=40)
    print(o.read().decode("utf-8", "replace"))
    sftp = c.open_sftp()
    try:
        sftp.get("/tmp/ring_online.png", str(OUT))
        print(f"[shot -> {OUT.name} {OUT.stat().st_size}B]")
    except Exception as ex:
        print(f"[shot MISS] {ex}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    main()
