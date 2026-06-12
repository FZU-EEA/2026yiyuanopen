"""Sync E:\\2026socgit\\a7z_ar\\smart_home_slint_a7z\\ to A7Z (192.168.3.203),
optionally cargo-build + deploy + start.

Modes:
    python push_smart_home_a7z.py            # sync only
    python push_smart_home_a7z.py build      # sync + cargo build --release
    python push_smart_home_a7z.py deploy     # sync + build + install + restart + scrot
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

LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\smart_home_slint_a7z")
REMOTE_ROOT = "/home/radxa/smart_home_slint"
REMOTE_BIN_SRC = "/home/radxa/smart_home_slint/target/release/smart_home"
PROD_BIN_DST = "/opt/smart_home_slint/smart_home"
PROD_SERVICE_DST = "/etc/systemd/system/smart-home.service"
TOKEN_ENV_DST = "/etc/smart-home-client/env"
LOCAL_TOKEN_CACHE = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\.ar_token")
SCREENSHOT_OUT = Path(
    r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\smart-home-on-a7z.png"
)

SKIP_DIRS = {"target", ".git", "__pycache__", ".cargo", "node_modules"}
SKIP_EXT = {".pyc", ".pyo", ".bak"}


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(
        hostname=HOST, username=USER, password=PASS,
        timeout=20, allow_agent=False, look_for_keys=False,
    )
    return c


def read_token() -> str:
    if not LOCAL_TOKEN_CACHE.exists():
        raise SystemExit(f"missing token cache: {LOCAL_TOKEN_CACHE}")
    for line in LOCAL_TOKEN_CACHE.read_text(encoding="utf-8").splitlines():
        if line.startswith("AR_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("AR_TOKEN= not in token cache")


def shquote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def stream_run(c, cmd, timeout=1800, label=None):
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
            sys.stdout.write(data); sys.stdout.flush()
        elif chan.exit_status_ready():
            while chan.recv_ready():
                data = chan.recv(8192).decode("utf-8", errors="replace")
                out_chunks.append(data)
                sys.stdout.write(data); sys.stdout.flush()
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT] {timeout}s"); chan.close()
            return -1, "".join(out_chunks)
        else:
            time.sleep(0.1)
    rc = chan.recv_exit_status()
    print(f"\n[rc={rc} elapsed={time.time()-t0:.1f}s]")
    return rc, "".join(out_chunks)


def quiet_run(c, cmd, label=None, ok_nonzero=False):
    if label:
        print(f"\n--- {label} ---")
    print(f"$ {cmd[:160]}{'...' if len(cmd) > 160 else ''}")
    stdin, stdout, stderr = c.exec_command(cmd, timeout=120)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip(): print(out.rstrip())
    if err.strip() and "[sudo]" not in err: print(f"[stderr] {err.rstrip()}")
    print(f"[rc={rc}]")
    if rc != 0 and not ok_nonzero:
        raise SystemExit(f"failed: {cmd}")
    return rc, out


def sudo_run(c, cmd, label=None, ok_nonzero=False):
    return quiet_run(
        c,
        f"echo {PASS} | sudo -S bash -lc {shquote(cmd)}",
        label=label, ok_nonzero=ok_nonzero,
    )


def need_upload(local: Path, sftp, remote: str) -> bool:
    try:
        rstat = sftp.stat(remote)
    except FileNotFoundError:
        return True
    lstat = local.stat()
    return rstat.st_size != lstat.st_size or abs(rstat.st_mtime - lstat.st_mtime) > 2


def ensure_dir(sftp, remote: str, made: set):
    parts = remote.strip("/").split("/")
    cur = ""
    for p in parts:
        cur = cur + "/" + p
        if cur in made: continue
        try: sftp.stat(cur)
        except FileNotFoundError: sftp.mkdir(cur)
        made.add(cur)


def mirror(sftp, lroot: Path, rroot: str):
    made = set(); ensure_dir(sftp, rroot, made)
    uploaded = skipped = 0
    for dirpath, dirnames, filenames in os.walk(lroot):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = Path(dirpath).relative_to(lroot)
        rdir = posixpath.join(rroot, *rel.parts) if rel.parts else rroot
        ensure_dir(sftp, rdir, made)
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext in SKIP_EXT: continue
            local = Path(dirpath) / name
            remote = posixpath.join(rdir, name)
            if need_upload(local, sftp, remote):
                sftp.put(str(local), remote)
                sftp.utime(remote, (local.stat().st_atime, local.stat().st_mtime))
                uploaded += 1
                if uploaded <= 10 or uploaded % 20 == 0:
                    print(f"  + {remote} ({local.stat().st_size:,}B)")
            else:
                skipped += 1
    print(f"\n[mirror] uploaded={uploaded} skipped={skipped}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "sync"
    print(f"[*] connect {HOST}")
    c = ssh()

    print(f"[*] mirror {LOCAL_ROOT} -> {HOST}:{REMOTE_ROOT}")
    sftp = c.open_sftp()
    mirror(sftp, LOCAL_ROOT, REMOTE_ROOT)
    sftp.close()

    if mode in ("build", "deploy"):
        rc, _ = stream_run(
            c,
            f"source $HOME/.cargo/env && cd {REMOTE_ROOT} && cargo build --release 2>&1 | tail -80",
            timeout=1800,
            label="cargo build --release",
        )
        if rc != 0:
            print("[build FAILED]"); c.close(); sys.exit(rc)

    if mode == "deploy":
        token = read_token()
        print(f"[*] using GATEWAY_TOKEN ({len(token)} chars)")

        # Install binary into /opt
        sudo_run(c, f"mkdir -p /opt/smart_home_slint && install -m 755 {REMOTE_BIN_SRC} {PROD_BIN_DST} && ls -la {PROD_BIN_DST}", label="install binary")

        # Push service via /tmp staging
        print("\n--- push service unit ---")
        sftp = c.open_sftp()
        sftp.put(str(LOCAL_ROOT / "tools" / "smart-home.service"), "/tmp/smart-home.service.new")
        sftp.close()
        sudo_run(c, f"install -m 644 /tmp/smart-home.service.new {PROD_SERVICE_DST} && rm -f /tmp/smart-home.service.new")

        # Write token env file (0600)
        sudo_run(
            c,
            f"mkdir -p /etc/smart-home-client && umask 077 && printf 'BACKEND_TOKEN=%s\\n' {shquote(token)} > {TOKEN_ENV_DST} && chmod 600 {TOKEN_ENV_DST} && ls -la {TOKEN_ENV_DST}",
            label="write token env file",
        )

        # Switch services: stop ar-hud (conflict declared in unit), start smart-home
        sudo_run(c, "systemctl daemon-reload", label="systemd reload")
        sudo_run(c, "systemctl stop ar-hud.service 2>&1 || true", label="stop ar-hud", ok_nonzero=True)
        sudo_run(c, "systemctl enable smart-home.service 2>&1 || true; systemctl restart smart-home.service", label="enable+restart smart-home")
        time.sleep(8)
        sudo_run(c, "systemctl status smart-home.service --no-pager | head -20", label="post-restart status", ok_nonzero=True)
        sudo_run(c, "tail -30 /var/log/smart_home.log 2>&1 | tail -30", label="log tail", ok_nonzero=True)

        # Screenshot
        sudo_run(
            c,
            "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /home/radxa/shot.png 2>&1 && ls -la /home/radxa/shot.png",
            label="screenshot",
        )
        SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
        sftp = c.open_sftp()
        sftp.get("/home/radxa/shot.png", str(SCREENSHOT_OUT))
        sftp.close()
        print(f"\n[+] screenshot -> {SCREENSHOT_OUT} ({SCREENSHOT_OUT.stat().st_size:,}B)")

    c.close()
    print("\n[done]")


if __name__ == "__main__":
    main()
