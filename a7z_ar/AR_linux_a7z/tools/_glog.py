"""grep ar-glove.log 看 prescan 诊断(脚本文件法,避 python -c 抖动)。"""
import paramiko, time
for attempt in range(3):
    try:
        c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect("192.168.3.203", username="radxa", password="radxa",
                  timeout=15, allow_agent=False, look_for_keys=False)
        break
    except Exception as e:
        print("retry", attempt, e); time.sleep(2)
else:
    raise SystemExit("ssh failed")
sftp = c.open_sftp()
sftp.open("/tmp/_glog.sh", "w").write(
    "sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log "
    "| grep -iE 'pre-scan|find done|devices=|glove transport|glove L2CAP|helmet transport|scan:' "
    "| tail -14\n")
sftp.close()
i, o, e = c.exec_command("echo radxa | sudo -S bash /tmp/_glog.sh", get_pty=True, timeout=30)
print(o.read().decode("utf-8", "replace"))
c.close()
