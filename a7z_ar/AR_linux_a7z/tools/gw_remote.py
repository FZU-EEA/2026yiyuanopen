"""Gateway remote helpers (qsm368zp 192.168.3.200 root/root).

Parallels AR_linux_a7z/tools/hud_remote.py but targets the gateway board.

Usage:
    python gw_remote.py exec  "<shell>"
    python gw_remote.py put   <local> <remote>
    python gw_remote.py get   <remote> <local>
    python gw_remote.py ls    <remote-dir>
"""
import sys
import os
import posixpath
from pathlib import Path
import paramiko

HOST = "192.168.3.200"
USER = "root"
PASS = "root"


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def shquote(s):
    return "'" + s.replace("'", "'\"'\"'") + "'"


def run(cmd):
    c = ssh()
    full = f"bash -lc {shquote(cmd)}"
    stdin, stdout, stderr = c.exec_command(full, timeout=120, get_pty=False)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    c.close()
    return rc


def put(local, remote):
    c = ssh()
    sftp = c.open_sftp()
    sftp.put(local, remote)
    sftp.close()
    c.close()
    print(f"put OK: {local} -> {HOST}:{remote}")


def get(remote, local):
    Path(local).parent.mkdir(parents=True, exist_ok=True)
    c = ssh()
    sftp = c.open_sftp()
    sftp.get(remote, local)
    sftp.close()
    c.close()
    size = Path(local).stat().st_size
    print(f"get OK: {HOST}:{remote} -> {local} ({size:,}B)")


def ls(rdir):
    c = ssh()
    sftp = c.open_sftp()
    for entry in sftp.listdir_attr(rdir):
        kind = "d" if (entry.st_mode & 0o40000) else "-"
        print(f"  {kind} {entry.st_size:>10}  {entry.filename}")
    sftp.close()
    c.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    op = sys.argv[1]
    if op == "exec":
        sys.exit(run(sys.argv[2]))
    elif op == "put":
        put(sys.argv[2], sys.argv[3])
    elif op == "get":
        get(sys.argv[2], sys.argv[3])
    elif op == "ls":
        ls(sys.argv[2])
    else:
        print(f"unknown op: {op}", file=sys.stderr)
        sys.exit(1)
