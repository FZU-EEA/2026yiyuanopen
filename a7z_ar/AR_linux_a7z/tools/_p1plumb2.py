"""批1 重测(正确投递 AR_HELMET_ADDR drop-in,sftp 文件法,不重编):
重启 ar-glove → 验 env → 等头盔连上 → 读 /run/ar-helmet.sock 抓帧 + 看日志。"""
from __future__ import annotations
import sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
HELMET = "DF:05:9A:DD:24:06"
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_p1plumb2.out.txt")

HELMET_CONF = "[Service]\nEnvironment=AR_HELMET_ADDR=%s\n" % HELMET

SOCK_READER = r'''import socket, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    s.connect("/run/ar-helmet.sock")
except Exception as e:
    print("SOCK-CONNECT-FAIL", e); raise SystemExit
s.settimeout(18)
buf = b""; t0 = time.time()
try:
    while time.time() - t0 < 18:
        d = s.recv(256)
        if d: buf += d
except Exception:
    pass
print("SOCK-FRAMES-BEGIN")
print(buf.decode("utf-8", "replace"))
print("SOCK-FRAMES-END lines=%d" % buf.count(b"\n"))
'''

SETUP = r'''#!/bin/bash
mkdir -p /etc/systemd/system/ar-glove.service.d
install -m 644 /tmp/helmet.conf /etc/systemd/system/ar-glove.service.d/helmet.conf
systemctl daemon-reload
echo "===== AR_HELMET_ADDR env ====="
systemctl show ar-glove.service -p Environment --value | tr ' ' '\n' | grep -i HELMET || echo "NOT SET"
systemctl restart ar-glove.service
'''


def main():
    c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=15, allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    sftp.open("/tmp/helmet.conf", "w").write(HELMET_CONF)
    sftp.open("/tmp/_setup.sh", "w").write(SETUP)
    sftp.open("/tmp/_sockread.py", "w").write(SOCK_READER)
    sftp.close()

    i, o, e = c.exec_command("echo %s | sudo -S bash /tmp/_setup.sh" % PASS, get_pty=True, timeout=40)
    setup_out = o.read().decode("utf-8", "replace")
    print(setup_out, flush=True)

    print("[*] 等 24s 头盔连上+出帧 ...", flush=True); time.sleep(24)

    i, o, e = c.exec_command("echo %s | sudo -S python3 /tmp/_sockread.py" % PASS, get_pty=True, timeout=40)
    sock_out = o.read().decode("utf-8", "replace")

    i2, o2, e2 = c.exec_command(
        "echo %s | sudo -S sh -c \"sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log "
        "| grep -iE 'helmet|telemetry char|notify|frame|socket' | tail -18\"" % PASS,
        get_pty=True, timeout=30)
    log_out = o2.read().decode("utf-8", "replace")
    c.close()

    text = setup_out + "\n==== SOCKET ====\n" + sock_out + "\n==== LOG ====\n" + log_out
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    frames = sock_out.count("HR:")
    print("[wrote %s] socket HR: frames=%d" % (OUT.name, frames), flush=True)
    print("[verdict]", "PLUMB OK" if frames > 0 else "NEED REVIEW (see file)", flush=True)


if __name__ == "__main__":
    main()
