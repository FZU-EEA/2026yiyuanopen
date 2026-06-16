"""P1.4 验证驱动:在 A7Z 板上 cargo test + debug build + 装 /opt + 重启 smart-home。

顺序:cargo test(编译+逻辑闸)→ cargo build(debug)→ install /opt → restart。
test/build 任一失败则在 install 前中止(不动正在跑的服务)。
网关本就离线 → 重启后环状态行应显「⚠ 网关离线·命令未确认」。

源码须已由 push_smart_home_a7z.py 同步。debug 构建(非 release),规避 >14min 链接。
"""
from __future__ import annotations
import sys
import time
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
ROOT = "/home/radxa/smart_home_slint"
PROD = "/opt/smart_home_slint/smart_home"


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c


def stream(c, cmd, timeout=1800, label=""):
    print(f"\n=== {label} ===\n$ {cmd[:140]}", flush=True)
    chan = c.get_transport().open_session()
    chan.set_combine_stderr(True)
    chan.exec_command(cmd)
    t0 = time.time()
    while True:
        if chan.recv_ready():
            sys.stdout.write(chan.recv(8192).decode("utf-8", "replace"))
            sys.stdout.flush()
        elif chan.exit_status_ready():
            while chan.recv_ready():
                sys.stdout.write(chan.recv(8192).decode("utf-8", "replace"))
                sys.stdout.flush()
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT {timeout}s]", flush=True)
            chan.close()
            return -1
        else:
            time.sleep(0.1)
    rc = chan.recv_exit_status()
    print(f"\n[rc={rc} elapsed={time.time()-t0:.0f}s]", flush=True)
    return rc


def sudo(c, cmd, label=""):
    return stream(c, f"echo {PASS} | sudo -S bash -lc '{cmd}'", label=label)


def main():
    c = ssh()
    env = f"source $HOME/.cargo/env && cd {ROOT} && "

    if stream(c, env + "cargo test 2>&1 | tail -50", label="cargo test") != 0:
        print("\n[ABORT] 测试/编译失败 — 不动正在跑的服务", flush=True)
        c.close()
        sys.exit(1)

    if stream(c, env + "cargo build 2>&1 | tail -50", label="cargo build (debug)") != 0:
        print("\n[ABORT] 构建失败 — 不动正在跑的服务", flush=True)
        c.close()
        sys.exit(2)

    sudo(c, f"install -m 755 {ROOT}/target/debug/smart_home {PROD} && "
            "systemctl restart smart-home.service",
         label="install debug -> /opt + restart")
    time.sleep(8)
    sudo(c, "systemctl is-active smart-home.service; "
            "echo '--- log tail ---'; tail -10 /var/log/smart_home.log",
         label="post-restart status")
    c.close()
    print("\n[done]", flush=True)


if __name__ == "__main__":
    main()
