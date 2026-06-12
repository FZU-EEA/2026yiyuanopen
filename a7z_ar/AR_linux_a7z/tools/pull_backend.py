"""SFTP-pull backend source tree from gateway 192.168.3.200 to local for editing.

Mirrors /opt/smart-home-backend/  ->  E:\2026socgit\smart-home-backend\
"""
import os
import sys
import posixpath
import paramiko

GW = dict(host="192.168.3.200", user="root", password="root")
REMOTE_ROOT = "/opt/smart-home-backend"
LOCAL_ROOT = r"E:\2026socgit\smart-home-backend"

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", "venv", "node_modules", ".git"}
SKIP_EXT = {".pyc", ".pyo"}


def mirror(sftp, rpath, lpath):
    os.makedirs(lpath, exist_ok=True)
    for entry in sftp.listdir_attr(rpath):
        name = entry.filename
        rsub = posixpath.join(rpath, name)
        lsub = os.path.join(lpath, name)
        from stat import S_ISDIR
        if S_ISDIR(entry.st_mode):
            if name in SKIP_DIRS:
                continue
            mirror(sftp, rsub, lsub)
        else:
            ext = os.path.splitext(name)[1].lower()
            if ext in SKIP_EXT:
                continue
            print(f"  {rsub} -> {lsub}  ({entry.st_size}B)")
            sftp.get(rsub, lsub)


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(GW["host"], username=GW["user"], password=GW["password"],
              timeout=15, allow_agent=False, look_for_keys=False)
    print(f"[*] mirror {GW['host']}:{REMOTE_ROOT}  ->  {LOCAL_ROOT}")
    sftp = c.open_sftp()
    mirror(sftp, REMOTE_ROOT, LOCAL_ROOT)
    sftp.close()
    c.close()
    print("[done]")


if __name__ == "__main__":
    main()
