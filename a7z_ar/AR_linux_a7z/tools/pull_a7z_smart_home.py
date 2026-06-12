"""SFTP-pull /home/radxa/smart_home_slint from A7Z to local for review.

Mirrors source/ui/Cargo.toml/README; skips target/.git/.cargo/__pycache__.
Local destination: E:\\2026socgit\\a7z_ar\\smart_home_slint_a7z\\
"""
from __future__ import annotations

import os
import posixpath
import paramiko
from pathlib import Path

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"
REMOTE_ROOT = "/home/radxa/smart_home_slint"
LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\smart_home_slint_a7z")
SKIP_DIRS = {"target", ".git", "__pycache__", ".cargo"}
SKIP_EXT = {".pyc", ".pyo"}


def mirror(sftp, rpath: str, lpath: Path):
    lpath.mkdir(parents=True, exist_ok=True)
    for entry in sftp.listdir_attr(rpath):
        name = entry.filename
        rsub = posixpath.join(rpath, name)
        lsub = lpath / name
        from stat import S_ISDIR
        if S_ISDIR(entry.st_mode):
            if name in SKIP_DIRS:
                continue
            mirror(sftp, rsub, lsub)
        else:
            ext = os.path.splitext(name)[1].lower()
            if ext in SKIP_EXT:
                continue
            print(f"  {rsub} -> {lsub} ({entry.st_size}B)")
            sftp.get(rsub, str(lsub))


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    print(f"[*] mirror {HOST}:{REMOTE_ROOT}  ->  {LOCAL_ROOT}")
    sftp = c.open_sftp()
    mirror(sftp, REMOTE_ROOT, LOCAL_ROOT)
    sftp.close(); c.close()
    print("[done]")


if __name__ == "__main__":
    main()
