"""把 A7Z 从失败的 bike 切换(全黑)恢复到 home 模式:重启 smart-home + ar-glove。"""
from __future__ import annotations
import time
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = ("echo radxa | sudo -S sh -c '"
           "systemctl restart smart-home.service; sleep 2; "
           "systemctl restart ar-glove.service; sleep 4; "
           "systemctl is-active smart-home ar-glove ar-hud'")
    i, o, e = c.exec_command(cmd, get_pty=True, timeout=60)
    print(o.read().decode("ascii", "replace"))
    c.close()


if __name__ == "__main__":
    main()
