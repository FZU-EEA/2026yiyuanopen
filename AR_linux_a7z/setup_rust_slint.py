"""
Installs Rust toolchain + Slint build dependencies on Cubie A7Z board via SSH.
- Uses echo | sudo -S for password-less sudo
- Uses SFTP to upload files (avoids heredoc quoting issues)
- 14-minute hard cap on cargo fetch; partial progress reported on timeout
"""

import paramiko
import time
import io

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=15)
print(f"[CONNECTED] {HOST}", flush=True)


def run_cmd(label, cmd, timeout=120):
    """Open a fresh channel, run cmd, stream output, return (rc, text, elapsed, timed_out)."""
    print(f"\n{'='*60}", flush=True)
    print(f"[STEP] {label}", flush=True)
    print(f"[CMD]  {cmd[:160]}{'...' if len(cmd) > 160 else ''}", flush=True)
    print(f"{'='*60}", flush=True)

    t0 = time.time()
    chan = client.get_transport().open_session()
    chan.set_combine_stderr(True)
    chan.exec_command(cmd)

    buf = []
    timed_out = False
    while True:
        if chan.recv_ready():
            chunk = chan.recv(8192).decode("utf-8", errors="replace")
            buf.append(chunk)
            print(chunk, end="", flush=True)
        elif chan.exit_status_ready():
            while chan.recv_ready():
                chunk = chan.recv(8192).decode("utf-8", errors="replace")
                buf.append(chunk)
                print(chunk, end="", flush=True)
            break
        elif time.time() - t0 > timeout:
            timed_out = True
            print(f"\n[TIMEOUT] {label} exceeded {timeout}s", flush=True)
            chan.close()
            break
        else:
            time.sleep(0.15)

    elapsed = time.time() - t0
    rc = chan.recv_exit_status() if not timed_out else -1
    text = "".join(buf)
    print(f"\n[DONE] rc={rc} elapsed={elapsed:.1f}s", flush=True)
    return rc, text, elapsed, timed_out


# ─────────────────────────────────────────────
# STEP 1: Check / install Rust
# ─────────────────────────────────────────────
# First just check if cargo already present
rc_chk, out_chk, _, _ = run_cmd(
    "Step 1 – check cargo",
    "bash -lc 'source $HOME/.cargo/env 2>/dev/null; command -v cargo && cargo --version && rustc --version || echo NOT_FOUND'",
    timeout=15,
)

already_present = "cargo" in out_chk and "NOT_FOUND" not in out_chk
out1 = out_chk

if already_present:
    print("[INFO] Rust already installed — skipping rustup download", flush=True)
    out_ver = out_chk.strip()
    rc_ver = 0
else:
    print("[INFO] Rust not found — installing via rustup", flush=True)
    rc1, out1, elapsed1, to1 = run_cmd(
        "Step 1 – rustup install",
        "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain stable --profile minimal",
        timeout=600,
    )
    rc_ver, out_ver, _, _ = run_cmd(
        "Step 1b – versions",
        "bash -lc 'source $HOME/.cargo/env 2>/dev/null; cargo --version; rustc --version'",
        timeout=20,
    )

print(f"[VERSIONS] {out_ver.strip()}", flush=True)

# ─────────────────────────────────────────────
# STEP 2: apt build deps (sudo -S reads password from stdin)
# ─────────────────────────────────────────────
apt_cmd = (
    "echo radxa | sudo -S env DEBIAN_FRONTEND=noninteractive "
    "apt-get install -y "
    "build-essential pkg-config cmake "
    "libfontconfig1-dev libfreetype6-dev libxkbcommon-dev "
    "libinput-dev libudev-dev libgbm-dev libdrm-dev "
    "libxkbcommon-x11-dev libwayland-dev"
)
rc2, out2, elapsed2, to2 = run_cmd("Step 2 – apt deps", apt_cmd, timeout=300)

# Summarise apt output
newly_installed = []
for line in out2.splitlines():
    # "0 upgraded, 5 newly installed, ..." summary line
    if "newly installed" in line or "upgraded" in line:
        newly_installed.append(line.strip())
    # individual package install lines look like "Setting up libfoo (ver) ..."
print(f"[APT SUMMARY] {' | '.join(newly_installed) or '(see full output above)'}", flush=True)

