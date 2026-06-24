"""Phase1 批1 验证:构建+部署 ar-ble-hub(锁 0xFFE1 + helmet_sock),设 AR_HELMET_ADDR
重启 ar-glove,等头盔连上,板上 unix-socket 读 /run/ar-helmet.sock 抓转发的遥测帧。
期望:收到 'HR:..;SPD:..' 帧(桌面静止多为 HR:0;SPD:0)。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LROOT = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub")
RROOT = "/home/radxa/ar-ble-hub"
PROD = "/usr/local/bin/ar-ble-hub"
HELMET = "F7:AD:3C:B5:1A:D5"
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_p1plumb.out.txt")

SOCK_READER = r'''import socket, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    s.connect("/run/ar-helmet.sock")
except Exception as e:
    print("SOCK-CONNECT-FAIL", e); raise SystemExit
s.settimeout(16)
buf = b""; t0 = time.time()
try:
    while time.time() - t0 < 16:
        d = s.recv(256)
        if d: buf += d
except Exception:
    pass
print("SOCK-FRAMES-BEGIN")
print(buf.decode("utf-8", "replace"))
print("SOCK-FRAMES-END count_lines=%d" % buf.count(b"\n"))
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
    with sftp.open("/tmp/_sockread.py", "w") as fh:
        fh.write(SOCK_READER)
    sftp.close()
    print("[mirror] %d files" % n, flush=True)

    if stream(c, "source $HOME/.cargo/env && cd %s && cargo build 2>&1 | tail -25" % RROOT,
              label="cargo build ar-ble-hub") != 0:
        print("[ABORT build]"); c.close(); sys.exit(2)

    drop = ("mkdir -p /etc/systemd/system/ar-glove.service.d && "
            "printf '[Service]\\nEnvironment=AR_HELMET_ADDR=%s\\n' "
            "> /etc/systemd/system/ar-glove.service.d/helmet.conf && "
            "install -m 755 %s/target/debug/ar-ble-hub %s && "
            "systemctl daemon-reload && systemctl restart ar-glove" % (HELMET, RROOT, PROD))
    stream(c, "echo %s | sudo -S bash -lc '%s'" % (PASS, drop), label="deploy + AR_HELMET_ADDR + restart")

    print("\n[*] 等 22s 头盔连上+出帧 ...", flush=True); time.sleep(22)

    # read the unix socket from the board (as root) for ~16s
    i, o, e = c.exec_command("echo %s | sudo -S python3 /tmp/_sockread.py" % PASS, get_pty=True, timeout=40)
    sock_out = o.read().decode("utf-8", "replace")

    # ar-glove log: helmet-related lines
    i2, o2, e2 = c.exec_command(
        "echo %s | sudo -S sh -c \"sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log "
        "| grep -iE 'helmet|telemetry char|notify enabled|socket' | tail -15\"" % PASS,
        get_pty=True, timeout=30)
    log_out = o2.read().decode("utf-8", "replace")
    c.close()

    text = "==== SOCKET READER ====\n" + sock_out + "\n==== AR-GLOVE LOG ====\n" + log_out
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    frames = sock_out.count("HR:")
    print("[wrote %s] socket HR: frames=%d" % (OUT.name, frames), flush=True)
    print("[verdict]", "PLUMB OK (helmet frames on socket)" if frames > 0 else "NEED REVIEW (see file)", flush=True)


if __name__ == "__main__":
    main()
