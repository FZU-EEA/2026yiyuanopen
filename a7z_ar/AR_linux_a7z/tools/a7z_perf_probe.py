#!/usr/bin/env python3
"""A7Z performance probe — decide CPU-bound vs GPU-bound for the Slint UIs.

First pass is fully READ-ONLY: it gathers the facts that drive the A7Z render
optimisation — which UI unit is live, the real SLINT_BACKEND in the running
process (X11/winit vs linuxkms direct KMS), the CPU governor + current freq,
the EGL/GL renderer string for the IMG BXM GPU, per-process CPU% / RSS, load,
and SoC temperature.

Optional `--fps UNIT` does ONE reversible intrusive step: drops in
`SLINT_DEBUG_PERFORMANCE=<mode>` for that systemd unit, restarts it, tails the
log to capture ~N seconds of frame-timing lines, then removes the drop-in and
restarts clean. Nothing persistent is left on the board.

Usage:
    python a7z_perf_probe.py                       # read-only report
    python a7z_perf_probe.py --fps ar-hud          # + frame timings (reversible)
    python a7z_perf_probe.py --fps smart-home --secs 15

Creds default to the lab board; override with --host/--user/--password or
env A7Z_HOST / A7Z_USER / A7Z_PASS.
"""
import argparse
import os
import sys
import time

try:
    import paramiko
except ImportError:
    sys.exit("paramiko required:  pip install paramiko  (or use anaconda python)")

DEF_HOST = os.environ.get("A7Z_HOST", "192.168.3.203")
DEF_USER = os.environ.get("A7Z_USER", "radxa")
DEF_PASS = os.environ.get("A7Z_PASS", "radxa")

UNITS = ["ar-hud", "smart-home", "ar-mode-switcher", "ar-ble-hub"]
# process name (pidof) for each UI unit
UNIT_PROC = {"ar-hud": "ar-hud", "smart-home": "smart_home"}

# Read-only diagnostic commands. Each (label, shell). `sudo -n` so we never hang
# on a password prompt; commands that need root degrade gracefully.
READONLY = [
    ("active units",
     "systemctl is-active " + " ".join(UNITS) + " 2>/dev/null | paste -sd' ' -"),
    ("SoC / cpuinfo",
     "grep -m1 'model name\\|Hardware\\|Model' /proc/cpuinfo /sys/firmware/devicetree/base/model 2>/dev/null | tr -d '\\0'; echo \"nproc=$(nproc)\""),
    ("cpu governor",
     "for p in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo -n \"$(cat $p) \"; done; echo; "
     "echo cur_kHz: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null) "
     "max_kHz: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq 2>/dev/null)"),
    ("GPU / DRM",
     "for d in /sys/class/drm/card*/device/uevent; do cat $d 2>/dev/null | grep -i 'DRIVER\\|PCI_ID'; done; "
     "ls -1 /sys/class/drm 2>/dev/null | tr '\\n' ' '; echo"),
    ("EGL/GL renderer",
     "(eglinfo 2>/dev/null | grep -m4 -i 'renderer\\|vendor\\|EGL_VERSION') || "
     "(glxinfo -B 2>/dev/null | grep -i 'renderer\\|OpenGL version') || echo '(no eglinfo/glxinfo installed)'"),
    ("loadavg / mem",
     "cat /proc/loadavg; free -m | awk 'NR==1||/Mem/'"),
    ("SoC temp (m°C)",
     "for z in /sys/class/thermal/thermal_zone*/temp; do echo -n \"$(cat $z) \"; done; echo"),
    ("display server",
     "pgrep -a 'Xorg|lightdm|wayland|weston' 2>/dev/null | head -4 || echo '(none — likely direct KMS)'"),
]


def run(cli, cmd, timeout=20):
    _in, out, err = cli.exec_command(cmd, timeout=timeout)
    o = out.read().decode("utf-8", "replace").strip()
    e = err.read().decode("utf-8", "replace").strip()
    return o, e


