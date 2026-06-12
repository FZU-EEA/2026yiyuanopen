"""Pick the same road as pick_jinjing_route.py but keep ALL points (no
downsampling) so the blue route polyline overlays the green road exactly.
Writes the dense WAYPOINTS literal in-place into src/gps_sim.rs.
"""
from __future__ import annotations
import gzip, math, re, sqlite3, zlib
from pathlib import Path

import mapbox_vector_tile  # type: ignore

MBTILES = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\jinjing.mbtiles")
GPS_RS  = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\src\gps_sim.rs")
NORTH, SOUTH, WEST, EAST = 24.56, 24.44, 118.58, 118.70
CENTER_LAT, CENTER_LON = (NORTH + SOUTH) / 2, (WEST + EAST) / 2
ZOOM = 15      # match mbtiles_map.rs runtime (maxzoom=15) for exact overlap


def tile_xy(lat, lon, z):
    n = 1 << z
    x = int((lon + 180) / 360 * n)
    lr = math.radians(lat)
    y = int((1 - math.log(math.tan(lr) + 1/math.cos(lr)) / math.pi) / 2 * n)
    return x, y


def tile_bbox(z, x, y):
    n = 1 << z
    lon_min = x / n * 360 - 180
    lon_max = (x + 1) / n * 360 - 180
    lat_max = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    lat_min = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
    return lon_min, lat_min, lon_max, lat_max


def decompress(buf):
    if buf[:2] == b"\x1f\x8b": return gzip.decompress(buf)
    if buf[:1] == b"\x78":     return zlib.decompress(buf)
    return buf


def length_m(pts):
    out = 0.0
    for i in range(len(pts)-1):
        a, b = pts[i], pts[i+1]
        dlat = math.radians(b[0]-a[0])
        dlon = math.radians(b[1]-a[1])
        clat = math.cos(math.radians(a[0]))
        out += math.hypot(dlat*6371000, dlon*6371000*clat)
    return out


def feature_to_latlon(feature, bbox, extent):
    lon_min, lat_min, lon_max, lat_max = bbox
    geom = feature["geometry"]
    def conv(pts):
        return [
            (lat_min + (py/extent)*(lat_max-lat_min),
             lon_min + (px/extent)*(lon_max-lon_min))
            for px, py in pts
        ]
    t = geom["type"]
    coords = geom["coordinates"]
    if t == "LineString":      return [conv(coords)]
    if t == "MultiLineString": return [conv(ls) for ls in coords]
    return []


conn = sqlite3.connect(MBTILES); cur = conn.cursor()
n = 1 << ZOOM
x_min, _      = tile_xy(NORTH, WEST, ZOOM)
x_max, _      = tile_xy(NORTH, EAST, ZOOM)
_, y_min      = tile_xy(NORTH, WEST, ZOOM)
_, y_max      = tile_xy(SOUTH, WEST, ZOOM)

cands = []
for tx in range(x_min, x_max+1):
    for ty in range(y_min, y_max+1):
        ty_tms = n - 1 - ty
        row = cur.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                          (ZOOM, tx, ty_tms)).fetchone()
        if not row: continue
        decoded = mapbox_vector_tile.decode(decompress(row[0]))
        trans = decoded.get("transportation")
        if not trans: continue
        extent = trans.get("extent", 4096)
        bbox = tile_bbox(ZOOM, tx, ty)
        for f in trans["features"]:
            cls = f.get("properties", {}).get("class", "")
            if cls in ("rail", "transit", "ferry", "aerialway"): continue
            for pts in feature_to_latlon(f, bbox, extent):
                if len(pts) < 4 or length_m(pts) < 200: continue
                cands.append((length_m(pts), pts, cls))

def score(item):
    L, pts, cls = item
    mid = pts[len(pts)//2]
    d = math.hypot(mid[0]-CENTER_LAT, mid[1]-CENTER_LON) * 111000
    cls_w = {"motorway":3.0,"trunk":2.5,"primary":2.0,"secondary":1.7,
             "tertiary":1.4,"residential":1.0,"service":0.7,
             "unclassified":1.1,"track":0.5}.get(cls, 1.0)
    len_w = 1.0 if L < 1500 else 1500/L
    return cls_w * len_w * (1.0/(1.0+d/1500))

cands.sort(key=score, reverse=True)
L, pts, cls = cands[0]
print(f"picked cls={cls} length={L:.0f}m pts={len(pts)} (FULL, no subsample)")

# Build dense WAYPOINTS literal (close the loop by repeating start)
lit = "pub const WAYPOINTS: &[(f64, f64)] = &[\n"
for lat, lon in pts:
    lit += f"    ({lat:.5f}, {lon:.5f}),\n"
lit += f"    ({pts[0][0]:.5f}, {pts[0][1]:.5f}),\n"
lit += "];"

text = GPS_RS.read_text(encoding="utf-8")
new = re.sub(
    r"pub const WAYPOINTS: &\[\(f64, f64\)\] = &\[[^\]]+\];",
    lit,
    text,
    count=1,
    flags=re.DOTALL,
)
GPS_RS.write_text(new, encoding="utf-8")
print(f"wrote {len(pts)} dense waypoints to {GPS_RS}")
