#!/usr/bin/env python3
"""
Apply Bug 2 (edp0 extcon) + Bug 3 (xhci2 SS PHY) DTB patches,
update the dpkg postinst hook, then reboot and collect post-boot diagnostics.
"""

import sys
import time
import paramiko

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

DTB = "/usr/lib/linux-image-5.15.147-16-a733/allwinner/sun60i-a733-cubie-a7z.dtb"
HOOK = "/etc/kernel/postinst.d/zz-fix-typec-dp-vdo"

SUDO = f"echo {PASS} | sudo -S"


def connect(timeout=15):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=timeout)
    return c


def run(client, cmd, timeout=30):
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode()
    err = stderr.read().decode()
    rc = stdout.channel.recv_exit_status()
    return rc, out, err


def sh(client, cmd, label="", timeout=30):
    rc, out, err = run(client, cmd, timeout=timeout)
    tag = f"[{label}] " if label else ""
    print(f"{tag}$ {cmd}")
    if out.strip():
        print(out.rstrip())
    if err.strip():
        # Filter sudo password prompt noise
        filtered = "\n".join(
            l for l in err.splitlines()
            if not l.startswith("[sudo]") and "password for" not in l
        )
        if filtered.strip():
            print("STDERR:", filtered.rstrip())
    print(f"  -> rc={rc}")
    return rc, out, err


# ── Updated hook content ────────────────────────────────────────────────────
HOOK_CONTENT = r"""#!/bin/sh
# dpkg kernel postinst hook: fix TypeC DP VDO + extcon + xhci2 SS PHY in DTB
# Installed by hand; re-run after every kernel upgrade.
#
# Hardcoded phandles: 0x235 (phy_switcher@10), 0x1ff (combo1-usb-phy).
# These may shift after a major DT version bump — re-check with:
#   dtc -I dtb -O dts $DTB | grep -B2 'phandle'
# if the patches stop having effect.

set -e

VERSION="$1"
DTB="/usr/lib/linux-image-${VERSION}/allwinner/sun60i-a733-cubie-a7z.dtb"

[ -f "$DTB" ] || exit 0

# ── Bug 1: VDO fix (altmode@0) ────────────────────────────────────────────
ALTMODE="/soc@3000000/twi@7084000/et7304@4e/connector/altmodes/altmode@0"
CURRENT_VDO=$(fdtget -t i "$DTB" "$ALTMODE" vdo 2>/dev/null || echo "ERR")
TARGET_VDO=789575   # 0x0c0c47

if [ "$CURRENT_VDO" != "$TARGET_VDO" ]; then
    echo "zz-fix-typec-dp-vdo: patching VDO $CURRENT_VDO -> $TARGET_VDO"
    fdtput -t i "$DTB" "$ALTMODE" vdo "$TARGET_VDO"
else
    echo "zz-fix-typec-dp-vdo: VDO already correct ($CURRENT_VDO)"
fi

# ── Bug 2: edp0 extcon -> phy_switcher (phandle 0x235) ───────────────────
EDP="/soc@3000000/edp0@5720000"
CURRENT_EXTCON=$(fdtget -t x "$DTB" "$EDP" extcon 2>/dev/null || echo "ERR")
TARGET_EXTCON="235"   # 0x235 = phy_switcher@10

if [ "$CURRENT_EXTCON" != "$TARGET_EXTCON" ]; then
    echo "zz-fix-typec-dp-vdo: patching edp0 extcon $CURRENT_EXTCON -> 0x$TARGET_EXTCON"
    fdtput -t x "$DTB" "$EDP" extcon 0x235
else
    echo "zz-fix-typec-dp-vdo: edp0 extcon already correct (0x$CURRENT_EXTCON)"
fi

# ── Bug 3: xhci2 SS PHY -> combo1-usb-phy (phandle 0x1ff) ────────────────
XHCI="/soc@3000000/xhci2-controller@6a00000"
CURRENT_PHYS=$(fdtget -t x "$DTB" "$XHCI" phys 2>/dev/null || echo "ERR")
TARGET_PHYS="96 1ff"  # combo0-utmi (0x96) + combo1-usb-phy (0x1ff)

if [ "$CURRENT_PHYS" != "$TARGET_PHYS" ]; then
    echo "zz-fix-typec-dp-vdo: patching xhci2 phys '$CURRENT_PHYS' -> '$TARGET_PHYS'"
    fdtput -t x "$DTB" "$XHCI" phys 0x96 0x1ff
else
    echo "zz-fix-typec-dp-vdo: xhci2 phys already correct ($CURRENT_PHYS)"
fi

echo "zz-fix-typec-dp-vdo: done for kernel ${VERSION}"
"""


