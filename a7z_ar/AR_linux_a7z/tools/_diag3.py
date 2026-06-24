"""A7Z 诊断 v3 —— 锁 Bug1 切换机制 + Bug2 校准。脚本文件法,只读。"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"

SCRIPT = r'''#!/bin/bash
echo "===== 原始 journal 09:47:25-40(全单元,看谁触发的切换) ====="
journalctl --no-pager --since "2026-06-16 09:47:20" --until "2026-06-16 09:47:45" 2>/dev/null | tail -50
echo
echo "===== /usr/local/bin 下 切换相关脚本 ====="
ls -la /usr/local/bin/ 2>/dev/null | grep -iE 'mode|switch|bike|hud|home|ar-'
echo
echo "===== 任何 mode-switch 脚本内容 ====="
for s in /usr/local/bin/ar-mode* /usr/local/bin/*switch* /usr/local/bin/bike* /usr/local/bin/*-mode; do
  [ -f "$s" ] && echo "--- $s ---" && cat "$s"
done
echo
echo "===== shell history 里 switch/systemctl 痕迹 ====="
grep -hiE 'ar-hud|ar-glove|smart-home|ar-mode|systemctl (start|stop|restart)' \
  /root/.bash_history /home/radxa/.bash_history 2>/dev/null | tail -25
echo
echo "===== calib.json(Bug2 校准是否匹配当前手) ====="
cat /etc/ar-glove/calib.json 2>/dev/null || echo "(NO calib.json —— 手势走 raw 阈值,可能偏)"
echo
echo "===== ar-mode-switcher 为何 exit 1 ====="
journalctl -u ar-mode-switcher.service -n 25 --no-pager 2>/dev/null | tail -25
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_diag3.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_diag3.sh", get_pty=True, timeout=90)
    text = o.read().decode("utf-8", "replace")
    c.close()
    out_path = r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_diag3.out.txt"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    # ASCII-safe console line(不 print 正文,避开 Windows GBK 崩)。
    print(f"[wrote {len(text)} chars -> {out_path}]")


if __name__ == "__main__":
    main()
