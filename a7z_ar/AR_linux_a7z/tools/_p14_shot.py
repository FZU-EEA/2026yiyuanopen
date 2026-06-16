"""P1.4 可视验证:截 3 帧证明环底部「离线/未保存」状态行。

网关离线(192.168.3.200 关机)→ gateway_online=false → 状态行应显:
  Rooms/Devices : ⚠ 网关离线 · 命令未确认   (琥珀)
  Adjust        : 未保存 · ⚠ 离线不会确认    (琥珀)

输出到 screenshots/p14/(**不**碰归档的 ring-walk/)。须先部署好新 smart-home。
键(app-scaffold FocusScope):space=Summon, Return=Select(钻入/进表盘)。
"""
from __future__ import annotations
import posixpath
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
WIN = "0x00400003"
ENV = "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0"
LOCAL_OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\p14")

# space → L1 Rooms;Return → L2 客厅设备(焦点 主灯,%可调);Return → L3 主灯亮度表盘。
STEPS = [
    ("1_rooms_offline",   "space",  "L1 Rooms + 底部「⚠ 网关离线·命令未确认」"),
    ("2_devices_offline", "Return", "L2 客厅设备环 + 离线行"),
    ("3_adjust_unsaved",  "Return", "L3 主灯%表盘 + 「未保存·⚠离线不会确认」"),
]


def remote_script(steps):
    lines = ["#!/bin/bash", "set -e", f"export {ENV}",
             f"xdotool windowactivate --sync {WIN} || true", "sleep 0.5"]
    for fn, keys, _ in steps:
        for k in keys.split():
            lines.append(f"xdotool key --clearmodifiers {k}; sleep 0.35")
        lines.append("sleep 0.45")
        lines.append(f"scrot -o /tmp/p14_{fn}.png")
        lines.append(f"echo CAP {fn}")
    return "\n".join(lines) + "\n"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)

    sftp = c.open_sftp()
    with sftp.open("/tmp/p14_walk.sh", "w") as f:
        f.write(remote_script(STEPS))
    sftp.close()

    i, o, e = c.exec_command("bash /tmp/p14_walk.sh", timeout=120)
    print("--- remote ---\n" + o.read().decode("utf-8", "replace"))
    err = e.read().decode("utf-8", "replace")
    if err.strip():
        print("[stderr]\n" + err[:1200])

    LOCAL_OUT.mkdir(parents=True, exist_ok=True)
    sftp = c.open_sftp()
    for fn, _, _cap in STEPS:
        r = f"/tmp/p14_{fn}.png"
        l = LOCAL_OUT / f"p14_{fn}.png"
        try:
            sz = sftp.stat(r).st_size
            sftp.get(r, str(l))
            # caption 含非 ASCII(⚠),不进运行时 print 以免 Windows GBK 控制台崩。
            print(f"  pulled {l.name} ({sz}B)")
        except Exception as ex:
            print(f"  MISS {r}: {ex}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    main()
