"""验证 name-scan:构建+部署带扫描的 ar-ble-hub + ar-glove.service(AR_HELMET=1,
撤掉 AR_HELMET_ADDR 硬编码),ar-glove 应自动扫 200helmet 取当前地址连上 → socket 出帧。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LROOT = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub")
RROOT = "/home/radxa/ar-ble-hub"
PROD = "/usr/local/bin/ar-ble-hub"
SVC = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub\tools\ar-glove.service")
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_p1scan.out.txt")

SOCK_READER = r'''import socket, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    s.connect("/run/ar-helmet.sock")
except Exception as e:
    print("SOCK-CONNECT-FAIL", e); raise SystemExit
s.settimeout(16); buf = b""; t0 = time.time()
try:
    while time.time() - t0 < 16:
        d = s.recv(256)
        if d: buf += d
except Exception:
    pass
print("FRAMES:"); print(buf.decode("utf-8", "replace")); print("lines=%d" % buf.count(b"\n"))
'''

DEPLOY = r'''#!/bin/bash
rm -f /etc/systemd/system/ar-glove.service.d/helmet.conf 2>/dev/null
rmdir /etc/systemd/system/ar-glove.service.d 2>/dev/null
install -m 644 /tmp/ar-glove.service.new /etc/systemd/system/ar-glove.service
install -m 755 /home/radxa/ar-ble-hub/target/debug/ar-ble-hub /usr/local/bin/ar-ble-hub
systemctl daemon-reload
echo "===== AR_HELMET env (期望 AR_HELMET=1, 无 AR_HELMET_ADDR) ====="
systemctl show ar-glove.service -p Environment --value | tr ' ' '\n' | grep -i HELMET || echo NONE
systemctl restart ar-glove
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
            sftp.put(os.path.join(dp, f), rd + "/" + f); n += 1
    sftp.put(str(SVC), "/tmp/ar-glove.service.new")
    sftp.open("/tmp/_dep.sh", "w").write(DEPLOY)
    sftp.open("/tmp/_sockread.py", "w").write(SOCK_READER)
    sftp.close()
    print("[mirror] %d files" % n, flush=True)

    if stream(c, "source $HOME/.cargo/env && cd %s && cargo build 2>&1 | tail -20" % RROOT,
              label="cargo build ar-ble-hub") != 0:
        print("[ABORT build]"); c.close(); sys.exit(2)
    i, o, e = c.exec_command("echo %s | sudo -S bash /tmp/_dep.sh" % PASS, get_pty=True, timeout=40)
    print(o.read().decode("utf-8", "replace"), flush=True)

    print("[*] 等 30s 扫描+连接+出帧 ...", flush=True); time.sleep(30)

    i, o, e = c.exec_command("echo %s | sudo -S python3 /tmp/_sockread.py" % PASS, get_pty=True, timeout=40)
    sock_out = o.read().decode("utf-8", "replace")
    i2, o2, e2 = c.exec_command(
        "echo %s | sudo -S sh -c \"sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log "
        "| grep -iE 'find done|devices=|address discovered|telemetry char|notify enabled|helmet L2CAP|not found' | tail -12\"" % PASS,
        get_pty=True, timeout=30)
    log_out = o2.read().decode("utf-8", "replace")
    c.close()

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("==== SOCKET ====\n" + sock_out + "\n==== LOG ====\n" + log_out)
    frames = sock_out.count("HR:")
    print("[wrote %s] socket HR: frames=%d" % (OUT.name, frames), flush=True)
    print("[verdict]", "SCAN OK (auto-found helmet + frames)" if frames > 0 else "NEED REVIEW", flush=True)


if __name__ == "__main__":
    main()
