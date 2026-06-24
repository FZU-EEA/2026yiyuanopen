"""A7Z 实机诊断:抓四服务状态 + 日志 + DP-AUX/显示状态。

骑行模式黑屏 + 家居捏合问题排查的证据采集。只读,不改任何服务。
"""
from __future__ import annotations
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
ENV = "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0"


def main():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)

    def run(cmd, label, pty=False):
        print(f"\n========== {label} ==========")
        i, o, e = c.exec_command(cmd, get_pty=pty, timeout=60)
        out = o.read().decode("utf-8", "replace")
        err = e.read().decode("utf-8", "replace")
        if out.strip():
            print(out.rstrip())
        if err.strip() and "[sudo]" not in err:
            print("[stderr] " + err.rstrip()[:800])

    def sudo(cmd, label):
        run(f"echo {PASS} | sudo -S bash -lc \"{cmd}\"", label, pty=True)

    run("systemctl is-active smart-home ar-glove ar-hud ar-mode-switcher 2>&1",
        "service is-active (smart-home / ar-glove / ar-hud / ar-mode-switcher)")
    sudo("systemctl status ar-hud.service --no-pager | head -22", "ar-hud status")
    sudo("systemctl status ar-mode-switcher.service --no-pager | head -18", "ar-mode-switcher status")

    # ar-hud 日志(黑屏排查):服务自定 log 文件 + journal。
    sudo("for f in /var/log/ar-hud.log /var/log/ar_hud.log; do "
         "[ -f $f ] && echo \"--- $f ---\" && tail -40 $f; done", "ar-hud /var/log tail")
    sudo("journalctl -u ar-hud.service -n 50 --no-pager 2>&1 | tail -50", "ar-hud journal tail")

    # ar-glove 日志(捏合排查):手势检测/心跳。
    sudo("for f in /var/log/ar-glove.log /var/log/ar_glove.log; do "
         "[ -f $f ] && echo \"--- $f ---\" && tail -50 $f; done", "ar-glove /var/log tail")
    sudo("journalctl -u ar-glove.service -n 60 --no-pager 2>&1 | tail -60", "ar-glove journal tail")

    sudo("journalctl -u ar-mode-switcher.service -n 30 --no-pager 2>&1 | tail -30",
         "ar-mode-switcher journal tail")

    # 显示 / DP-AUX(黑屏=DP AUX timeout 的判据,handoff §7.5)。
    run(f"{ENV} xrandr 2>&1 | head -30", "xrandr (display state)")
    sudo("dmesg 2>&1 | grep -iE 'aux|dp-?alt|displayport|drm.*(fail|error|timeout)|edid' | tail -25",
         "dmesg DP-AUX / DRM errors")

    c.close()


if __name__ == "__main__":
    main()
