"""Bug2 步骤2:部署带 AR_GLOVE_TRACE 埋点的 ar-ble-hub(debug)+ 开 trace 重启 ar-glove。

mirror → cargo build(debug)→ cargo test → install /usr/local/bin → 写 trace drop-in
→ daemon-reload → restart ar-glove。失败则不动正在跑的服务。
之后用户捏合,再用 _p2_capture.py 读 trace 行并关掉 trace。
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
SKIP = {"target", ".git", "__pycache__", ".cargo", "node_modules"}


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def stream(c, cmd, timeout=1800, label=""):
    print(f"\n=== {label} ===\n$ {cmd[:130]}", flush=True)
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
    # mirror source
    sftp = c.open_sftp()
    made = set()
    def ed(r):
        parts = r.strip("/").split("/"); cur = ""
        for p in parts:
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
    if stream(c, env + "cargo test 2>&1 | tail -40", label="cargo test (debug)") != 0:
        print("\n[ABORT] 测试/编译失败", flush=True); c.close(); sys.exit(1)
    if stream(c, env + "cargo build 2>&1 | tail -40", label="cargo build (debug)") != 0:
        print("\n[ABORT] 构建失败", flush=True); c.close(); sys.exit(2)

    drop = ("mkdir -p /etc/systemd/system/ar-glove.service.d && "
            "printf \"[Service]\\nEnvironment=AR_GLOVE_TRACE=1\\n\" "
            "> /etc/systemd/system/ar-glove.service.d/trace.conf && "
            f"install -m 755 {REMOTE_ROOT}/target/debug/ar-ble-hub {PROD} && "
            "systemctl daemon-reload && systemctl restart ar-glove.service")
    stream(c, f"echo {PASS} | sudo -S bash -lc '{drop}'", label="install + trace drop-in + restart ar-glove")
    time.sleep(6)
    stream(c, f"echo {PASS} | sudo -S bash -lc 'systemctl is-active ar-glove; "
              "echo AR_GLOVE_TRACE drop-in:; cat /etc/systemd/system/ar-glove.service.d/trace.conf'",
           label="status")
    c.close()
    print("\n[done] 现在让用户捏合,再跑 _p2_capture.py", flush=True)


if __name__ == "__main__":
    main()
