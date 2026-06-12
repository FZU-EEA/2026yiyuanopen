"""SFTP-push ar-mode-switcher source to A7Z board for native cargo build.

Mirrors the pattern of push_ar_slint.py: skip target/, .git/, .cargo/,
__pycache__/, *.pyc. Does NOT build (executor session stays cheap).

Run:
    python push_mode_switcher.py
"""
from __future__ import annotations

import os
import posixpath
import sys
import time
from pathlib import Path

import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\ar-mode-switcher")
REMOTE_ROOT = "/home/radxa/ar-mode-switcher"

SKIP_DIRS = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
SKIP_EXT = {".pyc", ".pyo"}


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, timeout=120, label=None):
    if label:
        print(f"\n--- {label} ---")
    print(f"$ {cmd[:160]}{'...' if len(cmd) > 160 else ''}")
    chan = c.get_transport().open_session()
    chan.set_combine_stderr(True)
    chan.exec_command(cmd)
    t0 = time.time()
    out_chunks = []
    while True:
        if chan.recv_ready():
            out_chunks.append(chan.recv(8192).decode("utf-8", errors="replace"))
        elif chan.exit_status_ready():
            while chan.recv_ready():
                out_chunks.append(chan.recv(8192).decode("utf-8", errors="replace"))
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT] {timeout}s")
            chan.close()
            return -1, "".join(out_chunks)
        else:
            time.sleep(0.1)
    rc = chan.recv_exit_status()
    out = "".join(out_chunks)
    if out.strip():
        print(out.rstrip())
    print(f"[rc={rc}  elapsed={time.time()-t0:.1f}s]")
    return rc, out


def need_upload(local: Path, sftp, remote: str) -> bool:
    try:
        rstat = sftp.stat(remote)
    except FileNotFoundError:
        return True
    lstat = local.stat()
    return rstat.st_size != lstat.st_size or abs(rstat.st_mtime - lstat.st_mtime) > 2


def ensure_dir(sftp, remote: str, made: set):
    if remote in made:
        return
    parts = remote.strip("/").split("/")
    cur = ""
    for p in parts:
        cur = cur + "/" + p
        if cur in made:
            continue
        try:
            sftp.stat(cur)
        except FileNotFoundError:
            sftp.mkdir(cur)
        made.add(cur)


def mirror(sftp, lroot: Path, rroot: str):
    made = set()
    ensure_dir(sftp, rroot, made)
    uploaded = skipped = 0
    for dirpath, dirnames, filenames in os.walk(lroot):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = Path(dirpath).relative_to(lroot)
        rdir = posixpath.join(rroot, *rel.parts) if rel.parts else rroot
        ensure_dir(sftp, rdir, made)
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext in SKIP_EXT:
                continue
            local = Path(dirpath) / name
            remote = posixpath.join(rdir, name)
            if need_upload(local, sftp, remote):
                sftp.put(str(local), remote)
                sftp.utime(remote, (local.stat().st_atime, local.stat().st_mtime))
                uploaded += 1
                print(f"  + {remote}  ({local.stat().st_size:,}B)")
            else:
                skipped += 1
    print(f"\n[mirror] uploaded={uploaded}  skipped(unchanged)={skipped}")


def main():
    if not LOCAL_ROOT.exists():
        print(f"[!] LOCAL_ROOT missing: {LOCAL_ROOT}", file=sys.stderr)
        sys.exit(2)

    print(f"[*] connecting {HOST}")
    c = ssh()
    sftp = c.open_sftp()

    print(f"[*] mirror {LOCAL_ROOT}  ->  {HOST}:{REMOTE_ROOT}  (skip target/.git/.cargo)")
    mirror(sftp, LOCAL_ROOT, REMOTE_ROOT)
    sftp.close()

    # Verification listing — useful in the executor's report.
    run(c, f"ls -la {REMOTE_ROOT}/", label="remote root")
    run(c, f"ls -la {REMOTE_ROOT}/src/", label="remote src")

    c.close()
    print("\n[done]")


if __name__ == "__main__":
    main()
