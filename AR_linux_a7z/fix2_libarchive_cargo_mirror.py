"""
Fix 1: libarchive13 from bullseye main (not security which has a 404).
Fix 2: Configure cargo to use rsproxy.cn sparse mirror (avoids index.crates.io SSL issues).
Fix 2b fallback: Try sjtu mirror if rsproxy fails.
Then re-run cargo fetch.
"""

import paramiko
import time
import urllib.request

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=15)
print(f"[CONNECTED] {HOST}", flush=True)


def run_cmd(label, cmd, timeout=180):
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


# ── FIX 1: libarchive13 from bullseye main ────────────────────────────────────
# debian-security has 404 for this package; bullseye main has 3.4.3-2
# Use -t bullseye to pin to main, and also apt --fix-broken
rc_fix1, out_fix1, _, _ = run_cmd(
    "Fix1 – apt-get -t bullseye libarchive13 + fix-broken",
    "echo radxa | sudo -S bash -c '"
    "DEBIAN_FRONTEND=noninteractive apt-get install -y -t bullseye libarchive13 2>&1 || "
    "DEBIAN_FRONTEND=noninteractive apt-get install -y --fix-broken 2>&1'",
    timeout=120,
)

# Reconfigure cmake now that libarchive13 is present
rc_dpkg, out_dpkg, _, _ = run_cmd(
    "Fix1b – dpkg --configure cmake",
    "echo radxa | sudo -S dpkg --configure cmake 2>&1",
    timeout=30,
)

rc_cmake, out_cmake, _, _ = run_cmd(
    "cmake version",
    "cmake --version 2>&1 | head -1",
    timeout=10,
)

# ── FIX 2: Test connectivity to mirrors ───────────────────────────────────────
# Test which mirrors the board can actually reach (no TLS hang)
for mirror_url in [
    "https://rsproxy.cn",           # ByteDance proxy
    "https://mirrors.tuna.tsinghua.edu.cn",  # Tsinghua
    "https://mirrors.ustc.edu.cn",  # USTC
]:
    rc_t, out_t, elapsed_t, to_t = run_cmd(
        f"Test mirror: {mirror_url}",
        f"curl -sSf --max-time 10 --head {mirror_url} 2>&1 | head -5",
        timeout=20,
    )
    print(f"  -> reachable={rc_t==0} elapsed={elapsed_t:.1f}s", flush=True)

# Also test raw crates.io
rc_cio, out_cio, elapsed_cio, _ = run_cmd(
    "Test crates.io direct",
    "curl -sSf --max-time 10 --head https://index.crates.io 2>&1 | head -5",
    timeout=20,
)
print(f"  -> crates.io reachable={rc_cio==0} elapsed={elapsed_cio:.1f}s", flush=True)

# ── FIX 2b: Write Cargo config with rsproxy mirror ────────────────────────────
CARGO_CONFIG = """\
[source.crates-io]
replace-with = "rsproxy-sparse"

[source.rsproxy]
registry = "https://rsproxy.cn/crates.io-index"

[source.rsproxy-sparse]
registry = "sparse+https://rsproxy.cn/index/"

[registries.rsproxy]
index = "https://rsproxy.cn/crates.io-index"

[net]
retry = 5
git-fetch-with-cli = false

[http]
check-revoke = false
"""

CARGO_CONFIG_TUNA = """\
[source.crates-io]
replace-with = "tuna"

[source.tuna]
registry = "sparse+https://mirrors.tuna.tsinghua.edu.cn/crates.io-index/"

[net]
retry = 5

[http]
check-revoke = false
"""

# Write rsproxy config first
sftp = client.open_sftp()
try:
    sftp.mkdir("/home/radxa/.cargo")
except OSError:
    pass
with sftp.file("/home/radxa/.cargo/config.toml", "w") as f:
    f.write(CARGO_CONFIG)
print("[SFTP] Wrote ~/.cargo/config.toml (rsproxy mirror)", flush=True)
sftp.close()

# Verify config written
rc_cfg, out_cfg, _, _ = run_cmd(
    "Verify cargo config",
    "cat /home/radxa/.cargo/config.toml",
    timeout=10,
)

# ── FIX 2c: cargo fetch with mirror ──────────────────────────────────────────
t0_fetch = time.time()
rc4, out4, elapsed4, to4 = run_cmd(
    "cargo fetch (rsproxy mirror)",
    "bash -lc 'source $HOME/.cargo/env 2>/dev/null; cd /tmp/cargo-warm && cargo fetch 2>&1'",
    timeout=840,
)
fetch_elapsed = time.time() - t0_fetch
fetch_lines = [l for l in out4.splitlines()
               if any(k in l for k in ("Downloading", "Downloaded", "Fetching", "Updating", "Locking", "Blocking", "crate"))]

# If rsproxy failed, try tuna
if rc4 != 0:
    print("\n[INFO] rsproxy failed — trying Tsinghua mirror", flush=True)
    sftp2 = client.open_sftp()
    with sftp2.file("/home/radxa/.cargo/config.toml", "w") as f:
        f.write(CARGO_CONFIG_TUNA)
    sftp2.close()
    print("[SFTP] Wrote ~/.cargo/config.toml (tuna mirror)", flush=True)

    t0_fetch2 = time.time()
    rc4, out4, elapsed4, to4 = run_cmd(
        "cargo fetch (tuna mirror)",
        "bash -lc 'source $HOME/.cargo/env 2>/dev/null; cd /tmp/cargo-warm && cargo fetch 2>&1'",
        timeout=840,
    )
    fetch_elapsed = time.time() - t0_fetch2
    fetch_lines = [l for l in out4.splitlines()
                   if any(k in l for k in ("Downloading", "Downloaded", "Fetching", "Updating", "Locking", "Blocking", "crate"))]

# ── FINAL REPORT ─────────────────────────────────────────────────────────────
cmake_ok = rc_cmake == 0 and "cmake version" in out_cmake.lower()
fetch_ok = rc4 == 0 and not to4

print("\n" + "="*60, flush=True)
print("FINAL REPORT", flush=True)
print("="*60, flush=True)
print(f"libarchive13 fix:  rc={rc_fix1}", flush=True)
print(f"cmake:             {out_cmake.strip()} (ok={cmake_ok})", flush=True)
print(f"cargo fetch:       rc={rc4} elapsed={fetch_elapsed:.0f}s timeout={to4} activity_lines={len(fetch_lines)}", flush=True)
print(f"cargo fetch tail:\n{out4[-600:]}", flush=True)

reasons = []
if not cmake_ok:  reasons.append(f"cmake broken (libarchive13 still missing)")
if not fetch_ok:  reasons.append(f"cargo fetch failed rc={rc4}")

if not reasons:
    print("\nready: yes", flush=True)
else:
    print(f"\nready: no ({', '.join(reasons)})", flush=True)

client.close()
