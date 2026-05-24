"""
Fix two issues on Cubie A7Z:
1. apt rc=100: libarchive13 404 from debian-security — fix with --fix-missing
2. cargo fetch SSL: error:0A000126 unexpected EOF — update ca-certificates, try sparse protocol
"""

import paramiko
import time

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=15)
print(f"[CONNECTED] {HOST}", flush=True)


def run_cmd(label, cmd, timeout=120):
    print(f"\n{'='*60}", flush=True)
    print(f"[STEP] {label}", flush=True)
    print(f"[CMD]  {cmd[:160]}{'...' if len(cmd)>160 else ''}", flush=True)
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


# ── FIX 1: apt --fix-missing (libarchive13 404 from debian-security is cosmetic;
#    cmake and libxkbcommon-x11-dev are what we actually need) ─────────────────
rc_fix, out_fix, _, _ = run_cmd(
    "Fix 1 – apt --fix-missing",
    "echo radxa | sudo -S env DEBIAN_FRONTEND=noninteractive apt-get install -y --fix-missing "
    "cmake libxkbcommon-x11-dev libxcb-xkb-dev",
    timeout=120,
)

# Confirm cmake present
rc_cmake, out_cmake, _, _ = run_cmd(
    "cmake version check",
    "cmake --version | head -1",
    timeout=10,
)

# ── FIX 2: Diagnose SSL ───────────────────────────────────────────────────────
# Check openssl version and ca-certificates
rc_ssl, out_ssl, _, _ = run_cmd(
    "SSL diagnosis",
    "bash -c 'openssl version; openssl s_client -connect index.crates.io:443 -brief 2>&1 | head -20'",
    timeout=30,
)

# Update ca-certificates
rc_ca, out_ca, _, _ = run_cmd(
    "Fix 2a – update ca-certificates",
    "echo radxa | sudo -S env DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates && "
    "echo radxa | sudo -S update-ca-certificates",
    timeout=60,
)

# Try cargo fetch with sparse protocol (bypasses full git index clone, uses HTTPS individually)
# Also set SSL_CERT_FILE explicitly
rc_env, out_env, _, _ = run_cmd(
    "Check SSL_CERT_FILE env",
    "bash -lc 'source $HOME/.cargo/env 2>/dev/null; "
    "echo CARGO_REGISTRIES_CRATES_IO_PROTOCOL=$(cargo config get registries.crates-io.protocol 2>/dev/null || echo unset); "
    "echo SSL_CERT_FILE=${SSL_CERT_FILE:-unset}; "
    "ls /etc/ssl/certs/ca-certificates.crt'",
    timeout=15,
)

# Set sparse protocol and retry fetch
rc4, out4, elapsed4, to4 = run_cmd(
    "Fix 2b – cargo fetch with sparse protocol",
    "bash -lc 'source $HOME/.cargo/env 2>/dev/null; "
    "export CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse; "
    "export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt; "
    "cd /tmp/cargo-warm && cargo fetch 2>&1'",
    timeout=840,
)

fetch_lines = [l for l in out4.splitlines()
               if any(k in l for k in ("Downloading", "Downloaded", "Fetching", "Updating", "Locking", "Blocking"))]

# ── FINAL REPORT ─────────────────────────────────────────────────────────────
print("\n" + "="*60, flush=True)
print("REMEDIATION REPORT", flush=True)
print("="*60, flush=True)
print(f"apt --fix-missing rc:    {rc_fix}", flush=True)
print(f"cmake:                   {out_cmake.strip()}", flush=True)
print(f"SSL diagnosis:           {out_ssl.strip()[:300]}", flush=True)
print(f"ca-certificates update:  rc={rc_ca}", flush=True)
print(f"cargo fetch (sparse):    rc={rc4}  elapsed={elapsed4:.0f}s  timeout={to4}  lines={len(fetch_lines)}", flush=True)
print(f"cargo fetch tail:\n{out4[-800:]}", flush=True)

apt_ok   = rc_fix == 0
cmake_ok = rc_cmake == 0 and "cmake" in out_cmake.lower()
fetch_ok = rc4 == 0 and not to4

reasons = []
if not apt_ok:   reasons.append(f"apt --fix-missing failed rc={rc_fix}")
if not cmake_ok: reasons.append("cmake not found")
if not fetch_ok: reasons.append(f"cargo fetch failed rc={rc4}")

if not reasons:
    print("\nready: yes", flush=True)
else:
    print(f"\nready: no ({', '.join(reasons)})", flush=True)

client.close()
