"""四设备实时状态:A7Z 服务 + 网关可达 + 手套/头盔 BLE 活动。脚本文件法。"""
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

SCRIPT = r'''#!/bin/bash
echo "=== A7Z 服务 (smart-home / ar-glove / ar-hud) ==="
systemctl is-active smart-home ar-glove ar-hud
echo "=== 网关 192.168.3.199 可达? ==="
ping -c1 -W2 192.168.3.199 >/dev/null 2>&1 && echo "GW UP" || echo "GW DOWN"
echo "=== smart-home<->网关 ws ==="
sed 's/\x1b\[[0-9;]*m//g' /var/log/smart_home.log 2>/dev/null | grep -aiE "ws: connected|ws: connect failed" | tail -1
echo "=== 手套 glove 最近活动 ==="
sed 's/\x1b\[[0-9;]*m//g' /var/log/ar-glove.log 2>/dev/null | grep -a "glove frame stream alive" | tail -1
echo "=== 头盔 helmet 最近活动 ==="
sed 's/\x1b\[[0-9;]*m//g' /var/log/ar-glove.log 2>/dev/null | grep -aiE "helmet telemetry char located|helmet notify enabled|helmet pre-scan|helmet not found" | tail -2
'''
sftp = c.open_sftp(); sftp.open("/tmp/_status.sh", "w").write(SCRIPT); sftp.close()
i, o, e = c.exec_command("echo radxa | sudo -S bash /tmp/_status.sh", get_pty=True, timeout=40)
print(o.read().decode("utf-8", "replace"))
c.close()