def proc_probe(cli, unit):
    """Per-process CPU% + RSS for the UI process (read-only)."""
    proc = UNIT_PROC.get(unit)
    if not proc:
        return f"(unit {unit} has no UI process)"
    cmd = (
        f"pid=$(pidof {proc} | awk '{{print $1}}'); "
        f"[ -z \"$pid\" ] && {{ echo 'not running'; exit 0; }}; "
        f"echo pid=$pid; "
        # 2-sample top to get steady CPU%; ARM busybox/procps both OK
        f"top -b -n2 -d1 -p $pid 2>/dev/null | awk '/{proc}/{{c=$9; r=$6}} END{{print \"CPU%=\"c\"  RES=\"r}}'; "
        f"awk '/VmRSS/{{print \"VmRSS=\"$2\" \"$3}}' /proc/$pid/status; "
        # the env that actually decides the render path
        f"tr '\\0' '\\n' < /proc/$pid/environ 2>/dev/null | grep -iE 'SLINT_BACKEND|DISPLAY|SLINT_DEBUG' | paste -sd' ' -"
    )
    o, _ = run(cli, cmd)
    return o or "(no data — need sudo for /proc/environ?)"


def fps_probe(cli, unit, mode, secs):
    """Reversible: drop in SLINT_DEBUG_PERFORMANCE, restart, tail, revert."""
    dropdir = f"/etc/systemd/system/{unit}.service.d"
    drop = f"{dropdir}/zz-perfprobe.conf"
    conf = f"[Service]\\nEnvironment=SLINT_DEBUG_PERFORMANCE={mode}\\nEnvironment=RUST_LOG=info\\n"
    log = f"/var/log/{UNIT_PROC.get(unit, unit)}.log"
    print(f"\n--- FPS probe: {unit} (mode={mode}, {secs}s) — reversible ---")
    setup = (
        f"sudo -n mkdir -p {dropdir} && "
        f"printf '{conf}' | sudo -n tee {drop} >/dev/null && "
        f"sudo -n systemctl daemon-reload && sudo -n systemctl restart {unit} && echo OK"
    )
    o, e = run(cli, setup)
    if "OK" not in o:
        print(f"  setup failed (need passwordless sudo?): {e or o}")
        return
    try:
        time.sleep(secs + 3)
        o, _ = run(cli, f"grep -aiE 'frame|fps|render' {log} 2>/dev/null | tail -25")
        print(o or "  (no frame-timing lines — UI may be idle/lazy; try --mode refresh_full_speed,console)")
    finally:
        teardown = (
            f"sudo -n rm -f {drop} && sudo -n systemctl daemon-reload && "
            f"sudo -n systemctl restart {unit} && echo REVERTED"
        )
        o, e = run(cli, teardown)
        print("  " + ("reverted clean." if "REVERTED" in o else f"REVERT FAILED — remove {drop} by hand: {e or o}"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=DEF_HOST)
    ap.add_argument("--user", default=DEF_USER)
    ap.add_argument("--password", default=DEF_PASS)
    ap.add_argument("--fps", metavar="UNIT", help="ar-hud | smart-home")
    ap.add_argument("--mode", default="refresh_lazy,console",
                    help="SLINT_DEBUG_PERFORMANCE value (e.g. refresh_full_speed,console)")
    ap.add_argument("--secs", type=int, default=12)
    args = ap.parse_args()

    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(args.host, username=args.user, password=args.password, timeout=12)
    print(f"# A7Z perf probe @ {args.user}@{args.host}\n")

    for label, cmd in READONLY:
        o, e = run(cli, cmd)
        print(f"## {label}\n{o or e or '(empty)'}\n")

    active, _ = run(cli, "systemctl is-active ar-hud smart-home 2>/dev/null | paste -sd' ' -")
    print(f"## per-process (UI)\nactive: {active}")
    for unit in ("ar-hud", "smart-home"):
        st, _ = run(cli, f"systemctl is-active {unit} 2>/dev/null")
        if st == "active":
            print(f"[{unit}]\n{proc_probe(cli, unit)}")
    print()

    if args.fps:
        fps_probe(cli, args.fps, args.mode, args.secs)

    cli.close()


if __name__ == "__main__":
    main()
