"""Upload jinjing.mbtiles to the board and install to /usr/share/ar-hud/."""
import os
import sys
import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"
LOCAL_MB = r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\jinjing.mbtiles"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, look_for_keys=False, allow_agent=False)

sz = os.path.getsize(LOCAL_MB)
print(f"[*] uploading {LOCAL_MB} ({sz} bytes)")
sftp = client.open_sftp()
sftp.put(LOCAL_MB, "/tmp/jinjing.mbtiles")
sftp.close()


def run(cmd: str) -> int:
    print(f"  $ {cmd}")
    si, so, se = client.exec_command(cmd, get_pty=False)
    out = so.read().decode("utf-8", errors="replace").rstrip()
    err = se.read().decode("utf-8", errors="replace").rstrip()
    rc = so.channel.recv_exit_status()
    if out:
        print(out)
    if err:
        print(f"  [stderr] {err}")
    return rc


run("echo radxa | sudo -S install -d -m 755 /usr/share/ar-hud 2>&1")
run("echo radxa | sudo -S install -o root -g root -m 644 /tmp/jinjing.mbtiles /usr/share/ar-hud/jinjing.mbtiles 2>&1")
run("ls -lh /usr/share/ar-hud/")
client.close()
print("[done]")
