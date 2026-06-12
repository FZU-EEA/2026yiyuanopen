"""ar-hud-linux — main entrypoint.

Composes:
  • TileMap   — OSM-style tile background that follows current lat/lon
  • HudView   — translucent HUD overlay (port of HudView.kt)
  • BleReceiver / DemoSource — data sources, picked via CLI flags

Run for development:
    python -m ar_hud_linux.main --demo
    python -m ar_hud_linux.main --ble
    python -m ar_hud_linux.main --demo --ble        # demo first, BLE overrides when connected
    python -m ar_hud_linux.main --windowed --size 1280x720

On the Radxa A7Z (DRM/KMS direct, no X11/Wayland):
    SDL_VIDEODRIVER=kmsdrm python -m ar_hud_linux.main --demo --fullscreen
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

import pygame

from .ble_receiver import BleReceiver
from .demo_source import DemoSource
from .hud_data import SharedState
from .hud_view import HudView
from .tile_map import TileMap, precache_tiles


def parse_size(spec: str) -> tuple[int, int]:
    try:
        w, h = spec.lower().split("x")
        return max(320, int(w)), max(240, int(h))
    except Exception as exc:
        raise argparse.ArgumentTypeError(f"bad --size {spec!r}: expected WxH") from exc


def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="AR HUD Linux — tile map + HUD overlay")
    p.add_argument("--demo", action="store_true", help="run demo data source (no BLE needed)")
    p.add_argument("--ble", action="store_true", help="connect to XR_HUD_ESP32 over BLE")
    p.add_argument("--tiles", default=None, help="path to OSM tile cache (default: ./tiles)")
    p.add_argument("--zoom", type=int, default=15, help="initial tile zoom (12-16 has data)")
    p.add_argument("--fullscreen", action="store_true", help="exclusive fullscreen")
    p.add_argument("--windowed", action="store_true", help="force windowed mode")
    p.add_argument("--size", type=parse_size, default=(1920, 1080),
                   help="window size WxH (windowed only, default 1920x1080)")
    p.add_argument("--fps", type=int, default=30, help="frame cap (default 30)")
    p.add_argument("--no-cursor", action="store_true", help="hide mouse cursor")
    p.add_argument("--verbose", "-v", action="store_true", help="debug logging")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_argparser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Default to bundled `tiles/` next to repo root
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tiles_dir = args.tiles or os.path.join(here, "tiles")
    if not os.path.isdir(tiles_dir):
        logging.warning("tiles dir not found at %s — map background will be blank.", tiles_dir)
        logging.warning("Run `python tools/download_tiles.py` to populate it.")

    # pygame init — video must come up before mouse / cursor calls
    pygame.init()
    pygame.display.set_caption("AR HUD Linux")

    flags = 0
    if args.fullscreen and not args.windowed:
        flags |= pygame.FULLSCREEN

    requested_driver = os.environ.get("SDL_VIDEODRIVER", "")
    fallback_chain = []
    if requested_driver:
        fallback_chain.append(requested_driver)
    if "offscreen" not in fallback_chain:
        fallback_chain.append("offscreen")

    screen = None
    used_driver = None
    last_err: Exception | None = None
    for driver in fallback_chain:
        os.environ["SDL_VIDEODRIVER"] = driver
        try:
            if pygame.display.get_init():
                pygame.display.quit()
            pygame.display.init()
            target_size = args.size
            if args.fullscreen and not args.windowed:
                info = pygame.display.Info()
                if info.current_w >= 640:
                    target_size = (info.current_w, info.current_h)
            screen = pygame.display.set_mode(target_size, flags)
            used_driver = driver
            logging.info("pygame video driver: %s (%dx%d)", driver, *screen.get_size())
            break
        except pygame.error as e:
            last_err = e
            logging.warning("SDL driver %s failed: %s", driver, e)
            continue

    if screen is None:
        raise RuntimeError(f"no usable SDL video driver; last error: {last_err}")

    if used_driver == "offscreen":
        logging.warning(
            "Running OFFSCREEN — no pixels reach the display. "
            "This board's IMG BXM proprietary EGL stack isn't compatible with "
            "the SDL2 KMSDRM backend; a Slint or libdrm dumb-buffer presenter "
            "is needed for on-screen output. Service stays alive so hot-plug "
            "logic can react.")

    if args.no_cursor:
        try:
            pygame.mouse.set_visible(False)
        except pygame.error:
            pass  # kmsdrm backends without a mouse device raise here

    sw, sh = screen.get_size()
    logging.info("Display %dx%d, tiles=%s zoom=%d", sw, sh, tiles_dir, args.zoom)

    # Map + HUD — HUD is authored at the active screen size (no per-frame scaling)
    tile_map = TileMap(tiles_dir, zoom=args.zoom)
    hud = HudView(width=sw, height=sh)
    cached = precache_tiles(tiles_dir, args.zoom)
    logging.info("Tile cache at zoom %d: %d tile files", args.zoom, cached)

    map_layer = pygame.Surface((sw, sh)).convert()

    # Data sources
    state = SharedState()
    demo: DemoSource | None = None
    ble: BleReceiver | None = None
    if args.demo:
        demo = DemoSource(state)
        demo.start()
        logging.info("Demo source started")
    if args.ble:
        ble = BleReceiver(state)
        if ble.start():
            logging.info("BLE receiver started")

    if not args.demo and not args.ble:
        logging.warning("No data source — pass --demo and/or --ble.")
        state.set_connected(False, "无数据源，启动 --demo")

    clock = pygame.time.Clock()
    running = True
    try:
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_q):
                        running = False
                    elif event.key in (pygame.K_PLUS, pygame.K_EQUALS):
                        tile_map.set_zoom(tile_map.zoom + 1)
                        logging.info("zoom -> %d", tile_map.zoom)
                    elif event.key in (pygame.K_MINUS, pygame.K_UNDERSCORE):
                        tile_map.set_zoom(tile_map.zoom - 1)
                        logging.info("zoom -> %d", tile_map.zoom)

            data = state.snapshot()
            connected, status = state.connection()

            # 1) map background
            tile_map.render(map_layer, data.lat, data.lon)
            screen.blit(map_layer, (0, 0))

            # 2) HUD overlay — native canvas, no scale step
            hud_surf = hud.render(data, connected=connected, status=status)
            screen.blit(hud_surf, (0, 0))

            pygame.display.flip()
            clock.tick(args.fps)
    finally:
        if demo:
            demo.stop()
        if ble:
            ble.stop()
        pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
