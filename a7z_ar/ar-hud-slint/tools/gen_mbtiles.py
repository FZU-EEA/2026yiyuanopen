#!/usr/bin/env python3
"""
从 assets/map/xiamen_zhongshan.json 生成最小 mbtiles 文件。

JSON 格式（现有 roads.json 风格）：
  { "bbox": [lat_min, lon_min, lat_max, lon_max],
    "roads":       [[[lat,lon], ...], ...],
    "water_edges": [[[lat,lon], ...], ...],
    "route":       [[lat,lon], ...] }

输出：assets/map/xiamen.mbtiles
  - MBTiles 1.3（SQLite）
  - 选 Z14 瓦片：覆盖 bbox 内所有 tile
  - 每块 tile 手工编码 MVT protobuf（gzip 压缩），包含：
      layer "transportation"  ← roads
      layer "water"           ← water_edges
      layer "route"           ← route
  - tile_column / tile_row 按 TMS 坐标（y 翻转）
"""

import json
import math
import sqlite3
import struct
import zlib
import os

# ─── 工具函数 ──────────────────────────────────────────────────────────────

def lon_lat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n)
    x = max(0, min(n - 1, x))
    y = max(0, min(n - 1, y))
    return x, y

def tile_bbox(z, x, y_xyz):
    """返回 tile 的 (lon_min, lat_min, lon_max, lat_max)。y_xyz 是 XYZ 坐标。"""
    n = 2 ** z
    lon_min = x / n * 360.0 - 180.0
    lon_max = (x + 1) / n * 360.0 - 180.0
    lat_max = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y_xyz / n))))
    lat_min = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y_xyz + 1) / n))))
    return lon_min, lat_min, lon_max, lat_max

def latlon_to_mvt(lat, lon, bbox, extent=4096):
    """(lat, lon) → MVT 本地整数坐标 (0..extent)。"""
    lon_min, lat_min, lon_max, lat_max = bbox
    if lon_max == lon_min or lat_max == lat_min:
        return 0, 0
    x = int((lon - lon_min) / (lon_max - lon_min) * extent)
    y = int((lat_max - lat) / (lat_max - lat_min) * extent)
    x = max(0, min(extent - 1, x))
    y = max(0, min(extent - 1, y))
    return x, y

# ─── MVT protobuf 手工编码 ────────────────────────────────────────────────
# 格式参考 https://github.com/mapbox/vector-tile-spec/blob/master/2.1/vector_tile.proto
# 只编码 LINESTRING feature，没有属性（keys/values 留空）。

def zigzag(n):
    return (n << 1) ^ (n >> 31)

def varint(n):
    out = []
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)

def encode_field(field_num, wire_type, data):
    """data: bytes（wire_type=2）或 int（wire_type=0）"""
    tag = (field_num << 3) | wire_type
    if wire_type == 0:
        return varint(tag) + varint(data)
    elif wire_type == 2:
        return varint(tag) + varint(len(data)) + data
    raise ValueError(f"unsupported wire_type {wire_type}")

def encode_linestring_geometry(points_xy):
    """
    points_xy: [(x, y), ...] MVT 本地坐标列表，表示一组线段（polyline）
    返回 geometry 编码 bytes（已含 MoveTo + LineTo 命令）
    """
    if len(points_xy) < 2:
        return b""
    out = b""
    cx, cy = 0, 0
    # command integer = (count << 3) | command_id
    # MoveTo: command_id=1, count=1  → (1<<3)|1 = 9
    out += varint((1 << 3) | 1)
    dx = points_xy[0][0] - cx
    dy = points_xy[0][1] - cy
    out += varint(zigzag(dx))
    out += varint(zigzag(dy))
    cx, cy = points_xy[0]
    # LineTo: command_id=2, count=N-1  → ((N-1)<<3)|2
    n_lineto = len(points_xy) - 1
    out += varint((n_lineto << 3) | 2)
    for (x, y) in points_xy[1:]:
        dx = x - cx
        dy = y - cy
        out += varint(zigzag(dx))
        out += varint(zigzag(dy))
        cx, cy = x, y
    return out

def encode_multi_linestring_geometry(polylines_xy):
    """
    多条 polyline → 一个 feature 的 geometry（多个 MoveTo + LineTo 块）
    每条 polyline 单独 MoveTo。
    """
    if not polylines_xy:
        return b""
    out = b""
    cx, cy = 0, 0
    for pts in polylines_xy:
        if len(pts) < 2:
            continue
        # MoveTo (command_id=1, count=1)
        out += varint((1 << 3) | 1)
        dx = pts[0][0] - cx
        dy = pts[0][1] - cy
        out += varint(zigzag(dx))
        out += varint(zigzag(dy))
        cx, cy = pts[0]
        # LineTo: command_id=2, count=N-1  → ((N-1)<<3)|2
        n_lineto = len(pts) - 1
        out += varint((n_lineto << 3) | 2)
        for (x, y) in pts[1:]:
            dx = x - cx
            dy = y - cy
            out += varint(zigzag(dx))
            out += varint(zigzag(dy))
            cx, cy = x, y
    return out

def encode_feature(geometry_bytes, geom_type_int):
    """
    geom_type: 1=Point 2=LineString 3=Polygon
    field 3 = type (varint), field 4 = geometry (bytes)
    """
    f = b""
    f += encode_field(3, 0, geom_type_int)   # type
    f += encode_field(4, 2, geometry_bytes)   # geometry
    return f

