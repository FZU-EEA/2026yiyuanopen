import paramiko, time

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect('192.168.3.203', username='radxa', password='radxa', timeout=8)

# write valid JSON via python3 on the board (avoids all shell quoting issues)
write_cmd = (
    "echo radxa | sudo -S python3 -c \""
    "import pathlib; "
    "pathlib.Path('/run/optic-mqtt-status.json').write_text("
    "'{\\\"mqtt\\\":{\\\"state\\\":\\\"connected\\\",\\\"broker\\\":\\\"test\\\"}}')"
    "\""
)
_, o, e = c.exec_command(write_cmd)
print("write stdout:", o.read().decode())
print("write stderr:", e.read().decode())

time.sleep(3)

# verify file was written
_, o, _ = c.exec_command('cat /run/optic-mqtt-status.json')
print("file contents:", o.read().decode())

# check journal - last 15 lines
_, o, _ = c.exec_command('echo radxa | sudo -S journalctl -u optic-ble -n 15 --no-pager')
print("--- journal ---")
print(o.read().decode())

c.close()
