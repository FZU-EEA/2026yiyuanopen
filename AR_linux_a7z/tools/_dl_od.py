"""Resume-capable download via local SOCKS5 (sing-box on :11080)."""
import requests, urllib3, hashlib, os, time, sys
urllib3.disable_warnings()

P = {"http": "socks5h://127.0.0.1:11080", "https": "socks5h://127.0.0.1:11080"}
BASE = "https://github.com/nexu-io/open-design/releases/download/open-design-v0.8.0"
NAME = "open-design-0.8.0-win-x64-setup.exe"
OUT  = rf"E:\Downloads\{NAME}"
SHA_URL = f"{BASE}/{NAME}.sha256"
EXE_URL = f"{BASE}/{NAME}"

os.makedirs(os.path.dirname(OUT), exist_ok=True)

sha_expected = requests.get(SHA_URL, proxies=P, timeout=30).text.strip().split()[0]
print(f"[sha] expected: {sha_expected}", flush=True)

# probe total size
h = requests.head(EXE_URL, proxies=P, timeout=30, allow_redirects=True)
total = int(h.headers.get("content-length", 0))
print(f"[size] {total/1e6:.1f} MB total", flush=True)

MAX_TRIES = 30
t0 = time.time()
for attempt in range(1, MAX_TRIES + 1):
    have = os.path.getsize(OUT) if os.path.exists(OUT) else 0
    if have >= total:
        break
    print(f"[try {attempt}] resume from {have/1e6:.1f}/{total/1e6:.1f} MB", flush=True)
    headers = {"Range": f"bytes={have}-"}
    try:
        with requests.get(EXE_URL, proxies=P, headers=headers, stream=True,
                          timeout=(30, 120)) as r:
            if r.status_code not in (200, 206):
                print(f"  HTTP {r.status_code}, retry"); time.sleep(2); continue
            last = time.time()
            with open(OUT, "ab") as f:
                for ch in r.iter_content(256 * 1024):
                    if not ch:
                        continue
                    f.write(ch); have += len(ch)
                    now = time.time()
                    if now - last > 3:
                        rate = (have - (have - len(ch))) / (now - last) / 1e6
                        elapsed = now - t0
                        avg = have / elapsed / 1e6
                        print(f"  {have/1e6:7.1f}/{total/1e6:.1f} MB  {have*100/total:5.1f}%  avg={avg:.2f} MB/s  elapsed={elapsed:.0f}s", flush=True)
                        last = now
    except (requests.exceptions.RequestException, OSError) as e:
        print(f"  stalled: {type(e).__name__}: {str(e)[:120]}", flush=True)
        time.sleep(2)
        continue

# verify
have = os.path.getsize(OUT)
print(f"[final] {have/1e6:.1f} MB in {time.time()-t0:.0f}s", flush=True)
h = hashlib.sha256()
with open(OUT, "rb") as f:
    for ch in iter(lambda: f.read(1 << 20), b""):
        h.update(ch)
got = h.hexdigest()
print(f"[sha] got:      {got}", flush=True)
print("[+] MATCH" if got == sha_expected else "[!] MISMATCH", flush=True)
sys.exit(0 if got == sha_expected else 2)
