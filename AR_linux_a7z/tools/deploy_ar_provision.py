"""Deploy ar-provision (BLE side-channel) bringup script + systemd unit
to qsm368zp gateway (192.168.3.200, root/root).

Result:
  /opt/ar-provision/bringup.sh                 (chmod 755)
  /etc/systemd/system/ar-provision.service     (chmod 644)
  systemctl daemon-reload + enable --now ar-provision.service
  hciconfig + bluetoothctl shows ARHUD-GW advertising.
"""
from __future__ import annotations

import sys
import time
import paramiko

HOST = "192.168.3.200"
USER = "root"
PASS = "root"

FILES = [
    (r"E:\2026socgit\smart-home-backend\tools\ar-provision-bringup.sh",
     "/opt/ar-provision/bringup.sh", "0755"),
    (r"E:\2026socgit\smart-home-backend\ar-provision.service",
     "/etc/systemd/system/ar-provision.service", "0644"),
]


def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(hostname=HOST, username=USER, password=PASS, timeout=15,
              allow_agent=False, look_for_keys=False)
    return c


def run(c, cmd, label=None, ok_nonzero=False):
    if label:
        print(f"\n--- {label} ---")
    print(f"$ {cmd}")
    stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(f"[stderr] {err.rstrip()}")
    print(f"[rc={rc}]")
    if rc != 0 and not ok_nonzero:
        raise SystemExit(f"failed: {cmd}")
    return rc, out


def main():
    print(f"[*] connect {HOST}")
    c = ssh()

    run(c, "mkdir -p /opt/ar-provision", label="ensure /opt/ar-provision")

    print("\n--- SFTP files ---")
    sftp = c.open_sftp()
    for local, remote, _ in FILES:
        tmp = f"/tmp/{remote.rsplit('/', 1)[-1]}.new"
        print(f"  put {local} -> {tmp}")
        sftp.put(local, tmp)
    sftp.close()

    print("\n--- install ---")
    for _, remote, mode in FILES:
        tmp = f"/tmp/{remote.rsplit('/', 1)[-1]}.new"
        run(c, f"install -m {mode} {tmp} {remote} && rm -f {tmp}")

    run(c, "systemctl daemon-reload", label="systemd reload")
    run(c, "systemctl enable --now ar-provision.service", label="enable+start")
    time.sleep(2)
    run(c, "systemctl status ar-provision.service --no-pager | head -15",
        label="post-start status", ok_nonzero=True)

    print("\n--- verify BLE advertising ---")
    run(c, "hciconfig hci0 | head -8", label="hci0 status")
    run(c, "hciconfig hci0 | grep -E 'Name|UP|ISCAN'", ok_nonzero=True)
    run(c, "tail -10 /var/log/ar-provision.log 2>&1 | tail -10", ok_nonzero=True)

    c.close()
    print("\n[done]")


if __name__ == "__main__":
    main()
