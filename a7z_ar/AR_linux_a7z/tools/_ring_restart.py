"""Restart smart-home.service (reverts the screenshot walk's optimistic edits to
the clean cached state) and remove the /tmp capture artifacts."""
import time
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"

c = None
for attempt in range(5):
    try:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(hostname=HOST, username=USER, password=PASS, timeout=20,
                  allow_agent=False, look_for_keys=False)
        break
    except Exception as ex:
        print("retry", attempt, ex)
        c = None
        time.sleep(4)
if c is None:
    raise SystemExit("no connect")

cmd = ("echo radxa | sudo -S systemctl restart smart-home.service; sleep 2; "
       "systemctl is-active smart-home.service; "
       "rm -f /tmp/ring_*.png /tmp/ring_walk.sh; echo cleaned")
i, o, e = c.exec_command(cmd, get_pty=True, timeout=60)
print(o.read().decode("utf-8", "replace"))
c.close()