def main():
    print("=" * 60)
    print("Step 1: Connect and backup DTB")
    print("=" * 60)

    client = connect()

    # 1. Backup
    ts_cmd = "date +%Y%m%d-%H%M%S"
    _, ts, _ = run(client, ts_cmd)
    ts = ts.strip()
    bak = f"{DTB}.bak-bug23-{ts}"
    sh(client, f"{SUDO} cp {DTB} {bak}", "BACKUP")
    sh(client, f"ls -lh {bak}", "BACKUP-VERIFY")

    print()
    print("=" * 60)
    print("Step 2: Apply Bug 2 patch — edp0 extcon")
    print("=" * 60)

    sh(client,
       f"{SUDO} fdtput -t x {DTB} /soc@3000000/edp0@5720000 extcon 0x235",
       "BUG2-PATCH")
    rc, out, _ = sh(client,
       f"fdtget -t x {DTB} /soc@3000000/edp0@5720000 extcon",
       "BUG2-VERIFY")
    val = out.strip()
    if val == "235":
        print("  BUG2 PASS: extcon = 0x235 (phy_switcher)")
    else:
        print(f"  BUG2 FAIL: extcon = {val!r} (expected 235)")

    print()
    print("=" * 60)
    print("Step 3: Apply Bug 3 patch — xhci2 SS PHY")
    print("=" * 60)

    sh(client,
       f"{SUDO} fdtput -t x {DTB} /soc@3000000/xhci2-controller@6a00000 phys 0x96 0x1ff",
       "BUG3-PATCH")
    rc, out, _ = sh(client,
       f"fdtget -t x {DTB} /soc@3000000/xhci2-controller@6a00000 phys",
       "BUG3-VERIFY")
    val = out.strip()
    if val == "96 1ff":
        print("  BUG3 PASS: phys = 0x96 0x1ff (combo0-utmi + combo1-usb-phy)")
    else:
        print(f"  BUG3 FAIL: phys = {val!r} (expected '96 1ff')")

    print()
    print("=" * 60)
    print("Step 4: VDO sanity check")
    print("=" * 60)

    rc, out, _ = sh(client,
       f"fdtget -t i {DTB} /soc@3000000/twi@7084000/et7304@4e/connector/altmodes/altmode@0 vdo",
       "VDO-CHECK")
    val = out.strip()
    if val == "789575":
        print("  VDO PASS: 789575 (0xc0c47) unchanged")
    else:
        print(f"  VDO WARN: {val!r} (expected 789575)")

    print()
    print("=" * 60)
    print("Step 5: Update dpkg postinst hook")
    print("=" * 60)

    # Write hook via tee with sudo
    import shlex
    hook_escaped = HOOK_CONTENT.replace("'", "'\\''")
    # Use a here-doc approach through sh -c
    write_cmd = f"printf '%s' '{hook_escaped}' | {SUDO} tee {HOOK} > /dev/null"
    # Safer: write to /tmp first then sudo mv
    tmp_hook = "/tmp/zz-fix-typec-dp-vdo.new"

    # Write via stdin using sftp
    sftp = client.open_sftp()
    with sftp.open(tmp_hook, "w") as f:
        f.write(HOOK_CONTENT)
    sftp.close()
    print(f"  Written to {tmp_hook}")

    sh(client, f"{SUDO} cp {tmp_hook} {HOOK}", "HOOK-INSTALL")
    sh(client, f"{SUDO} chmod 755 {HOOK}", "HOOK-CHMOD")
    sh(client, f"cat {HOOK}", "HOOK-CONTENT")

    print()
    print("=" * 60)
    print("Step 6: Schedule reboot (2s delayed via systemd-run)")
    print("=" * 60)

    sh(client,
       f"{SUDO} bash -c 'sync && systemd-run --on-active=2 systemctl reboot'",
       "REBOOT")
    client.close()
    print("  SSH closed. Waiting 40s for device to go down and come back up...")

    time.sleep(40)

    print()
    print("=" * 60)
    print("Step 7: Reconnect (retry loop, up to 4 min)")
    print("=" * 60)

    client2 = None
    for attempt in range(1, 17):  # 16 * 15s = 240s = 4 min
        try:
            print(f"  Attempt {attempt}/16 at {time.strftime('%H:%M:%S')}...")
            client2 = connect(timeout=15)
            print("  Connected!")
            break
        except Exception as e:
            print(f"  Not up yet ({e}), retrying in 15s...")
            time.sleep(15)

    if client2 is None:
        print("ERROR: Could not reconnect within 4 minutes.")
        sys.exit(1)

    print()
    print("=" * 60)
    print("Step 8: Post-reboot diagnostics")
    print("=" * 60)

    # Give systemd a few more seconds to fully initialize
    time.sleep(5)

    print("\n--- dmesg: switcher / mux / EDP / phy / extcon ---")
    sh(client2,
       "dmesg | grep -E 'switcher|mux state|EDP|phy_switch|tcpci|combo|edp_aux' | head -50",
       "DMESG", timeout=15)

    print("\n--- extcon3 state (drm-dp) ---")
    sh(client2, "cat /sys/class/extcon/extcon3/state", "EXTCON3")

    print("\n--- All extcon states ---")
    sh(client2,
       "for d in /sys/class/extcon/*/state; do echo \"$d:\"; cat $d; done",
       "EXTCON-ALL")

    print("\n--- DRM DP-1 status ---")
    sh(client2, "cat /sys/class/drm/card0-DP-1/status 2>/dev/null || echo 'not found'", "DRM-DP1")

    print("\n--- EDID byte count ---")
    sh(client2,
       "wc -c /sys/class/drm/card0-DP-1/edid 2>/dev/null || echo 'no edid file'",
       "EDID")

    print("\n--- eDP hotplug attr ---")
    sh(client2,
       "cat /sys/devices/virtual/edp/edp/attr/hotplug 2>/dev/null || echo 'not found'",
       "EDP-HOTPLUG")

    print("\n--- Running services check (ar-hud / smart-home / dp-hotplug) ---")
    sh(client2,
       "systemctl is-active ar-hud.service smart-home.service dp-hotplug.service 2>/dev/null || true",
       "SERVICES")

    print("\n--- DTB patch values confirmed on running kernel ---")
    sh(client2,
       f"fdtget -t x {DTB} /soc@3000000/edp0@5720000 extcon",
       "LIVE-BUG2")
    sh(client2,
       f"fdtget -t x {DTB} /soc@3000000/xhci2-controller@6a00000 phys",
       "LIVE-BUG3")
    sh(client2,
       f"fdtget -t i {DTB} /soc@3000000/twi@7084000/et7304@4e/connector/altmodes/altmode@0 vdo",
       "LIVE-VDO")

    client2.close()
    print("\nAll done.")


if __name__ == "__main__":
    main()
