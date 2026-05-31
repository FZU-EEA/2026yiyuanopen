"""Deploy backend Phase 9 changes to qsm368zp gateway (192.168.3.200).

Steps:
  1. SSH connect, back up current main.py / models.py / .service / .env
     under /opt/smart-home-backend/.bak-phase9/
  2. SFTP push the 3 updated files
     - main.py     -> /opt/smart-home-backend/smart_home_backend/main.py
     - models.py   -> /opt/smart-home-backend/smart_home_backend/models.py
     - .service    -> /etc/systemd/system/smart-home-backend.service
  3. Generate AR_TOKEN (24-byte url-safe) iff /etc/smart-home-backend.env
     does not already exist; write AR_TOKEN=... there with mode 0600.
  4. systemctl daemon-reload && systemctl restart smart-home-backend
  5. Sleep 3s, show last 30 log lines, and curl smoke tests:
       - 127.0.0.1 /api/state            -> rc=200 (existing path)
       - 127.0.0.1 /api/ar/snapshot      -> rc=200 (loopback exempt)
       - 192.168.3.200 /api/ar/snapshot  -> rc=401 (no token)
       - 192.168.3.200 with token        -> rc=200 + size
  6. Print AR_TOKEN to stdout so the caller can record it.

Idempotent: re-runs only refresh code; .env is created once and reused.
"""
from __future__ import annotations

import posixpath
import secrets
import sys
import time
from pathlib import Path

import paramiko

HOST = "192.168.3.200"
USER = "root"
PASS = "root"

LOCAL_ROOT = Path(r"E:\2026socgit\smart-home-backend")
FILES = [
    (LOCAL_ROOT / "smart_home_backend" / "main.py",
     "/opt/smart-home-backend/smart_home_backend/main.py"),
    (LOCAL_ROOT / "smart_home_backend" / "models.py",
     "/opt/smart-home-backend/smart_home_backend/models.py"),
    (LOCAL_ROOT / "smart-home-backend.service",
     "/etc/systemd/system/smart-home-backend.service"),
]
BACKUP_DIR = "/opt/smart-home-backend/.bak-phase9"
ENV_FILE = "/etc/smart-home-backend.env"


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, ok_nonzero=False, label=None):
    if label:
        print(f"\n--- {label} ---")
    print(f"$ {cmd}")
    stdin, stdout, stderr = c.exec_command(cmd, timeout=60, get_pty=False)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(f"[stderr] {err.rstrip()}")
    if rc != 0 and not ok_nonzero:
        raise SystemExit(f"command failed rc={rc}: {cmd}")
    print(f"[rc={rc}]")
    return rc, out, err


def main():
    print(f"[*] connecting {HOST}")
    c = ssh()

    # Step 1: backup
    run(c, f"mkdir -p {BACKUP_DIR}", label="backup current files")
    ts = time.strftime("%Y%m%dT%H%M%S")
    for _, remote in FILES:
        bname = posixpath.basename(remote)
        run(c, f"test -f {remote} && cp -a {remote} {BACKUP_DIR}/{bname}.{ts} || echo 'no prior {remote}'",
            ok_nonzero=True)

    # Step 2: SFTP push (via /tmp staging so install -m gives canonical perms)
    print("\n--- pushing files ---")
    sftp = c.open_sftp()
    staged = []
    for local, remote in FILES:
        tmp = f"/tmp/{posixpath.basename(remote)}.new"
        print(f"  put {local}  ->  {tmp}  ({local.stat().st_size:,}B)")
        sftp.put(str(local), tmp)
        staged.append((tmp, remote))
    sftp.close()

    print("\n--- installing into place ---")
    for tmp, remote in staged:
        run(c, f"install -m 644 {tmp} {remote} && rm -f {tmp}")

    # Step 3: generate token if .env missing
    rc, out, _ = run(c, f"test -f {ENV_FILE} && cat {ENV_FILE} || echo 'NOENV'",
                     ok_nonzero=True, label="check existing token")
    if "NOENV" in out:
        token = secrets.token_urlsafe(24)
        print(f"[*] generating new AR_TOKEN={token}")
        # Atomic write via /tmp then chmod
        run(c, f"umask 077 && printf 'AR_TOKEN=%s\\n' {token} > {ENV_FILE} && chmod 600 {ENV_FILE} && ls -la {ENV_FILE}")
    else:
        token_line = [l for l in out.splitlines() if l.startswith("AR_TOKEN=")]
        token = token_line[0].split("=", 1)[1].strip() if token_line else ""
        print(f"[*] reusing existing AR_TOKEN ({len(token)} chars)")

    if not token:
        raise SystemExit("AR_TOKEN missing/empty — abort")

    # Step 4: reload + restart
    run(c, "systemctl daemon-reload", label="systemd reload")
    run(c, "systemctl restart smart-home-backend.service", label="restart backend")
    time.sleep(3)
    run(c, "systemctl is-active smart-home-backend.service", label="post-restart status")
    run(c, "systemctl status smart-home-backend.service --no-pager | head -15", ok_nonzero=True)
    run(c, "tail -30 /var/log/smart-home-backend.log 2>&1 | tail -30", ok_nonzero=True,
        label="log tail")

    # Step 5: smoke tests
    print("\n--- smoke tests ---")
    run(c, "curl -s -o /dev/null -w 'state-loopback rc=%{http_code} size=%{size_download}\\n' http://127.0.0.1:8765/api/state")
    run(c, "curl -s -o /dev/null -w 'ar-snapshot-loopback rc=%{http_code} size=%{size_download}\\n' http://127.0.0.1:8765/api/ar/snapshot")
    run(c, f"curl -s -o /dev/null -w 'ar-snapshot-lan-no-token rc=%{{http_code}} size=%{{size_download}}\\n' http://192.168.3.200:8765/api/ar/snapshot",
        ok_nonzero=True)
    run(c, f"curl -s -o /dev/null -w 'ar-snapshot-lan-with-token rc=%{{http_code}} size=%{{size_download}}\\n' -H 'Authorization: Bearer {token}' http://192.168.3.200:8765/api/ar/snapshot")
    run(c, f"curl -s -H 'Authorization: Bearer {token}' http://192.168.3.200:8765/api/ar/snapshot | head -c 600")

    c.close()
    print(f"\n[done] AR_TOKEN={token}")
    print("       (recorded on board at /etc/smart-home-backend.env)")


if __name__ == "__main__":
    main()