def encode_layer(name: str, features_bytes: list, extent=4096):
    """
    layer: field 15=version(2), field 1=name, field 5=extent, field 2=feature...
    """
    layer = b""
    layer += encode_field(15, 0, 2)                         # version=2
    layer += encode_field(1, 2, name.encode())              # name
    layer += encode_field(5, 0, extent)                     # extent
    for fb in features_bytes:
        layer += encode_field(2, 2, fb)                     # feature
    return layer

def encode_tile(layers_bytes: list):
    """tile: field 3=layer..."""
    tile = b""
    for lb in layers_bytes:
        tile += encode_field(3, 2, lb)
    return tile

def gzip_compress(data: bytes) -> bytes:
    return zlib.compress(data, level=6)

# ─── 主逻辑 ──────────────────────────────────────────────────────────────

def build_mbtiles(json_path: str, out_path: str, zoom: int = 14):
    print(f"读取 {json_path} ...")
    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)

    roads = data.get("roads", [])
    water = data.get("water_edges", [])
    route = data.get("route", [])
    bbox_raw = data.get("bbox", [])

    print(f"  roads={len(roads)} water={len(water)} route={len(route)}")

    if bbox_raw:
        lat_min, lon_min, lat_max, lon_max = bbox_raw
    else:
        all_pts = [pt for way in roads for pt in way]
        lats = [p[0] for p in all_pts]
        lons = [p[1] for p in all_pts]
        lat_min, lat_max = min(lats), max(lats)
        lon_min, lon_max = min(lons), max(lons)

    # 算覆盖的 tile 范围
    x0, y0 = lon_lat_to_tile(lon_min, lat_max, zoom)  # 左上（lat_max → y最小）
    x1, y1 = lon_lat_to_tile(lon_max, lat_min, zoom)  # 右下
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    print(f"  Z{zoom} tile 范围: x=[{x0},{x1}] y_xyz=[{y0},{y1}]  共 {(x1-x0+1)*(y1-y0+1)} 块")

    if os.path.exists(out_path):
        os.remove(out_path)
    conn = sqlite3.connect(out_path)
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE metadata (name TEXT, value TEXT);
        CREATE TABLE tiles (
            zoom_level  INTEGER,
            tile_column INTEGER,
            tile_row    INTEGER,
            tile_data   BLOB,
            PRIMARY KEY (zoom_level, tile_column, tile_row)
        );
    """)
    # metadata
    meta = [
        ("name", "xiamen-ar-hud"),
        ("format", "pbf"),
        ("minzoom", str(zoom)),
        ("maxzoom", str(zoom)),
        ("bounds", f"{lon_min},{lat_min},{lon_max},{lat_max}"),
        ("center", f"{(lon_min+lon_max)/2},{(lat_min+lat_max)/2},{zoom}"),
        ("type", "overlay"),
        ("description", "Xiamen road network for AR-HUD"),
    ]
    c.executemany("INSERT INTO metadata VALUES (?,?)", meta)

    n_written = 0
    for tx in range(x0, x1 + 1):
        for ty_xyz in range(y0, y1 + 1):
            bbox = tile_bbox(zoom, tx, ty_xyz)

            # ── transportation layer（roads）──
            road_features = []
            for way in roads:
                pts = [(latlon_to_mvt(p[0], p[1], bbox)) for p in way]
                pts = [p for p in pts if 0 <= p[0] < 4096 and 0 <= p[1] < 4096]
                if len(pts) < 2:
                    continue
                geom = encode_linestring_geometry(pts)
                if geom:
                    road_features.append(encode_feature(geom, 2))

            # ── water layer ──
            water_features = []
            for way in water:
                pts = [(latlon_to_mvt(p[0], p[1], bbox)) for p in way]
                pts = [p for p in pts if 0 <= p[0] < 4096 and 0 <= p[1] < 4096]
                if len(pts) < 2:
                    continue
                geom = encode_linestring_geometry(pts)
                if geom:
                    water_features.append(encode_feature(geom, 2))

            # ── route layer ──
            route_features = []
            if route:
                pts = [(latlon_to_mvt(p[0], p[1], bbox)) for p in route]
                pts = [p for p in pts if 0 <= p[0] < 4096 and 0 <= p[1] < 4096]
                if len(pts) >= 2:
                    geom = encode_linestring_geometry(pts)
                    if geom:
                        route_features.append(encode_feature(geom, 2))

            # 如果这块 tile 完全没数据就跳过
            if not road_features and not water_features and not route_features:
                continue

            # 组装 tile
            layers = []
            if road_features:
                layers.append(encode_layer("transportation", road_features))
            if water_features:
                layers.append(encode_layer("water", water_features))
            if route_features:
                layers.append(encode_layer("route", route_features))

            tile_bytes = encode_tile(layers)
            tile_gz = gzip_compress(tile_bytes)

            # MBTiles TMS: y = (2^z - 1) - y_xyz
            ty_tms = (2 ** zoom - 1) - ty_xyz
            c.execute(
                "INSERT OR REPLACE INTO tiles VALUES (?,?,?,?)",
                (zoom, tx, ty_tms, sqlite3.Binary(tile_gz))
            )
            n_written += 1

    conn.commit()
    conn.close()
    size_kb = os.path.getsize(out_path) / 1024
    print(f"写入 {n_written} 个 tile → {out_path}  ({size_kb:.1f} KB)")

if __name__ == "__main__":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    json_path = os.path.join(project_root, "assets", "map", "xiamen_zhongshan.json")
    out_path = os.path.join(project_root, "assets", "map", "xiamen.mbtiles")
    build_mbtiles(json_path, out_path, zoom=14)
