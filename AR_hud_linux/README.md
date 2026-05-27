# AR HUD Linux

Linux port of `AR_hud/HUD/XRHUD` (Android Kotlin). Replaces the rear-camera
background with an OSM tile map, keeps the same HUD overlay and ESP32 BLE
data protocol (`HR:`/`SPD:`/`TURN:`/...). Designed to run on the Radxa
Cubie A7Z's DP-1 output via SDL2 `kmsdrm`, but works on any Linux desktop or
Windows for development.

## Layout

```
ar_hud_linux/
  hud_data.py     # data model + BLE protocol parser
  theme.py        # colors + layout constants (logical 800x480 canvas)
  tile_map.py     # OSM tile loader + viewport renderer
  hud_view.py     # HUD overlay (port of HudView.kt)
  ble_receiver.py # bleak-based BLE client for XR_HUD_ESP32
  demo_source.py  # replays the ESP32 navigation script for headless dev
  main.py         # pygame mainloop, composes everything
tools/
  download_tiles.py
systemd/
  ar-hud.service
```

## Quick start (development)

```bash
python -m venv .venv && . .venv/bin/activate     # Linux/macOS
# .venv\Scripts\activate                          # Windows
pip install -r requirements.txt
python tools/download_tiles.py                   # ~1k tiles, OSM rate limit applies
python -m ar_hud_linux.main --demo --windowed --size 1280x720
```

Keys: `+` / `-` zoom, `q` / `Esc` quit.

## Deploy to Radxa Cubie A7Z

> Pre-req: the BSP DTB `altmode@0 vdo` fix must be applied — see
> `/etc/kernel/postinst.d/zz-fix-typec-dp-vdo` on the board.

```bash
# copy this directory to the board
rsync -av AR_hud_linux/ radxa@192.168.3.203:/opt/ar-hud-linux/
ssh radxa@192.168.3.203 'sudo apt-get install -y python3-pip python3-pygame && \
                         sudo pip3 install bleak && \
                         sudo install -m 644 /opt/ar-hud-linux/systemd/ar-hud.service \
                                            /etc/systemd/system/ar-hud.service && \
                         sudo systemctl daemon-reload'

# enable AR HUD instead of smart-home (they share the DRM master)
ssh radxa@192.168.3.203 'sudo systemctl disable --now smart-home && \
                         sudo systemctl enable --now ar-hud'
```

## Data sources

- **`--demo`**: replays the same navigation script as the ESP32 firmware
  (`AR_hud/HUD/XRHUD/esp32_hud_sender/main.py`), interpolating coordinates
  along the route so the tile-map viewport moves smoothly.
- **`--ble`**: scans for an advertising `XR_HUD_ESP32`, subscribes to its
  notify characteristic, parses incoming `K:V;K:V;...\n` packets.
- Both can be enabled — BLE overrides demo as soon as packets start coming
  in (newer updates simply overwrite the shared state).

## BLE protocol

```
HR:72;SPD:35;DEST:公司;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n
```

Linux-only extensions (optional, used by the tile viewport):

```
LAT:24.5005;LON:118.6400;BRG:90.0\n
```

Service: `4fafc201-1fb5-459e-8fcc-c5c9c331914b`
Characteristic: `beb5483e-36e1-4688-b7f5-ea07361b26a8`

## Tile cache

The renderer reads pre-downloaded tiles from `tiles/{z}/{x}/{y}.png` (OSM
slippy-map layout). Use the bundled downloader once to seed the cache; it
respects OSM's <2 req/s rate limit. Missing tiles are drawn as outlined
grey squares so the HUD keeps rendering even with a sparse cache.

## Known constraints

- Only one DRM master can hold `/dev/dri/card0` at a time. The systemd unit
  declares `Conflicts=smart-home.service` so flipping between the two is
  automatic.
- `bleak` on the Radxa board needs `bluez` running (`systemctl status
  bluetooth`). If BLE init fails, the app keeps rendering with whatever
  state the demo source is producing.
- Tile rotation by `bearing` is not yet implemented — the map is north-up.
