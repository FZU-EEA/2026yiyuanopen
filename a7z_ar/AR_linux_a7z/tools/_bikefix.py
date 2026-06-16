"""Bug1 黑屏修复 验证驱动:构建+部署 ar-hud(门控 wifi_provision)+ ar-ble-hub
(去 stop_all)+ ar-glove.service(删 Conflicts=bluetooth),然后测试:
起 ar-hud 时 bluetooth.service 是否还被拉起(不起=触发源切断=黑屏修复)。

测法绕开仲裁器自动回切:停 ar-glove + smart-home → systemctl start ar-hud
(带 AR_HUD_NO_BLE=1 drop-in)→ 查 is-active + 截图 → 恢复 home。
"""
from __future__ import annotations
import os
import sys
import time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
CRATES = [
    (Path(r"E:\2026socgit\a7z_ar\ar-ble-hub"), "/home/radxa/ar-ble-hub", "ar-ble-hub", "/usr/local/bin/ar-ble-hub"),
    (Path(r"E:\2026socgit\a7z_ar\ar-hud-slint"), "/home/radxa/ar-hud-slint", "ar-hud", "/usr/local/bin/ar-hud"),
]
SVC_LOCAL = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub\tools\ar-glove.service")
SHOT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\bikefix-ar-hud.png")


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20, allow_agent=False, look_for_keys=False)
    return c


def stream(c, cmd, timeout=2400, label=""):
    print(f"\n=== {label} ===", flush=True)
    ch = c.get_transport().open_session(); ch.set_combine_stderr(True); ch.exec_command(cmd)
    t0 = time.time()
    while True:
        if ch.recv_ready():
            sys.stdout.write(ch.recv(8192).decode("utf-8", "replace")); sys.stdout.flush()
        elif ch.exit_status_ready():
            while ch.recv_ready():
                sys.stdout.write(ch.recv(8192).decode("utf-8", "replace")); sys.stdout.flush()
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT {timeout}s]", flush=True); ch.close(); return -1
        else:
            time.sleep(0.1)
    rc = ch.recv_exit_status(); print(f"\n[rc={rc} {time.time()-t0:.0f}s]", flush=True); return rc


def mirror(sftp, lroot, rroot):
    made = set()
    def ed(r):
        cur = ""
        for p in r.strip("/").split("/"):
            cur += "/" + p
            if cur in made: continue
            try: sftp.stat(cur)
            except FileNotFoundError: sftp.mkdir(cur)
            made.add(cur)
    ed(rroot); n = 0
    for dp, dn, fn in os.walk(lroot):
        dn[:] = [d for d in dn if d not in SKIP]
        rel = os.path.relpath(dp, lroot)
        rd = rroot if rel == "." else f"{rroot}/" + rel.replace("\\", "/")
        ed(rd)
        for f in fn:
            if f.endswith((".pyc", ".pyo")): continue
            sftp.put(os.path.join(dp, f), f"{rd}/{f}"); n += 1
    return n


def main():
    c = ssh()
    env = lambda root: f"source $HOME/.cargo/env && cd {root} && "

    for lroot, rroot, name, prod in CRATES:
        sftp = c.open_sftp(); n = mirror(sftp, lroot, rroot); sftp.close()
        print(f"[mirror {name}] {n} files", flush=True)
        if stream(c, env(rroot) + "cargo build 2>&1 | tail -25", label=f"build {name} (debug)") != 0:
            print(f"\n[ABORT] {name} 构建失败", flush=True); c.close(); sys.exit(2)

    # deploy binaries + ar-glove.service (no Conflicts) + AR_HUD_NO_BLE drop-in
    sftp = c.open_sftp()
    sftp.put(str(SVC_LOCAL), "/tmp/ar-glove.service.new"); sftp.close()
    deploy = (
        "install -m 755 /home/radxa/ar-ble-hub/target/debug/ar-ble-hub /usr/local/bin/ar-ble-hub && "
        "install -m 755 /home/radxa/ar-hud-slint/target/debug/ar-hud /usr/local/bin/ar-hud && "
        "install -m 644 /tmp/ar-glove.service.new /etc/systemd/system/ar-glove.service && "
        "mkdir -p /etc/systemd/system/ar-hud.service.d && "
        "printf '[Service]\\nEnvironment=AR_HUD_NO_BLE=1\\n' > /etc/systemd/system/ar-hud.service.d/noble.conf && "
        "systemctl daemon-reload && echo DEPLOYED"
    )
    stream(c, f"echo {PASS} | sudo -S bash -lc '{deploy}'", label="deploy bins + service + drop-in")

    # TEST: stop ar-glove+smart-home, start ar-hud, check bluetooth NOT pulled.
    test = (
        "systemctl stop ar-glove smart-home 2>/dev/null; sleep 1; "
        "systemctl start ar-hud; sleep 9; "
        "echo '--- is-active (bluetooth ar-hud ar-glove smart-home) ---'; "
        "systemctl is-active bluetooth ar-hud ar-glove smart-home; "
        "echo '--- ar-hud log tail ---'; tail -6 /var/log/ar-hud.log 2>/dev/null; "
        "echo '--- screenshot ---'; "
        "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /tmp/bikefix.png 2>&1 && ls -la /tmp/bikefix.png"
    )
    stream(c, f"echo {PASS} | sudo -S bash -lc '{test}'", label="TEST: bike mode without bluetoothd")

    sftp = c.open_sftp()
    try:
        SHOT.parent.mkdir(parents=True, exist_ok=True)
        sftp.get("/tmp/bikefix.png", str(SHOT)); print(f"[shot -> {SHOT.name} {SHOT.stat().st_size}B]", flush=True)
    except Exception as ex:
        print(f"[shot MISS] {ex}", flush=True)
    sftp.close()

    # restore home (ar-hud stop drops conflict; bring back smart-home + ar-glove)
    restore = ("systemctl stop ar-hud 2>/dev/null; sleep 1; "
               "systemctl start smart-home; sleep 2; systemctl start ar-glove; sleep 3; "
               "systemctl is-active smart-home ar-glove")
    stream(c, f"echo {PASS} | sudo -S bash -lc '{restore}'", label="restore home")
    c.close()
    print("\n[done]", flush=True)


if __name__ == "__main__":
    main()
