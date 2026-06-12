"""Mirror ar-ble-hub to the A7Z, build --release, and run its unit test.

Read-only w.r.t. running services (build only; does NOT install/restart).
Usage: python push_ble_hub.py
"""
import os
import sys
import stat
from pathlib import Path
import paramiko

AR = dict(host="192.168.3.203", user="radxa", password="radxa")
LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\ar-ble-hub")
REMOTE_ROOT = "/home/radxa/ar-ble-hub"
SKIP_DIRS = {"target", ".git", "__pycache__", ".cargo", "node_modules"}


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(AR["host"], username=AR["user"], password=AR["password"],
              timeout=15, allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, timeout=900, label=None):
    if label:
        print(f"\n$ {label}")
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(f"[stderr] {err.rstrip()}")
    print(f"[rc={rc}]")
    return rc


def ensure_dir(sftp, remote, made):
    if remote in made:
        return
    parts = remote.strip("/").split("/")
    cur = ""
    for p in parts:
        cur += "/" + p
        if cur in made:
            continue
        try:
            sftp.stat(cur)
        except FileNotFoundError:
            sftp.mkdir(cur)
        made.add(cur)


def mirror(sftp, lroot, rroot):
    made = set()
    ensure_dir(sftp, rroot, made)
    n = 0
    for dirpath, dirnames, filenames in os.walk(lroot):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, lroot)
        rdir = rroot if rel == "." else f"{rroot}/" + rel.replace("\\", "/")
        ensure_dir(sftp, rdir, made)
        for f in filenames:
            lp = os.path.join(dirpath, f)
            rp = f"{rdir}/{f}"
            sftp.put(lp, rp)
            n += 1
            print(f"  put {rp}")
    return n


def main():
    print(f"[*] connect {AR['host']}")
    c = ssh()
    sftp = c.open_sftp()
    print(f"[*] mirror {LOCAL_ROOT} -> {AR['host']}:{REMOTE_ROOT}")
    n = mirror(sftp, LOCAL_ROOT, REMOTE_ROOT)
    print(f"[*] {n} files mirrored")
    sftp.close()

    rc_build = run(
        c,
        f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && cargo build --release 2>&1 | tail -60",
        label="cargo build --release",
    )
    rc_test = run(
        c,
        f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && cargo test --release 2>&1 | tail -40",
        label="cargo test --release",
    )
    print("\n==== SUMMARY ====")
    print(f"ar-ble-hub build: {'OK' if rc_build == 0 else 'FAIL'}")
    print(f"ar-ble-hub test : {'OK' if rc_test == 0 else 'FAIL'}")
    c.close()
    sys.exit(0 if (rc_build == 0 and rc_test == 0) else 1)


if __name__ == "__main__":
    main()
