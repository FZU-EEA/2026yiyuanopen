"""A7Z 深诊断 v2 —— 把 bash 写成脚本 sftp 上去跑,绕开嵌套引号坑(handoff §7.7)。

聚焦:ar-hud 为何启动后被 SIGTERM(黑屏)+ ar-glove 应用日志(捏合)。只读。
"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"

SCRIPT = r'''#!/bin/bash
echo "===== ar-hud.service (unit) ====="
cat /etc/systemd/system/ar-hud.service 2>/dev/null
echo
echo "===== ar-hud drop-in override(s) ====="
cat /etc/systemd/system/ar-hud.service.d/*.conf 2>/dev/null || echo "(none)"
echo
echo "===== Conflicts= 双向 ====="
grep -niE 'conflict|wantedby|partof' /etc/systemd/system/smart-home.service /etc/systemd/system/ar-hud.service 2>/dev/null
echo
echo "===== systemd(PID1) 今日 启停/冲突 时序 ====="
journalctl _PID=1 --no-pager --since today 2>/dev/null | grep -iE 'ar-hud|smart-home|ar-glove|ar-mode|conflict|graphical' | tail -70
echo
echo "===== /var/log 下 glove/hud 日志文件 ====="
ls -la /var/log/ 2>/dev/null | grep -iE 'glove|hud|smart'
echo
echo "===== ar-glove.service ExecStart/Std* ====="
grep -niE 'ExecStart|StandardOutput|StandardError|Environment' /etc/systemd/system/ar-glove.service 2>/dev/null
echo
echo "===== ar-glove 应用日志 tail(找捏合/心跳/帧) ====="
for f in /var/log/ar-glove.log /var/log/ar_glove.log /home/radxa/ar-glove.log; do
  [ -f "$f" ] && echo "--- $f ---" && tail -70 "$f"
done
echo
echo "===== 当前 X 全屏窗口(谁在前台) ====="
DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 wmctrl -l 2>&1
echo
echo "===== uinput / 虚拟键盘设备 ====="
ls -la /dev/uinput 2>&1; cat /proc/bus/input/devices 2>/dev/null | grep -iA1 -E 'ar-glove|virtual|uinput' | head -20
'''


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    sftp = c.open_sftp()
    with sftp.open("/tmp/_diag2.sh", "w") as f:
        f.write(SCRIPT)
    sftp.close()
    i, o, e = c.exec_command(f"echo {PASS} | sudo -S bash /tmp/_diag2.sh", get_pty=True, timeout=90)
    print(o.read().decode("utf-8", "replace"))
    err = e.read().decode("utf-8", "replace")
    if err.strip() and "[sudo]" not in err:
        print("[stderr] " + err[:800])
    c.close()


if __name__ == "__main__":
    main()
