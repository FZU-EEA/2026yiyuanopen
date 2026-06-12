"""Deploy the fixed main.py to the lamp, racing the old firmware's blocking
MQTT connect that wedges the REPL.

Strategy: the old firmware's WDT reboots the board every ~30 s while wedged,
and each reboot gives a few seconds of responsive REPL before Wi-Fi+MQTT can
wedge it again. So: short-timeout mpremote attempts, back-to-back, until one
lands inside a window. WDT reboots also re-enumerate the native USB-CDC, so
the port may blip — wait for it to come back between attempts.

Usage:
  python deploy_watch.py            # auto: use lamp port if present, else watch
  python deploy_watch.py COM7      # target a known port directly
"""
import os
import subprocess
import sys
import time

from serial.tools import list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.path.join(HERE, "main.py")
MPREMOTE = r"D:\anaconda3\Scripts\mpremote.exe"
WATCH_TIMEOUT = 900          # s to wait for a port to (re)appear
ATTEMPTS = 24                # deploy attempts (each <= ATTEMPT_TIMEOUT s)
ATTEMPT_TIMEOUT = 15         # s per mpremote call — short, to cycle fast
LAMP_HINTS = ("USB 串行设备", "USB Serial Device")  # ESP32-C6 native CDC on Win

local_size = os.path.getsize(MAIN)
print(f"[deploy] local main.py = {local_size} bytes", flush=True)


def run(args, timeout):
    print("[run]", " ".join(args), flush=True)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"[run] TIMEOUT after {timeout}s (board likely wedged — will retry)")
        return 124, ""
    out = (r.stdout or "") + (r.stderr or "")
    if out.strip():
        print(out.strip())
    return r.returncode, out


def find_lamp_port():
    for p in list_ports.comports():
        desc = p.description or ""
        if any(h in desc for h in LAMP_HINTS):
            return p.device
    return None


def wait_for_port(timeout):
    """Return a lamp port: existing CDC port, or the next NEW port to appear."""
    existing = find_lamp_port()
    if existing:
        print(f"[watch] lamp-like port already present: {existing}")
        return existing
    baseline = {p.device for p in list_ports.comports()}
    print(f"[watch] baseline: {sorted(baseline)}")
    print("[watch] >>> UNPLUG and REPLUG the lamp's USB cable now <<<", flush=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        now = {p.device for p in list_ports.comports()}
        new = now - baseline
        if new:
            port = sorted(new)[0]
            print(f"[watch] new port: {port}")
            return port
        baseline &= now  # replug = old port vanishes first
        time.sleep(0.4)
    return None


def port_present(port):
    return any(p.device == port for p in list_ports.comports())


def main():
    if len(sys.argv) > 1:
        port = sys.argv[1]
        print(f"[deploy] target port given: {port}")
    else:
        port = wait_for_port(WATCH_TIMEOUT)
        if not port:
            print(f"[watch] TIMEOUT after {WATCH_TIMEOUT}s — no port")
            sys.exit(1)
        time.sleep(2.0)  # let Windows finish CDC setup

    copied = False
    for attempt in range(1, ATTEMPTS + 1):
        # WDT reboots re-enumerate the CDC — wait for the port to come back.
        if not port_present(port):
            print(f"[deploy] {port} gone (WDT reboot?) — waiting for re-enum")
            t0 = time.time()
            while time.time() - t0 < 20 and not port_present(port):
                # it may also come back under a different number
                np = find_lamp_port()
                if np and np != port:
                    print(f"[deploy] lamp re-enumerated as {np}")
                    port = np
                    break
                time.sleep(0.3)
            time.sleep(1.0)
        print(f"[deploy] attempt {attempt}/{ATTEMPTS}: cp main.py -> {port}")
        rc, _ = run([MPREMOTE, "connect", port, "cp", MAIN, ":main.py"],
                    timeout=ATTEMPT_TIMEOUT)
        if rc == 0:
            copied = True
            break
        time.sleep(0.3)

    if not copied:
        print("[deploy] FAILED: no attempt landed inside a REPL window")
        sys.exit(1)

    rc, out = run([MPREMOTE, "connect", port, "exec",
                   "import os;print('REMOTE_SIZE', os.stat('main.py')[6])"],
                  timeout=ATTEMPT_TIMEOUT)
    if f"REMOTE_SIZE {local_size}" in out:
        print("[verify] size match OK")
    else:
        print("[verify] WARNING: size mismatch/no output — verify manually")

    run([MPREMOTE, "connect", port, "reset"], timeout=10)
    print(f"[done] deployed + reset on {port} — fixed firmware live")


if __name__ == "__main__":
    main()
