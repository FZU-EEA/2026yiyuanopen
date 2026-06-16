"""Phase1 批2 端到端:构建+部署 ar-hud(从 unix socket 读头盔遥测),起 ar-hud
(ar-glove 已在喂 socket)→ 看 HUD source=socket + 截图(应渲染 HR/SPD)。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LROOT = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint")
RROOT = "/home/radxa/ar-hud-slint"
PROD = "/usr/local/bin/ar-hud"
SVC = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\systemd\ar-hud.service")
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
SHOT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\bike-helmet-telem.png")

TEST = r'''#!/bin/bash
install -m 644 /tmp/ar-hud.service.new /etc/systemd/system/ar-hud.service
rm -f /etc/systemd/system/ar-hud.service.d/noble.conf 2>/dev/null
rmdir /etc/systemd/system/ar-hud.service.d 2>/dev/null
systemctl daemon-reload
echo "===== ar-hud env (NO_BLE / HELMET_SOCK) ====="
systemctl show ar-hud.service -p Environment --value | tr ' ' '\n' | grep -iE "NO_BLE|HELMET_SOCK"
systemctl stop smart-home 2>/dev/null
sleep 1
systemctl start ar-hud
sleep 11
echo "===== is-active (ar-hud ar-glove bluetooth) ====="
systemctl is-active ar-hud ar-glove bluetooth
echo "===== ar-hud log: HUD source / socket ====="
journalctl -u ar-hud.service -n 40 --no-pager -o cat 2>/dev/null | grep -iE "HUD source|helmet socket|socket connected" | tail -6
echo "===== screenshot ====="
DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /tmp/bhelm.png && ls -la /tmp/bhelm.png
echo "===== restore home ====="
systemctl stop ar-hud 2>/dev/null; sleep 1; systemctl start smart-home; sleep 2
echo "restored:"; systemctl is-active smart-home ar-glove
'''


def ssh():
    c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20, allow_agent=False, look_for_keys=False)
    return c


def stream(c, cmd, timeout=1800, label=""):
    print("\n=== %s ===" % label, flush=True)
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
            print("\n[TIMEOUT]"); ch.close(); return -1
        else:
            time.sleep(0.1)
    rc = ch.recv_exit_status(); print("\n[rc=%d %ds]" % (rc, time.time() - t0), flush=True); return rc


def main():
    c = ssh()
    sftp = c.open_sftp(); made = set()
    def ed(r):
        cur = ""
        for p in r.strip("/").split("/"):
            cur += "/" + p
            if cur in made: continue
            try: sftp.stat(cur)
            except FileNotFoundError: sftp.mkdir(cur)
            made.add(cur)
    ed(RROOT); n = 0
    for dp, dn, fn in os.walk(LROOT):
        dn[:] = [d for d in dn if d not in SKIP]
        rel = os.path.relpath(dp, LROOT)
        rd = RROOT if rel == "." else RROOT + "/" + rel.replace("\\", "/")
        ed(rd)
        for f in fn:
            if f.endswith((".pyc", ".pyo")): continue
            sftp.put(os.path.join(dp, f), rd + "/" + f); n += 1
    sftp.put(str(SVC), "/tmp/ar-hud.service.new")
    sftp.open("/tmp/_b2.sh", "w").write(TEST)
    sftp.close()
    print("[mirror] %d files" % n, flush=True)

    if stream(c, "source $HOME/.cargo/env && cd %s && cargo build 2>&1 | tail -25" % RROOT,
              label="cargo build ar-hud") != 0:
        print("[ABORT build]"); c.close(); sys.exit(2)
    stream(c, "echo %s | sudo -S install -m 755 %s/target/debug/ar-hud %s" % (PASS, RROOT, PROD),
           label="install ar-hud")
    stream(c, "echo %s | sudo -S bash /tmp/_b2.sh" % PASS, label="deploy svc + test + screenshot")

    sftp = c.open_sftp()
    try:
        SHOT.parent.mkdir(parents=True, exist_ok=True)
        sftp.get("/tmp/bhelm.png", str(SHOT)); print("[shot -> %s %dB]" % (SHOT.name, SHOT.stat().st_size), flush=True)
    except Exception as ex:
        print("[shot MISS] %s" % ex, flush=True)
    sftp.close(); c.close()
    print("[done]", flush=True)


if __name__ == "__main__":
    main()
