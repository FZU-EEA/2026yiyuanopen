"""One-shot production deploy for ar-hud + smart-home gateway link.

Pre-conditions:
  * cargo build --release on the A7Z (or wherever target/release/ar-hud
    has been refreshed) has produced /home/radxa/ar-hud-slint/target/
    release/ar-hud.
  * The gateway already has AR_TOKEN in /etc/smart-home-backend.env
    (deploy_backend_phase9.py wrote it).

What this does on the A7Z (192.168.3.203, radxa/radxa):
  1. install -m 755 the fresh ar-hud binary into /usr/local/bin/ar-hud.
  2. SFTP push the updated systemd unit
     (E:\\2026socgit\\a7z_ar\\ar-hud-slint\\systemd\\ar-hud.service) into
     /etc/systemd/system/ar-hud.service.
  3. Write /etc/ar-hud/env (chmod 600) with GATEWAY_TOKEN pulled from
     the local cache (.ar_token) — the eyewear unit will pick it up via
     EnvironmentFile=.
  4. systemctl daemon-reload + restart ar-hud.service.
  5. Wait 6 s, scrot, sftp shot.png back as the acceptance screenshot.

Idempotent. Safe to re-run after any rebuild.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
import paramiko

A7Z = dict(host="192.168.3.203", user="radxa", password="radxa")

REMOTE_BIN_SRC = "/home/radxa/ar-hud-slint/target/release/ar-hud"
LOCAL_SERVICE = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\systemd\ar-hud.service")
LOCAL_TOKEN_CACHE = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\.ar_token")
LOCAL_SCREENSHOT_OUT = Path(r"E:\2026socgit\a7z_ar\AR_linux_a7z\screenshots\stage5-production.png")


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(
        hostname=A7Z["host"],
        username=A7Z["user"],
        password=A7Z["password"],
        timeout=15,
        allow_agent=False,
        look_for_keys=False,
    )
    return c


def sudo_run(c, cmd, label=None, ok_nonzero=False):
    """Run with sudo -S, password piped in. Returns (rc, out)."""
    if label:
        print(f"\n--- {label} ---")
    wrapped = f"echo {A7Z['password']} | sudo -S bash -lc {shquote(cmd)}"
    print(f"$ sudo {cmd[:140]}{'...' if len(cmd) > 140 else ''}")
    stdin, stdout, stderr = c.exec_command(wrapped, timeout=120)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip() and "[sudo]" not in err:
        print(f"[stderr] {err.rstrip()}")
    print(f"[rc={rc}]")
    if rc != 0 and not ok_nonzero:
        raise SystemExit(f"sudo failed: {cmd}")
    return rc, out


def shquote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def read_token() -> str:
    if not LOCAL_TOKEN_CACHE.exists():
        raise SystemExit(f"missing token cache: {LOCAL_TOKEN_CACHE}")
    for line in LOCAL_TOKEN_CACHE.read_text(encoding="utf-8").splitlines():
        if line.startswith("AR_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("AR_TOKEN= not found in token cache")


def main():
    token = read_token()
    if not token:
        raise SystemExit("empty AR_TOKEN")
    print(f"[*] using GATEWAY_TOKEN ({len(token)} chars)")

    print(f"[*] connect {A7Z['host']}")
    c = ssh()

    # 1. install binary
    sudo_run(
        c,
        f"test -f {REMOTE_BIN_SRC} && install -m 755 {REMOTE_BIN_SRC} /usr/local/bin/ar-hud",
        label="install ar-hud binary",
    )
    sudo_run(c, "ls -la /usr/local/bin/ar-hud", label="verify install")

    # 2. push systemd unit via /tmp staging (sudo can't write directly
    # through the radxa account's sftp session)
    print("\n--- push systemd unit ---")
    sftp = c.open_sftp()
    sftp.put(str(LOCAL_SERVICE), "/tmp/ar-hud.service.new")
    sftp.close()
    sudo_run(
        c,
        "install -m 644 /tmp/ar-hud.service.new /etc/systemd/system/ar-hud.service && rm -f /tmp/ar-hud.service.new",
    )

    # 3. write token env file (0600 root:root). Use printf to keep the
    # newline tidy; quote single-quotes safely.
    sudo_run(
        c,
        f"mkdir -p /etc/ar-hud && umask 077 && printf 'GATEWAY_TOKEN=%s\\n' {shquote(token)} > /etc/ar-hud/env && chmod 600 /etc/ar-hud/env && ls -la /etc/ar-hud/env",
        label="write token env file",
    )

    # 4. reload + restart
    sudo_run(c, "systemctl daemon-reload", label="systemd reload")
    sudo_run(
        c,
        "systemctl enable ar-hud.service 2>&1 || true; systemctl restart ar-hud.service",
        label="enable+restart",
    )
    time.sleep(6)
    sudo_run(
        c,
        "systemctl status ar-hud.service --no-pager | head -20",
        label="post-restart status",
        ok_nonzero=True,
    )
    sudo_run(c, "pgrep -af ar-hud | head -5", label="process tree", ok_nonzero=True)

    # 5. screenshot
    sudo_run(
        c,
        "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /home/radxa/shot.png 2>&1 && ls -la /home/radxa/shot.png",
        label="screenshot",
    )
    sftp = c.open_sftp()
    LOCAL_SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
    sftp.get("/home/radxa/shot.png", str(LOCAL_SCREENSHOT_OUT))
    sftp.close()
    print(
        f"\n[+] screenshot -> {LOCAL_SCREENSHOT_OUT} "
        f"({LOCAL_SCREENSHOT_OUT.stat().st_size:,}B)"
    )

    c.close()
    print("\n[done]")


if __name__ == "__main__":
    main()
