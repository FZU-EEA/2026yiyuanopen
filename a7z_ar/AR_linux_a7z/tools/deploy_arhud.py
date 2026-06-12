"""Deploy ar-hud binary to board, restart service, take screenshot.

Steps:
  1. SFTP binary → /tmp/ar-hud.new
  2. SSH: install + chmod + systemctl restart ar-hud
  3. Wait 6 seconds for app to render
  4. SSH: scrot screenshot → /tmp/shot.png
  5. SFTP pull → local screenshots/v2-round-1-after.png
"""
import sys
import time
from pathlib import Path
import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

LOCAL_BIN = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\target\aarch64-unknown-linux-gnu\release\ar-hud")
SCREENSHOT_OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\screenshots\v2-round-1-after.png")
SKIP_DEPLOY = "--screenshot-only" in sys.argv

def ssh_run(client, cmd):
    print(f"  $ {cmd}")
    stdin, stdout, stderr = client.exec_command(cmd, get_pty=False)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(f"  [stderr] {err.rstrip()}")
    return rc

print(f"[*] connecting to {HOST}")
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS)

if not SKIP_DEPLOY:
    print(f"[1/4] uploading binary ({LOCAL_BIN.stat().st_size:,} bytes)")
    sftp = client.open_sftp()
    sftp.put(str(LOCAL_BIN), "/tmp/ar-hud.new")
    sftp.close()

    print("[2/4] install + restart")
    ssh_run(client, "echo radxa | sudo -S install -m 755 /tmp/ar-hud.new /usr/local/bin/ar-hud 2>&1")
    ssh_run(client, "echo radxa | sudo -S systemctl restart ar-hud 2>&1")

    print("[3/4] waiting 8s for app render")
    time.sleep(8)

    ssh_run(client, "echo radxa | sudo -S systemctl status ar-hud --no-pager 2>&1 | head -6")

# Step 4: screenshot (write to /home/radxa where user has perm)
print("[4/4] screenshot via scrot to /home/radxa/shot.png")
ssh_run(client, "rm -f /home/radxa/shot.png; DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /home/radxa/shot.png 2>&1; ls -l /home/radxa/shot.png 2>&1")

SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
sftp = client.open_sftp()
sftp.get("/home/radxa/shot.png", str(SCREENSHOT_OUT))
sftp.close()
print(f"[+] screenshot → {SCREENSHOT_OUT} ({SCREENSHOT_OUT.stat().st_size:,} bytes)")
client.close()
print("[done]")
