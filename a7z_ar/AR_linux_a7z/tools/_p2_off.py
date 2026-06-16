"""关闭 AR_GLOVE_TRACE:移除 drop-in、daemon-reload、重启 ar-glove(修复版二进制保留)。"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    cmd = ("echo radxa | sudo -S sh -c '"
           "rm -f /etc/systemd/system/ar-glove.service.d/trace.conf; "
           "rmdir /etc/systemd/system/ar-glove.service.d 2>/dev/null; "
           "systemctl daemon-reload; systemctl restart ar-glove.service; sleep 3; "
           "echo is-active=$(systemctl is-active ar-glove); "
           "echo trace-env=$(systemctl show ar-glove -p Environment --value | grep -o AR_GLOVE_TRACE || echo none)'")
    i, o, e = c.exec_command(cmd, get_pty=True, timeout=40)
    print(o.read().decode("ascii", "replace"))
    c.close()


if __name__ == "__main__":
    main()
