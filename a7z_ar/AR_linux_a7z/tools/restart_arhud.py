import paramiko, time
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.3.203", username="radxa", password="radxa")
def run(cmd):
    _, o, e = c.exec_command(cmd)
    print(f"$ {cmd}\n{o.read().decode('utf-8', errors='replace').rstrip()}")
    err = e.read().decode("utf-8", errors="replace").rstrip()
    if err: print(f"[err] {err}")
run("echo radxa | sudo -S systemctl restart ar-hud 2>&1")
time.sleep(3)
run("echo radxa | sudo -S systemctl status ar-hud --no-pager 2>&1 | head -10")
run("echo radxa | sudo -S journalctl -u ar-hud --no-pager -n 8 2>&1")
c.close()
