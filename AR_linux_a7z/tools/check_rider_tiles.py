import math, paramiko
lat, lon, z = 24.4519, 118.0820, 16
n = 2 ** z
fx = (lon + 180) / 360 * n
fy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
tx, ty = int(fx), int(fy)
print(f"rider center: fx={fx:.2f} fy={fy:.2f}  -> tile x={tx} y={ty}")
print(f"needs 2x2: x [{tx-1}..{tx+1}] y [{ty-1}..{ty+1}]")
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.3.203", username="radxa", password="radxa")
_, o, _ = c.exec_command("find /tmp/ar-hud-tiles -name '*.png' | sort")
print("--- cached tiles on board ---")
print(o.read().decode())
_, o, _ = c.exec_command("echo radxa | sudo -S journalctl -u ar-hud --no-pager -n 50 2>&1 | grep -iE 'tile|gps|map' | tail -30")
print("--- ar-hud log ---")
print(o.read().decode())
c.close()