# ─────────────────────────────────────────────
# STEP 3: pkg-config versions + IMG EGL/GBM/GLES
# ─────────────────────────────────────────────
rc3, out3, _, _ = run_cmd(
    "Step 3 – pkg-config + IMG libs",
    (
        "bash -c '"
        "echo FC=$(pkg-config --modversion fontconfig 2>&1); "
        "echo INPUT=$(pkg-config --modversion libinput 2>&1); "
        "echo GBM=$(pkg-config --modversion gbm 2>&1); "
        "ls /usr/local/lib/libEGL.so.1 /usr/local/lib/libgbm.so.1 /usr/local/lib/libGLESv2.so.2 2>&1"
        "'"
    ),
    timeout=20,
)

# ─────────────────────────────────────────────
# STEP 4a: Upload project files via SFTP
# ─────────────────────────────────────────────
CARGO_TOML = b"""\
[package]
name = "warm"
version = "0.1.0"
edition = "2021"
[dependencies]
slint = { version = "1.8", default-features = false, features = [
  "backend-linuxkms-noseat", "backend-winit", "renderer-femtovg", "std", "compat-1-2"
] }
[build-dependencies]
slint-build = "1.8"
"""

BUILD_RS = b"fn main() {}\n"
MAIN_RS  = b"fn main() {}\n"
MAIN_SLINT = b"export component Dummy inherits Window { width: 100px; height: 100px; }\n"

print("\n[STEP] Step 4a – upload project files via SFTP", flush=True)
# Create dirs first
run_cmd("mkdir cargo-warm", "mkdir -p /tmp/cargo-warm/src /tmp/cargo-warm/ui", timeout=10)

sftp = client.open_sftp()
for path, data in [
    ("/tmp/cargo-warm/Cargo.toml", CARGO_TOML),
    ("/tmp/cargo-warm/build.rs",   BUILD_RS),
    ("/tmp/cargo-warm/src/main.rs", MAIN_RS),
    ("/tmp/cargo-warm/ui/main.slint", MAIN_SLINT),
]:
    with sftp.file(path, "wb") as f:
        f.write(data)
    print(f"  uploaded {path}", flush=True)
sftp.close()

# Verify
rc_v, out_v, _, _ = run_cmd(
    "Step 4a verify",
    "cat /tmp/cargo-warm/Cargo.toml",
    timeout=10,
)

# ─────────────────────────────────────────────
# STEP 4b: cargo fetch
# ─────────────────────────────────────────────
t_fetch = time.time()
rc4, out4, elapsed4, to4 = run_cmd(
    "Step 4b – cargo fetch (Slint 1.8)",
    "bash -lc 'source $HOME/.cargo/env 2>/dev/null; cd /tmp/cargo-warm && cargo fetch 2>&1'",
    timeout=840,   # 14 minutes hard cap
)
fetch_elapsed = time.time() - t_fetch

# Count meaningful fetch lines
fetch_lines = [l for l in out4.splitlines()
               if any(k in l for k in ("Downloading", "Downloaded", "Fetching", "Updating", "Blocking"))]
print(f"[FETCH SUMMARY] elapsed={fetch_elapsed:.0f}s  timed_out={to4}  activity_lines={len(fetch_lines)}", flush=True)

# ─────────────────────────────────────────────
# STEP 5: Final report (≤200 words)
# ─────────────────────────────────────────────
img_ok   = all(lib in out3 for lib in ["libEGL.so.1", "libgbm.so.1", "libGLESv2.so.2"])
rust_ok  = rc_ver == 0 and "cargo" in out_ver
apt_ok   = rc2 == 0
fetch_ok = rc4 == 0 and not to4

print("\n" + "="*60, flush=True)
print("FINAL REPORT", flush=True)
print("="*60, flush=True)
print(f"Rust:          {'already installed' if already_present else 'freshly installed'}", flush=True)
print(f"Versions:      {out_ver.strip()}", flush=True)
print(f"apt:           rc={rc2}  elapsed={elapsed2:.0f}s  timeout={to2}", flush=True)
print(f"apt summary:   {' | '.join(newly_installed) or 'none'}", flush=True)
print(f"pkg-config:    {out3.strip()}", flush=True)
print(f"IMG EGL libs:  {'PRESENT' if img_ok else 'MISSING'}", flush=True)
print(f"cargo fetch:   rc={rc4}  elapsed={fetch_elapsed:.0f}s  timeout={to4}  lines={len(fetch_lines)}", flush=True)

reasons = []
if not rust_ok:   reasons.append("rust not installed")
if not apt_ok:    reasons.append(f"apt failed rc={rc2}")
if not img_ok:    reasons.append("IMG EGL/GBM/GLES libs missing")
if not fetch_ok:  reasons.append("cargo fetch failed or timed out")

if not reasons:
    print("\nready: yes", flush=True)
else:
    print(f"\nready: no ({', '.join(reasons)})", flush=True)

client.close()
