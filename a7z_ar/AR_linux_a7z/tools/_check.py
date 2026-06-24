"""校准前置检查:glove-calib 是否装好 + 手套恢复后是否在 streaming。输出仅 ASCII。"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = (
        "echo '--- is-active ar-glove / glove-calib ---'; "
        "systemctl is-active ar-glove glove-calib 2>&1; "
        "echo '--- glove-calib unit/script present ---'; "
        "systemctl list-unit-files 2>/dev/null | grep -i glove-calib; "
        "ls /usr/local/bin/glove-calib.sh 2>&1; "
        "ls /etc/systemd/system/glove-calib.service 2>&1; "
        "echo '--- glove streaming? last frames= ---'; "
        "grep -a 'frame stream alive' /var/log/ar-glove.log 2>/dev/null "
        "| tail -1 | grep -ao 'frames=[0-9]*' || echo 'NO recent frames line'"
    )
    i, o, e = c.exec_command(cmd, timeout=40)
    print(o.read().decode("ascii", "replace"))
    c.close()


if __name__ == "__main__":
    main()
