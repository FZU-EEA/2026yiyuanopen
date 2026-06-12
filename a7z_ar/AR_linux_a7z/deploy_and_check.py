#!/usr/bin/env python3
"""
Deploy updated ar-hud files to Radxa board and verify pygame KMSDRM.
"""

import paramiko
import time
import sys
import os

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

LOCAL_FILES = [
    r"E:\2026socgit\a7z_ar\_archive\AR_hud_linux\ar_hud_linux\theme.py",
    r"E:\2026socgit\a7z_ar\_archive\AR_hud_linux\ar_hud_linux\hud_view.py",
    r"E:\2026socgit\a7z_ar\_archive\AR_hud_linux\ar_hud_linux\main.py",
]
REMOTE_DIR = "/opt/ar-hud-linux/ar_hud_linux"

def run(ssh, cmd, timeout=60):
    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err

def connect():
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(HOST, username=USER, password=PASS, timeout=15)
    return ssh

def main():
    print("=== Connecting to board ===")
    ssh = connect()
    print("Connected.")

    # --- Step 1: Wait for pip process to finish ---
    print("\n=== Step 1: Waiting for pip build to finish (max 20 min) ===")
    deadline = time.time() + 20 * 60
    poll_interval = 15
    while True:
        rc, out, err = run(ssh, "pgrep -f 'pip install.*pygame-ce'", timeout=10)
        if rc != 0 or out.strip() == "":
            print("pip process no longer running.")
            break
        remaining = int(deadline - time.time())
        if time.time() > deadline:
            print("ERROR: pip still running after 20 minutes. Stopping.")
            ssh.close()
            sys.exit(1)
        print(f"  pip still running (pids: {out.strip()}), waiting {poll_interval}s... ({remaining}s left)")
        time.sleep(poll_interval)

    # --- Step 2: Verify KMSDRM ---
    print("\n=== Step 2: Verifying pygame KMSDRM ===")
    kmsdrm_cmd = "SDL_VIDEODRIVER=kmsdrm python3 -c \"import pygame; pygame.display.init(); print('OK')\""
    rc, out, err = run(ssh, kmsdrm_cmd, timeout=30)
    kmsdrm_ok = (rc == 0 and "OK" in out)
    print(f"  rc={rc}")
    print(f"  stdout: {out.strip()}")
    print(f"  stderr: {err.strip()}")
    if kmsdrm_ok:
        print("  KMSDRM: AVAILABLE")
    else:
        print("  KMSDRM: FAILED")

    # --- Step 3: Upload files ---
    print("\n=== Step 3: Uploading files via SFTP ===")
    sftp = ssh.open_sftp()
    for local_path in LOCAL_FILES:
        fname = os.path.basename(local_path)
        tmp_path = f"/tmp/{fname}"
        remote_path = f"{REMOTE_DIR}/{fname}"
        if not os.path.exists(local_path):
            print(f"  WARNING: local file not found: {local_path}")
            continue
        print(f"  Uploading {fname} -> {tmp_path}")
        sftp.put(local_path, tmp_path)
        install_cmd = f"echo radxa | sudo -S install -m 644 {tmp_path} {remote_path}"
        rc, out, err = run(ssh, install_cmd, timeout=15)
        if rc != 0:
            print(f"  ERROR installing {fname}: {err.strip()}")
        else:
            print(f"  Installed {fname} -> {remote_path}")
    sftp.close()

    # --- Step 4: Remote compile check ---
    print("\n=== Step 4: Compile check ===")
    rc, out, err = run(ssh, "cd /opt/ar-hud-linux && python3 -m py_compile ar_hud_linux/*.py", timeout=30)
    if rc == 0:
        print("  py_compile: PASSED")
    else:
        print(f"  py_compile: FAILED\n  {err.strip()}")

    # --- Step 5 or 6 ---
    if kmsdrm_ok:
        print("\n=== Step 5: Restarting ar-hud.service ===")
        rc, out, err = run(ssh, "echo radxa | sudo -S systemctl restart ar-hud.service", timeout=30)
        print(f"  restart rc={rc}")
        print("  Waiting 8s...")
        time.sleep(8)
        rc, out, err = run(ssh, "systemctl status ar-hud.service --no-pager | head -25", timeout=15)
        print(f"  Service status:\n{out}")
        rc2, out2, err2 = run(ssh, "tail -40 /var/log/ar-hud.log", timeout=15)
        print(f"  ar-hud.log tail:\n{out2}")
        # Check active running
        if "active (running)" in out:
            print("  ar-hud.service: active (running) - GOOD")
        else:
            print("  ar-hud.service: NOT running - check logs above")
        # Check /dev/dri/card0
        rc3, out3, err3 = run(ssh, "ls -la /proc/$(systemctl show ar-hud.service -p MainPID --value)/fd 2>/dev/null | grep card0 || echo 'card0 not held'", timeout=10)
        print(f"  DRI check: {out3.strip()}")
    else:
        print("\n=== Step 6: KMSDRM failed — enabling smart-home.service ===")
        rc, out, err = run(ssh, "echo radxa | sudo -S systemctl enable --now smart-home.service", timeout=30)
        print(f"  enable smart-home rc={rc}  {out.strip()}  {err.strip()}")
        print("  ar-hud NOT restarted (KMSDRM unavailable).")

    ssh.close()
    print("\n=== Done ===")

if __name__ == "__main__":
    main()
