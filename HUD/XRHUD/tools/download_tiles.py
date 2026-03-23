"""
下载金井镇区域的 OpenStreetMap 离线瓦片

使用方法:
  python download_tiles.py

输出:
  tiles/ 目录下的瓦片文件，按 z/x/y.png 组织
  tiles.zip 打包文件，可以放到手机 sdcard/osmdroid/ 目录

覆盖范围: 福大晋江科教园 ↔ 围头湾 ↔ 塘东村 (约 10km x 8km)
缩放级别: 12-16 (街道级别)
"""

import os
import math
import urllib.request
import time
import zipfile

# 金井镇区域边界 (稍微扩大一点)
NORTH = 24.56
SOUTH = 24.44
WEST = 118.58
EAST = 118.70

# 下载的缩放级别范围
MIN_ZOOM = 12
MAX_ZOOM = 16

# OSM 瓦片服务器
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "XRHUD-TileDownloader/1.0"

OUTPUT_DIR = "tiles"


def lat_lon_to_tile(lat, lon, zoom):
    """经纬度转瓦片坐标"""
    n = 2 ** zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def download_tiles():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    total = 0
    downloaded = 0
    skipped = 0

    # 先计算总数
    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        x_min, _ = lat_lon_to_tile(NORTH, WEST, z)
        x_max, _ = lat_lon_to_tile(NORTH, EAST, z)
        _, y_min = lat_lon_to_tile(NORTH, WEST, z)
        _, y_max = lat_lon_to_tile(SOUTH, WEST, z)
        total += (x_max - x_min + 1) * (y_max - y_min + 1)

    print(f"区域: N{NORTH} S{SOUTH} W{WEST} E{EAST}")
    print(f"缩放级别: {MIN_ZOOM}-{MAX_ZOOM}")
    print(f"预计瓦片数: {total}")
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
                    with urllib.request.urlopen(req) as resp:
                        with open(tile_path, "wb") as f:
                            f.write(resp.read())
                    downloaded += 1
                    print(f"\r[{downloaded + skipped}/{total}] z={z} x={x} y={y}", end="", flush=True)
                    # OSM 要求每秒不超过2个请求
                    time.sleep(0.5)
                except Exception as e:
                    print(f"\n下载失败: z={z} x={x} y={y} - {e}")

    print(f"\n\n完成! 下载: {downloaded}, 跳过: {skipped}, 总计: {total}")

    # 打包为 zip
    zip_path = "jinjiang_tiles.zip"
    print(f"正在打包 {zip_path} ...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(OUTPUT_DIR):
            for fname in files:
                fpath = os.path.join(root, fname)
                arcname = os.path.relpath(fpath, OUTPUT_DIR)
                zf.write(fpath, arcname)
    print(f"打包完成: {zip_path}")
    print(f"\n使用方法:")
    print(f"  adb push {zip_path} /sdcard/osmdroid/tiles.zip")
    print(f"  或者将 tiles/ 目录内容复制到手机 /sdcard/osmdroid/tiles/Mapnik/")


if __name__ == "__main__":
    download_tiles()
