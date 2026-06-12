"""Deploy OPTIC Home HUD to Cubie A7Z and launch kiosk + BLE remote.

Steps:
  1. SFTP project (index/rotator/remote html + screens/ + optic_ble.py) -> /usr/share/optic-hud/
  2. Install systemd units (optic-hud kiosk + optic-ble BLE peripheral)
  3. Stop ar-hud (display conflict), start optic-hud + optic-ble
  4. Wait, scrot, pull screenshot
"""
import os, sys, time
from pathlib import Path
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
LOCAL_ROOT = Path(__file__).resolve().parent.parent
REMOTE_DST = "/usr/share/optic-hud"
SVC_HUD   = LOCAL_ROOT / "service" / "optic-hud.service"
SVC_BLE   = LOCAL_ROOT / "service" / "optic-ble.service"
SVC_SHARE = LOCAL_ROOT / "service" / "optic-share.service"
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
    safe = cmd.replace("'", "'\\''")
    return ssh_run(c, f"echo {PASS} | sudo -S sh -c '{safe}' 2>&1")

print(f"[*] connecting {HOST}")
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=10)

# 1. push payload
print("[1/6] push payload -> /tmp/optic-hud-payload")
sudo_run(client, "rm -rf /tmp/optic-hud-payload")
ssh_run(client, "mkdir -p /tmp/optic-hud-payload/screens")
sftp = client.open_sftp()
for top in ("index.html", "rotator.html", "remote.html"):
    sftp.put(str(LOCAL_ROOT / top), f"/tmp/optic-hud-payload/{top}")
    print(f"    + {top}")
sftp.put(str(LOCAL_ROOT / "tools" / "optic_ble.py"),      "/tmp/optic-hud-payload/optic_ble.py")
sftp.put(str(LOCAL_ROOT / "tools" / "optic_share.py"),   "/tmp/optic-hud-payload/optic_share.py")
sftp.put(str(LOCAL_ROOT / "tools" / "net_provision.py"), "/tmp/optic-hud-payload/net_provision.py")
sftp.put(str(LOCAL_ROOT / "tools" / "status_bus.py"),    "/tmp/optic-hud-payload/status_bus.py")
print("    + optic_ble.py + optic_share.py + net_provision.py + status_bus.py")
for html in (LOCAL_ROOT / "screens").glob("*.html"):
    sftp.put(str(html), f"/tmp/optic-hud-payload/screens/{html.name}")
    print(f"    + screens/{html.name}")
sftp.put(str(SVC_HUD),   "/tmp/optic-hud.service")
sftp.put(str(SVC_BLE),   "/tmp/optic-ble.service")
sftp.put(str(SVC_SHARE), "/tmp/optic-share.service")
sftp.close()

# 2. install /usr/share/optic-hud
print("[2/6] install to /usr/share/optic-hud")
sudo_run(client, f"rm -rf {REMOTE_DST} && mkdir -p {REMOTE_DST}/screens")
sudo_run(client, f"cp /tmp/optic-hud-payload/index.html /tmp/optic-hud-payload/rotator.html /tmp/optic-hud-payload/remote.html /tmp/optic-hud-payload/optic_ble.py /tmp/optic-hud-payload/optic_share.py /tmp/optic-hud-payload/net_provision.py /tmp/optic-hud-payload/status_bus.py {REMOTE_DST}/")
sudo_run(client, f"cp /tmp/optic-hud-payload/screens/*.html {REMOTE_DST}/screens/")
sudo_run(client, f"chown -R radxa:radxa {REMOTE_DST}")
sudo_run(client, f"chmod 644 {REMOTE_DST}/optic_ble.py")
ssh_run(client, f"ls -la {REMOTE_DST} 2>&1 | head -10")

# 3. install systemd units
print("[3/6] install systemd units")
sudo_run(client, "cp /tmp/optic-hud.service /etc/systemd/system/optic-hud.service")
sudo_run(client, "cp /tmp/optic-ble.service /etc/systemd/system/optic-ble.service")
sudo_run(client, "cp /tmp/optic-share.service /etc/systemd/system/optic-share.service")
sudo_run(client, "systemctl daemon-reload")

# 4. swap services: stop ar-hud, enable+start ble + hud + share
print("[4/6] stop ar-hud, start optic-ble + optic-hud + optic-share")
sudo_run(client, "systemctl stop ar-hud 2>&1")
sudo_run(client, "pkill -f 'http.server 8090' 2>&1 || true; sleep 0.3")
sudo_run(client, "systemctl enable optic-ble optic-hud optic-share 2>&1")
sudo_run(client, "systemctl restart optic-ble 2>&1")
sudo_run(client, "systemctl restart optic-hud 2>&1")
sudo_run(client, "systemctl restart optic-share 2>&1")

print("[*] wait 10s for kiosk + ble to settle")
time.sleep(10)

sudo_run(client, "systemctl status optic-ble --no-pager 2>&1 | head -8")
sudo_run(client, "systemctl status optic-hud --no-pager 2>&1 | head -8")

# 5. screenshot
print("[5/6] scrot -> pull")
ssh_run(client, "rm -f /home/radxa/optic-shot.png; DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /home/radxa/optic-shot.png 2>&1; ls -l /home/radxa/optic-shot.png 2>&1")
SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
sftp = client.open_sftp()
sftp.get("/home/radxa/optic-shot.png", str(SCREENSHOT_OUT))
sftp.close()

# 6. probe BLE advertising
print("[6/6] verify BLE advertising")
sudo_run(client, "journalctl -u optic-ble --no-pager -n 10 2>&1 | tail -10")

print(f"[+] screenshot -> {SCREENSHOT_OUT}  ({SCREENSHOT_OUT.stat().st_size:,} bytes)")
client.close()
print("[done]")
