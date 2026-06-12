"""Pre-download OSM raster tiles (Android XRHUD parity) for Jinjing bbox,
multiple zooms, then SFTP to board /tmp/ar-hud-tiles/{z}/{x}/{y}.png.
"""
import math, time, urllib.request
from pathlib import Path
import paramiko

# ── Configuration ──────────────────────────────────────────────────────
Z_LEVELS = [14, 15, 16]
ROUTE_LAT = (24.44, 24.56)        # Jinjing/Weitou per Android XRHUD
ROUTE_LON = (118.58, 118.70)
MARGIN = 1

LOCAL_ROOT = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\tiles")
BOARD = ("192.168.3.203", "radxa", "radxa")
BOARD_ROOT = "/tmp/ar-hud-tiles"

PROXY = "http://127.0.0.1:7890"
URL_TEMPLATE = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "ar-hud-prefetch/1.0 (https://github.com/local; contact local)"


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def bbox_tiles(z):
    x0, y_top = lonlat_to_tile(ROUTE_LON[0], ROUTE_LAT[1], z)
    x1, y_bot = lonlat_to_tile(ROUTE_LON[1], ROUTE_LAT[0], z)
    return (
        min(x0, x1) - MARGIN, max(x0, x1) + MARGIN,
        min(y_top, y_bot) - MARGIN, max(y_top, y_bot) + MARGIN,
    )


# ── Download via Clash proxy ──────────────────────────────────────────
proxy_h = urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
opener = urllib.request.build_opener(proxy_h)
opener.addheaders = [("User-Agent", USER_AGENT)]

total_ok = total_skip = total_fail = 0
for Z in Z_LEVELS:
    x_min, x_max, y_min, y_max = bbox_tiles(Z)
    count = (x_max - x_min + 1) * (y_max - y_min + 1)
    print(f"\n[z={Z}] x=[{x_min}..{x_max}] y=[{y_min}..{y_max}] ({count} tiles)")

    z_root = LOCAL_ROOT / str(Z)
    ok = skip = fail = 0
    for x in range(x_min, x_max + 1):
        for y in range(y_min, y_max + 1):
            out = z_root / str(x) / f"{y}.png"
            if out.exists() and out.stat().st_size > 500:
                skip += 1
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            url = URL_TEMPLATE.format(z=Z, x=x, y=y)
            try:
                with opener.open(url, timeout=15) as r:
                    out.write_bytes(r.read())
                ok += 1
                time.sleep(0.05)
            except Exception as e:
                fail += 1
                print(f"  z={Z} {x}/{y} FAIL {e}")
    print(f"  ok={ok} skip={skip} fail={fail}")
    total_ok += ok; total_skip += skip; total_fail += fail

print(f"\n[downloaded total] ok={total_ok} skip={total_skip} fail={total_fail}")

# ── SFTP push to board ────────────────────────────────────────────────
print(f"\n[*] uploading to {BOARD[0]}:{BOARD_ROOT}/")
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(BOARD[0], username=BOARD[1], password=BOARD[2])

def run(cmd):
    _, o, e = c.exec_command(cmd)
    out = o.read().decode("utf-8", errors="replace").rstrip()
    err = e.read().decode("utf-8", errors="replace").rstrip()
    if out: print(f"  $ {cmd}\n  {out}")
    if err: print(f"  [err] {err}")

run(f"mkdir -p {BOARD_ROOT}")
sftp = c.open_sftp()
pushed = 0
def ensure(rdir):
    try: sftp.mkdir(rdir)
    except Exception: pass
for Z in Z_LEVELS:
    x_min, x_max, y_min, y_max = bbox_tiles(Z)
    ensure(f"{BOARD_ROOT}/{Z}")
    for x in range(x_min, x_max + 1):
        ensure(f"{BOARD_ROOT}/{Z}/{x}")
        for y in range(y_min, y_max + 1):
            local = LOCAL_ROOT / str(Z) / str(x) / f"{y}.png"
            if not local.exists() or local.stat().st_size < 500:
                continue
            sftp.put(str(local), f"{BOARD_ROOT}/{Z}/{x}/{y}.png")
            pushed += 1
sftp.close()
print(f"[uploaded] {pushed} tiles")
run(f"find {BOARD_ROOT} -name '*.png' | wc -l")
run("echo radxa | sudo -S systemctl restart ar-hud 2>&1 | head -3")
c.close()
print("[done]")
