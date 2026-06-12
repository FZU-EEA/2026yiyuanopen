"""Raw-REPL rescue uploader for the wedged lamp — no mpremote.

Why: the old firmware blocks in MQTT connect within seconds of boot (REPL
deaf), and the WDT reboots it every ~30 s. mpremote loses that race (process
spawn overhead + its pip launcher leaves orphan children holding the port on
timeout). This script holds the port itself via pyserial, spams Ctrl-C from
the instant the CDC (re)enumerates, and rides through WDT reboots by
reopening — so the interrupt lands in the first few hundred ms of a fresh
boot, before Wi-Fi/MQTT can wedge it.

Once at the REPL: extend the WDT to 120 s (it may already be armed and
unfeedable), upload main.py in chunks over raw REPL, verify size, hard-reset.

Usage: python lamp_rescue.py [total_timeout_s] [live]   (default 300)
  live — board is healthy/responsive: skip the unplug/replug gate and grab the
         existing port directly. Still extends the WDT first (the fixed
         firmware arms a 20 s WDT that nothing feeds once we hold the REPL).
"""
import os
import sys
import time

import serial
from serial.tools import list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.path.join(HERE, "main.py")
PORT_HINTS = ("USB 串行设备", "USB Serial Device")  # C6 native CDC on Windows
ARGS = sys.argv[1:]
TOTAL_TIMEOUT = next((int(a) for a in ARGS if a.isdigit()), 300)
LIVE = "live" in ARGS

DATA = open(MAIN, "rb").read()
print(f"[rescue] local main.py = {len(DATA)} bytes", flush=True)


def find_port():
    for p in list_ports.comports():
        if any(h in (p.description or "") for h in PORT_HINTS):
            return p.device
    return None


def read_for(s, dur):
    buf = b""
    t0 = time.time()
    while time.time() - t0 < dur:
        chunk = s.read(512)
        if chunk:
            buf += chunk
    return buf


def catch_repl(s, window=40):
    """Spam Ctrl-C until a '>>>' prompt appears. Raises SerialException if the
    port dies (WDT reboot) — caller reopens and retries."""
    buf = b""
    t0 = time.time()
    while time.time() - t0 < window:
        s.write(b"\x03")        # KeyboardInterrupt
        time.sleep(0.05)
        chunk = s.read(512)
        if chunk:
            buf += chunk
            if b">>>" in buf[-300:]:
                return True
    return False


def enter_raw(s):
    s.reset_input_buffer()
    s.write(b"\r\x01")          # Ctrl-A → raw REPL
    resp = read_for(s, 0.6)
    return b"raw REPL" in resp or resp.rstrip().endswith(b">")


def raw_exec(s, code, timeout=8):
    """Execute `code` in raw REPL; return stdout bytes. Raises on remote error."""
    s.write(code.encode() + b"\x04")
    t0 = time.time()
    buf = b""
    while time.time() - t0 < timeout:
        chunk = s.read(512)
        if chunk:
            buf += chunk
            if buf.count(b"\x04") >= 2 and buf.rstrip().endswith(b">"):
                break
    if not buf.startswith(b"OK"):
        raise RuntimeError(f"raw exec: no OK ({buf[:120]!r})")
    body = buf[2:]
    out, _, rest = body.partition(b"\x04")
    err, _, _ = rest.partition(b"\x04")
    if err.strip():
        raise RuntimeError(f"remote error: {err.decode(errors='replace')}")
    return out


