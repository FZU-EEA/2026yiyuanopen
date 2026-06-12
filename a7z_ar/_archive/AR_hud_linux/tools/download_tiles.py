"""Download OSM tiles for the Jinjiang area (mirrors AR_hud/HUD/XRHUD/tools).

Run from the project root:

    python tools/download_tiles.py

Output: `tiles/{z}/{x}/{y}.png` slippy-map layout consumed by `tile_map.py`.

Bounds and zoom range are picked to match the demo route (福大科教园↔围头湾↔
塘东村, ~10×8 km). OSM tile-usage policy permits low-volume non-commercial
downloads; please cache locally and avoid re-running needlessly.
"""
from __future__ import annotations

import math
import os
import sys
import time
import urllib.request
import zipfile

# Region — slightly padded around the demo route
NORTH = 24.56
SOUTH = 24.44
WEST = 118.58
EAST = 118.70

MIN_ZOOM = 12
MAX_ZOOM = 16

TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "AR-HUD-Linux-TileDownloader/0.1 (+https://example.invalid)"

OUTPUT_DIR = os.environ.get("AR_HUD_TILES_DIR", "tiles")
ZIP_PATH = os.environ.get("AR_HUD_TILES_ZIP", "jinjiang_tiles.zip")


def lat_lon_to_tile(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    n = 2 ** zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def download_tiles() -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    total = 0
    downloaded = 0
    skipped = 0

    # Pre-compute total for progress
    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        x_min, _ = lat_lon_to_tile(NORTH, WEST, z)
        x_max, _ = lat_lon_to_tile(NORTH, EAST, z)
        _, y_min = lat_lon_to_tile(NORTH, WEST, z)
        _, y_max = lat_lon_to_tile(SOUTH, WEST, z)
        total += (x_max - x_min + 1) * (y_max - y_min + 1)

    print(f"Region: N{NORTH} S{SOUTH} W{WEST} E{EAST}")
    print(f"Zoom levels: {MIN_ZOOM}-{MAX_ZOOM}")
    print(f"Estimated tiles: {total}")
    print()

    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        x_min, _ = lat_lon_to_tile(NORTH, WEST, z)
        x_max, _ = lat_lon_to_tile(NORTH, EAST, z)
        _, y_min = lat_lon_to_tile(NORTH, WEST, z)
        _, y_max = lat_lon_to_tile(SOUTH, WEST, z)

        zoom_dir = os.path.join(OUTPUT_DIR, str(z))
        os.makedirs(zoom_dir, exist_ok=True)

        for x in range(x_min, x_max + 1):
            x_dir = os.path.join(zoom_dir, str(x))
            os.makedirs(x_dir, exist_ok=True)

            for y in range(y_min, y_max + 1):
                tile_path = os.path.join(x_dir, f"{y}.png")
                if os.path.exists(tile_path):
                    skipped += 1
                    continue
                url = TILE_URL.format(z=z, x=x, y=y)
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req, timeout=20) as resp, open(tile_path, "wb") as f:
                        f.write(resp.read())
                    downloaded += 1
                    print(f"\r[{downloaded + skipped}/{total}] z={z} x={x} y={y}",
                          end="", flush=True)
                    time.sleep(0.5)  # OSM rate limit: <2 req/s/IP
                except Exception as e:
                    print(f"\nfail z={z} x={x} y={y}: {e}", file=sys.stderr)

    print(f"\n\nDone. downloaded={downloaded} skipped={skipped} total={total}")

    print(f"Packing {ZIP_PATH}...")
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(OUTPUT_DIR):
            for fname in files:
                fpath = os.path.join(root, fname)
                arcname = os.path.relpath(fpath, OUTPUT_DIR)
                zf.write(fpath, arcname)
    print(f"Packed: {ZIP_PATH}")


if __name__ == "__main__":
    download_tiles()
