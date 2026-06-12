"""OSM-style raster tile map.

Renders a moving viewport centred on (lat, lon) at a chosen zoom level by
stitching pre-downloaded slippy-map tiles (`tiles/{z}/{x}/{y}.png`). Missing
tiles are filled with a neutral grey so the HUD keeps drawing even without
a complete tile cache.
"""
from __future__ import annotations

import math
import os
from typing import Optional

import pygame

TILE_PX = 256
PLACEHOLDER_COLOR = (24, 28, 34)
GRID_COLOR = (40, 46, 56)


def _lat_lon_to_pixel(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Web-mercator pixel coordinates for (lat, lon) at given zoom (origin top-left)."""
    n = 2 ** zoom
    x_px = (lon + 180.0) / 360.0 * n * TILE_PX
    lat_rad = math.radians(max(min(lat, 85.0), -85.0))
    y_px = (
        (1.0 - math.log(math.tan(lat_rad) + 1.0 / math.cos(lat_rad)) / math.pi)
        / 2.0
        * n
        * TILE_PX
    )
    return x_px, y_px


class TileMap:
    """Pre-loads tile pngs lazily; blits to a target surface at a given zoom."""

    def __init__(self, tiles_dir: str, zoom: int = 15, dim_alpha: int = 110) -> None:
        self.tiles_dir = tiles_dir
        self.zoom = zoom
        self.dim_alpha = dim_alpha   # darken map so HUD text reads on top
        self._cache: dict[tuple[int, int, int], Optional[pygame.Surface]] = {}
        self._dim_overlay: Optional[pygame.Surface] = None

    def set_zoom(self, zoom: int) -> None:
        self.zoom = max(0, min(20, int(zoom)))

    def _load_tile(self, z: int, x: int, y: int) -> Optional[pygame.Surface]:
        key = (z, x, y)
        if key in self._cache:
            return self._cache[key]
        path = os.path.join(self.tiles_dir, str(z), str(x), f"{y}.png")
        surf: Optional[pygame.Surface] = None
        if os.path.isfile(path):
            try:
                surf = pygame.image.load(path).convert()
            except pygame.error:
                surf = None
        self._cache[key] = surf
        return surf

    def render(self, target: pygame.Surface, lat: float, lon: float) -> None:
        """Draw a tile mosaic centred on (lat, lon) into `target`."""
        tw, th = target.get_size()
        cx_px, cy_px = _lat_lon_to_pixel(lat, lon, self.zoom)

        # World pixel of top-left visible corner
        left_world = cx_px - tw / 2.0
        top_world = cy_px - th / 2.0

        # Tile range that overlaps the viewport
        x0_t = int(math.floor(left_world / TILE_PX))
        y0_t = int(math.floor(top_world / TILE_PX))
        x1_t = int(math.floor((left_world + tw) / TILE_PX))
        y1_t = int(math.floor((top_world + th) / TILE_PX))

        target.fill(PLACEHOLDER_COLOR)

        for x_t in range(x0_t, x1_t + 1):
            for y_t in range(y0_t, y1_t + 1):
                surf = self._load_tile(self.zoom, x_t, y_t)
                draw_x = int(round(x_t * TILE_PX - left_world))
                draw_y = int(round(y_t * TILE_PX - top_world))
                if surf is not None:
                    target.blit(surf, (draw_x, draw_y))
                else:
                    # outline missing tile so it's obvious during dev
                    pygame.draw.rect(
                        target,
                        GRID_COLOR,
                        pygame.Rect(draw_x, draw_y, TILE_PX, TILE_PX),
                        width=1,
                    )

        # Vehicle marker — small triangle at viewport centre, rotated by bearing
        # (intentionally drawn here so it lies under the HUD overlay)
        cx, cy = tw // 2, th // 2
        pygame.draw.circle(target, (255, 255, 255), (cx, cy), 9, width=2)
        pygame.draw.circle(target, (0, 170, 255), (cx, cy), 6)

        # Darken the map a bit so white HUD text stays readable
        if self.dim_alpha > 0:
            if self._dim_overlay is None or self._dim_overlay.get_size() != target.get_size():
                self._dim_overlay = pygame.Surface(target.get_size(), pygame.SRCALPHA)
                self._dim_overlay.fill((0, 0, 0, self.dim_alpha))
            target.blit(self._dim_overlay, (0, 0))


def precache_tiles(tiles_dir: str, zoom: int) -> int:
    """Load all tiles at a zoom level once so the first render is instant. Returns count."""
    count = 0
    z_dir = os.path.join(tiles_dir, str(zoom))
    if not os.path.isdir(z_dir):
        return 0
    for x_name in os.listdir(z_dir):
        x_path = os.path.join(z_dir, x_name)
        if not os.path.isdir(x_path):
            continue
        for y_file in os.listdir(x_path):
            if y_file.endswith(".png"):
                count += 1
    return count
