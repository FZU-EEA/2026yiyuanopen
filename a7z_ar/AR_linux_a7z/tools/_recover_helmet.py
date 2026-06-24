"""重启 ar-glove(重跑 prescan + 干净 power-cycle)恢复头盔连接,等后读 socket 坐实。"""
import paramiko, time
for a in range(3):
    try:
        c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect("192.168.3.203", username="radxa", password="radxa",
                  timeout=15, allow_agent=False, look_for_keys=False)
        break
    except Exception as e:
        print("retry", a, e); time.sleep(2)
else:
    raise SystemExit("ssh failed")

i, o, e = c.exec_command("echo radxa | sudo -S systemctl restart ar-glove", get_pty=True, timeout=30)
o.read()
print("[ar-glove restarted; waiting 30s for prescan + connect]", flush=True)
time.sleep(30)

READER = r'''import socket, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    s.connect("/run/ar-helmet.sock")
except Exception as e:
    print("SOCK-CONNECT-FAIL", e); raise SystemExit
s.settimeout(12); buf=b""; t0=time.time()
try:
    while time.time()-t0 < 12:
        d=s.recv(256)
        if d: buf+=d
except Exception:
    pass
lines=[l for l in buf.decode("utf-8","replace").splitlines() if l.strip()]
print("FRAMES_RECEIVED=%d" % len(lines))
if lines: print("  last: "+lines[-1])
'''
sftp = c.open_sftp(); sftp.open("/tmp/_sc.py","w").write(READER); sftp.close()
i, o, e = c.exec_command("echo radxa | sudo -S python3 /tmp/_sc.py", get_pty=True, timeout=30)
print(o.read().decode("ascii","replace"))
c.close()
