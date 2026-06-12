"""Pick a long contiguous road from jinjing.mbtiles for the GPS sim.

Reads zoom-15 transportation features inside the Jinjing bbox, decodes their
MVT geometry, scores by length and centrality, and emits a Rust WAYPOINTS
literal that walks the rider down a real Jinjing road.

Usage:
  python pick_jinjing_route.py
"""
from __future__ import annotations
import gzip
import math
import sqlite3
import zlib
from pathlib import Path

import mapbox_vector_tile  # type: ignore

MBTILES = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\jinjing.mbtiles")
# Match Android XRHUD bbox.
NORTH, SOUTH, WEST, EAST = 24.56, 24.44, 118.58, 118.70
CENTER_LAT, CENTER_LON = (NORTH + SOUTH) / 2, (WEST + EAST) / 2
ZOOM = 14  # density-rich without too many tiles


def tile_xy(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n)
    return x, y


def tile_bbox(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    n = 1 << z
    lon_min = x / n * 360.0 - 180.0
    lon_max = (x + 1) / n * 360.0 - 180.0
    lat_max = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    lat_min = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n))))
    return lon_min, lat_min, lon_max, lat_max


def decompress(buf: bytes) -> bytes:
    if buf[:2] == b"\x1f\x8b":
        return gzip.decompress(buf)
    if buf[:1] == b"\x78":
        return zlib.decompress(buf)
    return buf


def length_m(pts: list[tuple[float, float]]) -> float:
    out = 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        dlat = math.radians(b[0] - a[0])
        dlon = math.radians(b[1] - a[1])
        clat = math.cos(math.radians(a[0]))
        out += math.hypot(dlat * 6_371_000, dlon * 6_371_000 * clat)
    return out


def feature_to_latlon(feature, bbox, extent):
    lon_min, lat_min, lon_max, lat_max = bbox
    geom = feature["geometry"]
    coords_groups: list[list[tuple[float, float]]] = []

    def conv(pts):
        return [
            (
                lat_min + (py / extent) * (lat_max - lat_min),
                lon_min + (px / extent) * (lon_max - lon_min),
            )
            for px, py in pts
        ]

    t = geom["type"]
    coords = geom["coordinates"]
    if t == "LineString":
        coords_groups.append(conv(coords))
    elif t == "MultiLineString":
        for ls in coords:
            coords_groups.append(conv(ls))
    return coords_groups


def main():
    conn = sqlite3.connect(MBTILES)
    cur = conn.cursor()

    n = 1 << ZOOM
    x_min, _ = tile_xy(NORTH, WEST, ZOOM)
    x_max, _ = tile_xy(NORTH, EAST, ZOOM)
    _, y_min = tile_xy(NORTH, WEST, ZOOM)
    _, y_max = tile_xy(SOUTH, WEST, ZOOM)

    cands: list[tuple[float, list[tuple[float, float]], str]] = []
    for tx in range(x_min, x_max + 1):
        for ty_xyz in range(y_min, y_max + 1):
            ty_tms = n - 1 - ty_xyz
            row = cur.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                (ZOOM, tx, ty_tms),
            ).fetchone()
            if not row:
                continue
            raw = decompress(row[0])
            decoded = mapbox_vector_tile.decode(raw)
            trans = decoded.get("transportation")
            if not trans:
                continue
            extent = trans.get("extent", 4096)
            bbox = tile_bbox(ZOOM, tx, ty_xyz)
            for f in trans["features"]:
                cls = f.get("properties", {}).get("class", "")
                if cls in ("rail", "transit", "ferry", "aerialway"):
                    continue
                for pts in feature_to_latlon(f, bbox, extent):
                    if len(pts) < 4:
                        continue
                    L = length_m(pts)
                    if L < 200:
                        continue
                    cands.append((L, pts, cls))

    # Score: prefer long (300-1500m) major-class roads near map center
    def score(item):
        L, pts, cls = item
        mid = pts[len(pts) // 2]
        d = math.hypot(mid[0] - CENTER_LAT, mid[1] - CENTER_LON) * 111000
        cls_w = {"motorway": 3.0, "trunk": 2.5, "primary": 2.0, "secondary": 1.7,
                 "tertiary": 1.4, "residential": 1.0, "service": 0.7,
                 "unclassified": 1.1, "track": 0.5}.get(cls, 1.0)
        len_w = 1.0 if L < 1500 else 1500 / L
        return cls_w * len_w * (1.0 / (1.0 + d / 1500))

    cands.sort(key=score, reverse=True)
    print(f"loaded {len(cands)} candidate road segments at zoom {ZOOM}")
    for L, pts, cls in cands[:8]:
        mid = pts[len(pts) // 2]
        print(f"  cls={cls:12s} L={L:>6.0f}m pts={len(pts):3d} mid=({mid[0]:.4f},{mid[1]:.4f})")

    if not cands:
        raise SystemExit("no usable road found; bbox empty?")

    L, pts, cls = cands[0]
    print(f"\npicked cls={cls} length={L:.0f}m pts={len(pts)}")

    # Downsample to ~12 waypoints
    if len(pts) > 12:
        step = max(1, len(pts) // 10)
        pts = pts[::step] + [pts[-1]]
    print("\n--- WAYPOINTS for src/gps_sim.rs ---")
    print("const WAYPOINTS: &[(f64, f64)] = &[")
    for lat, lon in pts:
        print(f"    ({lat:.4f}, {lon:.4f}),")
    # close loop
    print(f"    ({pts[0][0]:.4f}, {pts[0][1]:.4f}),")
    print("];")


if __name__ == "__main__":
    main()
