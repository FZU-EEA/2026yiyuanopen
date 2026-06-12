"""scp_pull.py REMOTE_PATH LOCAL_DIR — pull a file from the board via paramiko."""
import os
import sys
import paramiko
from pathlib import Path

REMOTE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/kernel-5.15.147-21-a733-20260523-1020.tar.gz"
LOCAL_DIR = sys.argv[2] if len(sys.argv) > 2 else r"E:\2026socgit\a7z_ar\_archive\_bsp\kernel-archive"
HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

Path(LOCAL_DIR).mkdir(parents=True, exist_ok=True)
local_path = Path(LOCAL_DIR) / Path(REMOTE).name

t = paramiko.Transport((HOST, 22))
t.connect(username=USER, password=PASS)
sftp = paramiko.SFTPClient.from_transport(t)

attr = sftp.stat(REMOTE)
print(f"remote: {REMOTE}  size={attr.st_size:,} bytes")
print(f"local : {local_path}")

start_bytes = [0]
def progress(transferred, total):
    pct = 100 * transferred / total if total else 0
    if transferred - start_bytes[0] > 1024 * 1024 or transferred == total:
        print(f"  {transferred:,}/{total:,} ({pct:.1f}%)")
        start_bytes[0] = transferred

sftp.get(REMOTE, str(local_path), callback=progress)
sftp.close()
t.close()

size = local_path.stat().st_size
print(f"done: {local_path} ({size:,} bytes)")