def upload(s):
    # 1. Defuse the unfeedable WDT main.py may have armed: re-init to 120 s.
    out = raw_exec(
        s,
        "try:\n import machine\n machine.WDT(timeout=120000)\n print('WDT120')\n"
        "except Exception as e:\n print('WDTERR', e)",
    )
    print("[rescue] wdt:", out.decode(errors="replace").strip())

    # 2. Chunked write — 4×256 B per exec keeps raw-REPL input buffers happy.
    raw_exec(s, "f=open('main.py','wb')")
    CH = 256
    chunks = [DATA[i:i + CH] for i in range(0, len(DATA), CH)]
    for gi in range(0, len(chunks), 4):
        group = chunks[gi:gi + 4]
        code = "\n".join(f"f.write({c!r})" for c in group)
        raw_exec(s, code)
        done = min(gi + 4, len(chunks))
        print(f"[rescue] wrote {done}/{len(chunks)} chunks", flush=True)
    raw_exec(s, "f.close()")

    # 3. Verify size.
    out = raw_exec(s, "import os\nprint(os.stat('main.py')[6])")
    remote = int(out.strip() or b"-1")
    if remote != len(DATA):
        raise RuntimeError(f"size mismatch: remote={remote} local={len(DATA)}")
    print(f"[rescue] verify OK: {remote} bytes")

    # 4. Hard reset into the fixed firmware. The board drops off the bus
    #    mid-response, so a timeout/serial error here IS the success path.
    try:
        raw_exec(s, "import machine\nmachine.reset()", timeout=3)
    except (serial.SerialException, RuntimeError):
        pass
    print("[rescue] reset sent")


def wait_clean_replug(t_end):
    """Require an unplug first (port absent >= 2 s) so we never touch the
    poisoned pre-replug device instance (stale usbser state blocks opens for
    ~40 s), then return the instant the port re-enumerates."""
    print("[rescue] >>> UNPLUG the lamp USB now; replug after ~3 s <<<", flush=True)
    absent_since = None
    while time.time() < t_end:
        port = find_port()
        if port is None:
            if absent_since is None:
                absent_since = time.time()
                print("[rescue] port gone — now REPLUG", flush=True)
        elif absent_since is not None and time.time() - absent_since >= 2.0:
            print(f"[rescue] fresh enumeration: {port}", flush=True)
            return port
        time.sleep(0.1)
    return None


def main():
    t_end = time.time() + TOTAL_TIMEOUT
    if LIVE:
        print("[rescue] live mode — using the already-present port, no replug")
    else:
        first = wait_clean_replug(t_end)
        if not first:
            print("[FAIL] no clean replug observed in time")
            return 1
    attempt = 0
    while time.time() < t_end:
        port = find_port()
        if not port:
            time.sleep(0.1)
            continue
        attempt += 1
        try:
            s = serial.Serial(port, 115200, timeout=0.05, write_timeout=2)
        except Exception as e:
            print(f"[rescue] open {port} failed: {type(e).__name__} — retrying", flush=True)
            time.sleep(0.2)
            continue
        print(f"[rescue] attempt {attempt}: opened {port}", flush=True)
        try:
            # Listen before talking: a healthy MicroPython prints its boot
            # banner. Captured bytes = firmware alive; silence + a write
            # timeout below = chip not running (brownout/power suspect).
            banner = read_for(s, 1.2)
            if banner:
                print(f"[rescue] boot output: {banner[:300]!r}", flush=True)
            else:
                print("[rescue] no boot output (board mute)", flush=True)
            print("[rescue] spamming Ctrl-C…", flush=True)
            if not catch_repl(s, window=40):
                print("[rescue] no REPL inside window (still wedged) — recycling")
                s.close()
                continue
            print("[rescue] REPL caught! entering raw mode")
            if not enter_raw(s):
                print("[rescue] raw REPL entry failed — recycling")
                s.close()
                continue
            upload(s)
            s.close()
            print("[done] fixed main.py deployed; lamp rebooting into it")
            return 0
        except serial.SerialException as e:
            # WDT reboot mid-flight → port died; reopen on re-enumeration
            print(f"[rescue] port dropped ({e.__class__.__name__}) — riding through reboot")
            try:
                s.close()
            except Exception:
                pass
            time.sleep(0.3)
        except RuntimeError as e:
            print(f"[rescue] {e} — retrying from scratch")
            try:
                s.close()
            except Exception:
                pass
            time.sleep(0.5)
    print(f"[FAIL] gave up after {TOTAL_TIMEOUT}s")
    return 1


if __name__ == "__main__":
    sys.exit(main())
