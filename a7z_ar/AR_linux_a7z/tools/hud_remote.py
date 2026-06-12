"""hud_remote.py — paramiko helpers for AR HUD iteration loop.

Usage:
    python hud_remote.py exec   "<shell cmd>"
    python hud_remote.py sudo   "<shell cmd>"          # uses echo radxa | sudo -S
    python hud_remote.py put    <local> <remote>
    python hud_remote.py get    <remote> <local>
    python hud_remote.py shot   <local-path>           # captures /tmp/shot.png via xwd/scrot

All commands print remote stdout/stderr to local stdout, exit nonzero on failure.
"""
import sys
import os
from pathlib import Path
import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

def ssh_client():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20, allow_agent=False, look_for_keys=False)
    return c

def run(cmd, sudo=False):
    c = ssh_client()
    if sudo:
        # Use sudo -S with stdin password
        full = f"echo {PASS} | sudo -S -p '' bash -lc {shquote(cmd)}"
    else:
        full = f"bash -lc {shquote(cmd)}"
    stdin, stdout, stderr = c.exec_command(full, timeout=120, get_pty=False)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    c.close()
    return rc

def shquote(s):
    return "'" + s.replace("'", "'\"'\"'") + "'"

def put(local, remote):
    c = ssh_client()
    sftp = c.open_sftp()
    sftp.put(local, remote)
    sftp.close()
    c.close()
    print(f"put OK: {local} -> {remote}")

def get(remote, local):
    Path(local).parent.mkdir(parents=True, exist_ok=True)
    c = ssh_client()
    sftp = c.open_sftp()
    sftp.get(remote, local)
    sftp.close()
    c.close()
    size = Path(local).stat().st_size
    print(f"get OK: {remote} -> {local} ({size:,} bytes)")

def shot(local_path):
    """Capture board screen to /tmp/shot.png then sftp it back.

    Try scrot first, then xwd|xwdtopnm|pnmtopng pipeline as fallback.
    """
    cap_script = r"""
        set -e
        export DISPLAY=:0
        export XAUTHORITY=/var/run/lightdm/root/:0
        rm -f /tmp/shot.png
        if command -v scrot >/dev/null 2>&1; then
            scrot -o /tmp/shot.png
        elif command -v maim >/dev/null 2>&1; then
            maim /tmp/shot.png
        elif command -v xwd >/dev/null 2>&1 && command -v convert >/dev/null 2>&1; then
            xwd -root -silent | convert xwd:- /tmp/shot.png
        else
            echo "no screenshot tool" >&2
            exit 2
        fi
        ls -l /tmp/shot.png
    """
    rc = run(cap_script, sudo=True)
    if rc != 0:
        sys.exit(rc)
    get("/tmp/shot.png", local_path)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    op = sys.argv[1]
    if op == "exec":
        sys.exit(run(sys.argv[2]))
    elif op == "sudo":
        sys.exit(run(sys.argv[2], sudo=True))
    elif op == "put":
        put(sys.argv[2], sys.argv[3])
    elif op == "get":
        get(sys.argv[2], sys.argv[3])
    elif op == "shot":
        shot(sys.argv[2])
    else:
        print(f"unknown op: {op}", file=sys.stderr)
        sys.exit(1)
