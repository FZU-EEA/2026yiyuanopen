"""Push updated roads.json (with new real-road route) to board."""
import paramiko, sys
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.3.203", username="radxa", password="radxa")
sftp = c.open_sftp()
sftp.put(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\xiamen_zhongshan.json", "/tmp/roads.json")
sftp.close()
def run(cmd):
    _, o, e = c.exec_command(cmd)
    print(o.read().decode("utf-8", errors="replace").rstrip())
    err = e.read().decode("utf-8", errors="replace").rstrip()
    if err: print(f"[err] {err}")
run("echo radxa | sudo -S install -m 644 /tmp/roads.json /usr/share/ar-hud/roads.json 2>&1")
run("ls -l /usr/share/ar-hud/roads.json")
c.close()
