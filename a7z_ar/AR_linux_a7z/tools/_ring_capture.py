"""Drive the A7Z smart-home radial ring via xdotool and capture each level /
control-interface as a screenshot, then SFTP-pull the PNGs locally.

Usage:
  python _ring_capture.py test    # single Summon shot — validates key injection
  python _ring_capture.py walk    # full guided walk, all levels + control types

The ring auto-collapses to ambient after 5s idle, so the remote walk is run as a
single bash script (every xdotool keypress refreshes the idle timer) writing
/tmp/ring_*.png, which are then pulled in one batch.

Window 0x00400003 = "智能家居 — Smart Home (v2 Big Picture)". Keys (app-scaffold
FocusScope): space=Summon, Return=Select, Right/Left=rotate or +/-, Escape=Back.
"""
from __future__ import annotations
import sys
import posixpath
import paramiko
from pathlib import Path

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
WIN = "0x00400003"
ENV = "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0"
LOCAL_OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\ring-walk")


def sh(c, cmd, pty=False, timeout=120):
    i, o, e = c.exec_command(cmd, get_pty=pty, timeout=timeout)
    return o.read().decode("utf-8", "replace"), e.read().decode("utf-8", "replace")


# Each step: (filename, "space"-separated xdotool key tokens, human caption).
# device_focus math for living room (7 devs, JSON order):
#   0 主灯%  1 氛围灯%  2 空调°  3 电视%  4 窗帘%  5 扫地机(toggle)  6 门锁(toggle)
WALK = [
    ("01_rooms",            "space",                       "L1 Rooms — 全屋总览环 (4 房间, 中心=4/17 开)"),
    ("02_devices",          "Return",                      "L2 Devices — 客厅设备环, 焦点 主灯"),
    ("03_adjust_pct",       "Return",                      "L3 Adjust(%) — 主灯亮度表盘 @90%"),
    ("04_adjust_pct_step",  "Left Left Left",              "L3 Adjust(%) — Left x3 步进到 75%"),
    ("05_pct_committed",    "Return",                      "L2 Devices — 提交后 主灯 75% 已开"),
    ("06_device_ac_focus",  "Right Right",                 "L2 Devices — 旋到 空调(° 设备), 中心 空调·24°"),
    ("07_adjust_temp",      "Return",                      "L3 Adjust(°) — 空调温度表盘 @24°"),
    ("08_adjust_temp_step", "Right Right Right",           "L3 Adjust(°) — Right x3 升到 27°"),
    ("09_temp_committed",   "Return",                      "L2 Devices — 提交后 空调 27° 已开"),
    ("10_toggle_before",    "Right Right Right",           "L2 Devices — 旋到 扫地机(开关型), 当前 关"),
    ("11_toggle_after",     "Return",                      "L2 Devices — Select 翻转 扫地机 → 开"),
    ("12_back_rooms",       "Escape",                      "Back — 回到 L1 Rooms 环"),
]


def remote_script(steps):
    lines = ["#!/bin/bash", "set -e", f"export {ENV}",
             f"xdotool windowactivate --sync {WIN} || true", "sleep 0.5"]
    for fn, keys, _ in steps:
        for k in keys.split():
            lines.append(f"xdotool key --clearmodifiers {k}; sleep 0.35")
        lines.append("sleep 0.45")
        lines.append(f"scrot -o /tmp/ring_{fn}.png")
        lines.append(f"echo CAP {fn}")
    return "\n".join(lines) + "\n"


def pull(c, names):
    LOCAL_OUT.mkdir(parents=True, exist_ok=True)
    sftp = c.open_sftp()
    for fn in names:
        r = f"/tmp/ring_{fn}.png"
        l = LOCAL_OUT / f"ring_{fn}.png"
        try:
            sftp.get(r, str(l))
            print(f"  pulled {l} ({sftp.stat(r).st_size}B)")
        except Exception as ex:
            print(f"  MISS {r}: {ex}")
    sftp.close()


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)

    if mode == "test":
        steps = [("test_summon", "space", "validate Summon")]
    else:
        steps = WALK

    script = remote_script(steps)
    sftp = c.open_sftp()
    with sftp.open("/tmp/ring_walk.sh", "w") as f:
        f.write(script)
    sftp.close()
    out, err = sh(c, "bash /tmp/ring_walk.sh", timeout=180)
    print("--- remote ---\n" + out)
    if err.strip():
        print("[stderr]\n" + err[:1200])
    pull(c, [s[0] for s in steps])
    print("\nCaptions:")
    for fn, _, cap in steps:
        print(f"  ring_{fn}.png  —  {cap}")
    c.close()


if __name__ == "__main__":
    main()
