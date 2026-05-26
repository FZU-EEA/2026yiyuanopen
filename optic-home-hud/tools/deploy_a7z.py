"""Deploy OPTIC Home HUD to Cubie A7Z and launch kiosk.

Steps:
  1. SFTP project (index.html + screens/) -> /usr/share/optic-hud/
  2. Install systemd service
  3. Stop ar-hud (display conflict), start optic-hud
  4. Wait, scrot, pull screenshot
"""
import os, sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LOCAL_ROOT = Path(__file__).resolve().parent.parent
REMOTE_DST = "/usr/share/optic-hud"
SERVICE_LOCAL = LOCAL_ROOT / "service" / "optic-hud.service"
SCREENSHOT_OUT = LOCAL_ROOT / "screenshots" / "kiosk.png"

def ssh_run(c, cmd, quiet=False):
    if not quiet: print(f"  $ {cmd}")
    _, o, e = c.exec_command(cmd, get_pty=False)
    out = o.read().decode(errors="replace")
    err = e.read().decode(errors="replace")
    rc = o.channel.recv_exit_status()
    if out.strip() and not quiet: print(out.rstrip())
    if err.strip(): print(f"  [stderr] {err.rstrip()[:400]}")
    return rc, out, err

def sudo_run(c, cmd):
    # Wrap in sh -c so chained && commands inherit sudo
    safe = cmd.replace("'", "'\\''")
    return ssh_run(c, f"echo {PASS} | sudo -S sh -c '{safe}' 2>&1")

print(f"[*] connecting {HOST}")
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=10)

# 1. mkdir + push files (under /tmp owned by radxa, no sudo)
print("[1/5] push project -> /tmp/optic-hud-payload")
sudo_run(client, "rm -rf /tmp/optic-hud-payload")    # clear residue (may be root-owned)
ssh_run(client, "mkdir -p /tmp/optic-hud-payload/screens")
sftp = client.open_sftp()
sftp.put(str(LOCAL_ROOT / "index.html"), "/tmp/optic-hud-payload/index.html")
sftp.put(str(LOCAL_ROOT / "rotator.html"), "/tmp/optic-hud-payload/rotator.html")
for html in (LOCAL_ROOT / "screens").glob("*.html"):
    sftp.put(str(html), f"/tmp/optic-hud-payload/screens/{html.name}")
    print(f"    + screens/{html.name}")
sftp.put(str(SERVICE_LOCAL), "/tmp/optic-hud.service")
sftp.close()

# 2. install into /usr/share/optic-hud
print("[2/5] install to /usr/share/optic-hud")
sudo_run(client, f"rm -rf {REMOTE_DST} && mkdir -p {REMOTE_DST}/screens")
sudo_run(client, f"cp /tmp/optic-hud-payload/index.html /tmp/optic-hud-payload/rotator.html {REMOTE_DST}/")
sudo_run(client, f"cp /tmp/optic-hud-payload/screens/*.html {REMOTE_DST}/screens/")
sudo_run(client, f"chown -R radxa:radxa {REMOTE_DST}")
ssh_run(client, f"ls -la {REMOTE_DST} {REMOTE_DST}/screens 2>&1 | head -20")

# 3. install systemd service
print("[3/5] install systemd service")
sudo_run(client, "cp /tmp/optic-hud.service /etc/systemd/system/optic-hud.service")
sudo_run(client, "systemctl daemon-reload")

# 4. stop ar-hud (release display), start optic-hud
print("[4/5] stop ar-hud, start optic-hud")
sudo_run(client, "systemctl stop ar-hud 2>&1")
sudo_run(client, "systemctl restart optic-hud 2>&1")

print("[*] wait 10s for chromium to fullscreen render")
time.sleep(10)

sudo_run(client, "systemctl status optic-hud --no-pager 2>&1 | head -10")

# 5. screenshot
print("[5/5] scrot -> /home/radxa/optic-shot.png -> pull")
ssh_run(client, "rm -f /home/radxa/optic-shot.png; DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /home/radxa/optic-shot.png 2>&1; ls -l /home/radxa/optic-shot.png 2>&1")

SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
sftp = client.open_sftp()
sftp.get("/home/radxa/optic-shot.png", str(SCREENSHOT_OUT))
sftp.close()
print(f"[+] screenshot -> {SCREENSHOT_OUT}  ({SCREENSHOT_OUT.stat().st_size:,} bytes)")

client.close()
print("[done]")
