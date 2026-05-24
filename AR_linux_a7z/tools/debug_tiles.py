"""Diagnose tile loader on the board."""
import paramiko, time
HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(HOST, username=USER, password=PASS)

def run(cmd):
    print(f"$ {cmd}")
    _, o, e = c.exec_command(cmd)
    print(o.read().decode("utf-8", errors="replace").rstrip())
    err = e.read().decode("utf-8", errors="replace").rstrip()
    if err: print(f"[err] {err}")

print("\n--- journalctl last 30 ---")
run("echo radxa | sudo -S journalctl -u ar-hud --no-pager -n 30 2>&1 | tail -30")

print("\n--- tile cache dir ---")
run("ls -la /tmp/ar-hud-tiles/ 2>&1 | head -20")
run("find /tmp/ar-hud-tiles -name '*.png' 2>/dev/null | head -10")

print("\n--- test network to OSM ---")
run("curl -sS -o /tmp/test-tile.png -w 'http=%{http_code} size=%{size_download} time=%{time_total}s\\n' -A 'ar-hud-test/1.0' 'https://tile.openstreetmap.org/16/53878/27989.png' 2>&1; ls -l /tmp/test-tile.png 2>&1")

print("\n--- ip + DNS ---")
run("ip route get 1.1.1.1 2>&1 | head -3; cat /etc/resolv.conf 2>&1 | head -3; nslookup tile.openstreetmap.org 2>&1 | head -8")
c.close()
