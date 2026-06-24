"""最小干净取数:calib.json + 切换脚本 + 仲裁器死因 + kill 窗口。
不开 pty、journal 多单元过滤、输出落 utf-8 文件(避开 Windows GBK / 二进制污染)。
"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
OUT = r"E:\2026socgit\a7z_ar\AR_linux_a7z\tools\_calibcheck.out.txt"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)

    def run(cmd):
        # 无 pty;sudo 用 echo|sudo -S。stderr 单独读,丢弃 sudo 提示。
        _i, o, _e = c.exec_command(cmd, timeout=40)
        return o.read().decode("utf-8", "replace")

    parts = []

    parts.append("===== calib.json =====")
    parts.append(run("echo radxa | sudo -S cat /etc/ar-glove/calib.json 2>/dev/null "
                     "|| echo '(NO calib.json)'"))

    parts.append("===== glove_calib 服务/校准时间戳 =====")
    parts.append(run("echo radxa | sudo -S stat -c '%y %s %n' /etc/ar-glove/calib.json 2>/dev/null "
                     "|| echo '(no file)'"))

    parts.append("===== 切换相关脚本(/usr/local/bin) =====")
    parts.append(run("ls -1 /usr/local/bin/ 2>/dev/null | grep -iE 'mode|switch|bike|hud|home'"))

    parts.append("===== mode-switch 脚本内容 =====")
    parts.append(run("for s in /usr/local/bin/*mode* /usr/local/bin/*switch* /usr/local/bin/*bike*; "
                     "do [ -f \"$s\" ] && echo \"--- $s ---\" && cat \"$s\"; done 2>/dev/null"))

    parts.append("===== root/radxa history 里切换痕迹 =====")
    parts.append(run("echo radxa | sudo -S grep -hiE "
                     "'ar-hud|ar-glove|smart-home|ar-mode|systemctl' "
                     "/root/.bash_history /home/radxa/.bash_history 2>/dev/null | tail -30"))

    parts.append("===== kill 窗口(4 单元过滤,plain) =====")
    parts.append(run("echo radxa | sudo -S journalctl -u ar-hud -u smart-home -u ar-glove "
                     "-u ar-mode-switcher --since '2026-06-16 09:47:25' "
                     "--until '2026-06-16 09:47:40' --no-pager -o short-iso 2>/dev/null"))

    parts.append("===== ar-mode-switcher 死因(最后 20 行) =====")
    parts.append(run("echo radxa | sudo -S journalctl -u ar-mode-switcher -n 20 --no-pager "
                     "-o short-iso 2>/dev/null | sed 's/\\x1b\\[[0-9;]*m//g'"))

    c.close()
    text = "\n".join(parts)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[wrote {len(text)} chars -> {OUT}]")


if __name__ == "__main__":
    main()
