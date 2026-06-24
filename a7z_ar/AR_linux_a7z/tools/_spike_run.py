"""Phase0 双裸-L2CAP spike:构建+部署带头盔 reader 的 ar-ble-hub,设 AR_HELMET_ADDR,
重启 ar-glove,等 ~75s,抓日志判手套+头盔能否并发 streaming。

成功判据:日志里 glove + helmet 两路 'frame stream alive' 都持续涨。
失败判据:helmet 'link error' / connect EBUSY / 一路掉。
"""
from __future__ import annotations
import os
import sys
import time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub")
REMOTE_ROOT = "/home/radxa/ar-ble-hub"
PROD = "/usr/local/bin/ar-ble-hub"
HELMET = "F7:AD:3C:B5:1A:D5"
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_spike.out.txt")


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def stream(c, cmd, timeout=1800, label=""):
    print(f"\n=== {label} ===", flush=True)
    ch = c.get_transport().open_session()
    ch.set_combine_stderr(True)
    ch.exec_command(cmd)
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
    rc = ch.recv_exit_status()
    print(f"\n[rc={rc} {time.time()-t0:.0f}s]", flush=True)
    return rc


def main():
    c = ssh()
    sftp = c.open_sftp()
    made = set()
    def ed(r):
        cur = ""
        for p in r.strip("/").split("/"):
            cur += "/" + p
            if cur in made: continue
            try: sftp.stat(cur)
            except FileNotFoundError: sftp.mkdir(cur)
            made.add(cur)
    ed(REMOTE_ROOT)
    n = 0
    for dp, dn, fn in os.walk(LOCAL_ROOT):
        dn[:] = [d for d in dn if d not in SKIP]
        rel = os.path.relpath(dp, LOCAL_ROOT)
        rd = REMOTE_ROOT if rel == "." else f"{REMOTE_ROOT}/" + rel.replace("\\", "/")
        ed(rd)
        for f in fn:
            sftp.put(os.path.join(dp, f), f"{rd}/{f}"); n += 1
    sftp.close()
    print(f"[mirror] {n} files", flush=True)

    env = f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && "
    if stream(c, env + "cargo build 2>&1 | tail -35", label="cargo build (debug)") != 0:
        print("\n[ABORT] 构建失败", flush=True); c.close(); sys.exit(2)

    drop = ("mkdir -p /etc/systemd/system/ar-glove.service.d && "
            f"printf \"[Service]\\nEnvironment=AR_HELMET_ADDR={HELMET}\\n\" "
            "> /etc/systemd/system/ar-glove.service.d/helmet.conf && "
            f"install -m 755 {REMOTE_ROOT}/target/debug/ar-ble-hub {PROD} && "
            "systemctl daemon-reload && systemctl restart ar-glove.service")
    stream(c, f"echo {PASS} | sudo -S bash -lc '{drop}'", label="install + AR_HELMET_ADDR drop-in + restart")

    print("\n[*] 等 25s 让双链建立+streaming ...", flush=True)
    time.sleep(25)

    cap = ("sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log | "
           "grep -E 'glove frame stream alive|helmet L2CAP ATT connected|GATT attr|"
           "telemetry char located|notify\\+poll|helmet POLL-READ|helmet NOTIFY|poll-read empty|"
           "helmet link|read timeout|UUID not found|DUAL-LINK|EBUSY|Disallowed|Invalid|os error' | tail -90")
    _i, o, _e = c.exec_command(f"echo {PASS} | sudo -S sh -c \"{cap}\"", get_pty=True, timeout=40)
    text = o.read().decode("utf-8", "replace")
    c.close()
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    # ASCII summary
    g = text.count("glove frame stream alive")
    hdata = text.count("helmet POLL-READ") + text.count("helmet NOTIFY")
    hempty = text.count("poll-read empty")
    print(f"[wrote {OUT.name}] glove-alive={g}  helmet-DATA={hdata}  helmet-empty={hempty}", flush=True)
    if g > 0 and hdata > 0:
        verdict = "FULL OK — dual link + REAL helmet telemetry"
    elif g > 0 and hempty > 0:
        verdict = "DUAL OK, helmet connects but EMPTY (idle/no sensors on desk)"
    else:
        verdict = "NEED REVIEW (see file)"
    print("[verdict]", verdict, flush=True)


if __name__ == "__main__":
    main()
