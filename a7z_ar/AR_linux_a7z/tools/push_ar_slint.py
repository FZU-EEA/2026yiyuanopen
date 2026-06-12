"""SFTP-push ar-hud-slint source to A7Z board for native cargo build.

Excludes target/ (giant), .git/, .cargo/ (board uses native build, not the
cross-compile sysroot config), __pycache__/, *.pyc.

Run:
    python push_ar_slint.py
    python push_ar_slint.py build       # also kicks off cargo build --release on the board
    python push_ar_slint.py run         # build + run with GATEWAY_URL pointing at qsm368zp
"""
from __future__ import annotations

import os
import posixpath
import stat as st
import sys
import time
from pathlib import Path

import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint")
REMOTE_ROOT = "/home/radxa/ar-hud-slint"

# Gateway link config — wired in here so `run` mode is one command.
GW_URL = "http://192.168.3.200:8765"
GW_TOKEN_FILE = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\.ar_token")  # AR_TOKEN=...

SKIP_DIRS = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
SKIP_EXT = {".pyc", ".pyo"}


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, timeout=900, label=None, stream=False):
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
            data = chan.recv(8192).decode("utf-8", errors="replace")
            out_chunks.append(data)
            if stream:
                sys.stdout.write(data)
                sys.stdout.flush()
        elif chan.exit_status_ready():
            while chan.recv_ready():
                data = chan.recv(8192).decode("utf-8", errors="replace")
                out_chunks.append(data)
                if stream:
                    sys.stdout.write(data)
                    sys.stdout.flush()
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT] {timeout}s")
            chan.close()
            return -1, "".join(out_chunks)
        else:
            time.sleep(0.1)
    rc = chan.recv_exit_status()
    out = "".join(out_chunks)
    if not stream and out.strip():
        print(out.rstrip())
    print(f"[rc={rc}  elapsed={time.time()-t0:.1f}s]")
    return rc, out


def need_upload(local: Path, sftp, remote: str) -> bool:
    """Skip files whose remote mtime+size already match local."""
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
                # Preserve mtime so subsequent runs short-circuit.
                sftp.utime(remote, (local.stat().st_atime, local.stat().st_mtime))
                uploaded += 1
                if uploaded <= 10 or uploaded % 20 == 0:
                    print(f"  + {remote}  ({local.stat().st_size:,}B)")
            else:
                skipped += 1
    print(f"\n[mirror] uploaded={uploaded}  skipped(unchanged)={skipped}")


def read_token() -> str:
    if not GW_TOKEN_FILE.exists():
        return ""
    for line in GW_TOKEN_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("AR_TOKEN="):
            return line.split("=", 1)[1].strip()
    return ""


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "sync"

    print(f"[*] connecting {HOST}")
    c = ssh()
    sftp = c.open_sftp()

    print(f"[*] mirror {LOCAL_ROOT}  ->  {HOST}:{REMOTE_ROOT}  (skip target/.git/.cargo)")
    mirror(sftp, LOCAL_ROOT, REMOTE_ROOT)
    sftp.close()

    if mode in ("build", "run"):
        # On-board cargo build — first run pulls ~200 deps (slint + bluer +
        # tokio + reqwest + tokio-tungstenite), 5-15 min depending on net.
        rc, _ = run(
            c,
            f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && cargo build --release 2>&1 | tail -120",
            timeout=1800,
            label="cargo build --release",
            stream=True,
        )
        if rc != 0:
            print("[build FAILED]")
            c.close()
            sys.exit(rc)

    if mode == "run":
        token = read_token()
        if not token:
            print("[!] no AR_TOKEN found; skipping run")
            c.close()
            sys.exit(2)
        # Stop the prod systemd unit so we don't fight for DISPLAY/keys.
        run(c, "echo radxa | sudo -S systemctl stop ar-hud.service 2>&1 || true",
            label="stop prod ar-hud.service")
        # Launch in --demo so we don't depend on a real BLE bike sensor;
        # the gateway client runs in parallel regardless of HUD source.
        cmd = (
            f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && "
            f"DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 "
            f"SLINT_BACKEND=winit "
            f"GATEWAY_URL={GW_URL} GATEWAY_TOKEN={token} "
            f"RUST_LOG=info,gateway_client=debug "
            f"timeout 20 ./target/release/ar-hud --demo 2>&1 | head -80"
        )
        run(c, cmd, timeout=40, label="run for 20s (foreground)", stream=True)

    c.close()
    print("\n[done]")


if __name__ == "__main__":
    main()
