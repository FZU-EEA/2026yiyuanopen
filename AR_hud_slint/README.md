# ar-hud — Slint/linuxkms AR HUD for Radxa Cubie A7Z

Rust + Slint port of `ar_hud_linux`, targeting the Radxa Cubie A7Z via
`i-slint-backend-linuxkms` (the same backend used by `smart-home-slint` on
the same board).  Renders natively at 1920×1080 on DP-1, no display server.

## Project structure

```
Cargo.toml          slint 1.8 + chrono + rand
build.rs            slint-build::compile("ui/hud.slint")
ui/hud.slint        declarative UI: SignalBar, HeartIcon, InfoBlock, HudWindow
src/main.rs         Slint init, demo thread spawn, event loop
src/data.rs         HudData struct + TurnDirection enum
src/demo.rs         6-step demo replay, slint::invoke_from_event_loop updates
systemd/ar-hud.service  DRM master + BSP DP-Alt workaround, Conflicts=smart-home
```

## Building on the board (recommended)

The simplest path is to build directly on the Radxa Cubie A7Z.  The board
has internet access and apt, so install the Rust toolchain once:

```bash
# On the board (as root or via sudo)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"
# Install system deps needed by slint linuxkms backend
apt install -y libdrm-dev libgbm-dev libudev-dev pkg-config
```

Copy (or git-clone) the project to the board, then:

```bash
scp -r ar_hud_slint/ root@<board-ip>:/opt/ar-hud-slint/
ssh root@<board-ip>
cd /opt/ar-hud-slint
cargo build --release
# Binary lands at target/release/ar-hud
```

Run interactively to verify output on DP-1:

```bash
SLINT_BACKEND=linuxkms ./target/release/ar-hud
```

## Cross-compiling from x86 Linux (optional)

Cross-compilation from Windows is complex (sysroot + pkg-config plumbing).
The `smart-home-slint` project has a working `.cargo/config.toml` for the
`aarch64-unknown-linux-gnu` target using an Ubuntu 22.04 arm64 sysroot at
`/opt/sysroot-jammy-arm64`.  Copy that config here if needed.

```bash
# On an x86 Linux host with the sysroot in place:
cargo build --release --target aarch64-unknown-linux-gnu
scp target/aarch64-unknown-linux-gnu/release/ar-hud root@<board-ip>:/usr/local/bin/ar-hud
```

## Desktop development (x86/Windows)

Add `backend-winit` to the slint features in `Cargo.toml` and build
normally.  The window will open on the host desktop.  The `SLINT_BACKEND`
env-var hint in `main.rs` is skipped on non-Linux targets via `#[cfg]`.

```toml
slint = { version = "1.8", default-features = false, features = [
    "backend-linuxkms-noseat",
    "backend-winit",          # <-- add for desktop dev
    "renderer-software",
    "std",
    "compat-1-2",
] }
```

## Deploying the systemd unit

```bash
# On the board
cp systemd/ar-hud.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable ar-hud
systemctl start ar-hud
# View logs
journalctl -u ar-hud -f
```

The unit sets `SLINT_BACKEND=linuxkms`, applies the BSP DP-Alt workaround
sysfs sequence (identical to `ar-hud-linux` and `smart-home`), and declares
`Conflicts=smart-home.service` so only one process holds DRM master at a
time.

## v2 TODO: OSM tile-map background

The background is currently a solid `#0a0a10` placeholder rectangle.  To
wire up the tile map:

1. Add `reqwest` (async HTTP) and `image` crate to `Cargo.toml`.
2. In `main.rs`, spawn a tokio runtime and a tile-loader task that fetches
   OSM tiles at zoom 15 centred on `HudData.lat` / `HudData.lon`.
3. Composite a 1920×1080 image from the surrounding tile grid (each tile is
   256×256 px; you need a 8×5 grid at most).
4. Convert to `slint::Image` via `slint::Image::from_rgba8(...)` and push
   via `win.set_map_tile(img)` using `invoke_from_event_loop`.
5. Cache tiles in a `HashMap<(zoom, x, y), Bytes>` to avoid re-fetching.
6. See `tools/download_tiles.py` in `ar_hud_linux` for the tile-URL scheme
   and the Jinjiang coordinate bounds used in the demo.

## Notes on Slint 1.8 feature names

| Feature used            | Purpose                                      |
|-------------------------|----------------------------------------------|
| `backend-linuxkms-noseat` | DRM/KMS, no logind seat (runs as root)    |
| `renderer-software`     | Pure-Rust rasteriser, no GPU driver needed   |
| `compat-1-2`            | API compatibility shim for 1.x public API    |
| `std`                   | Enable std (required for embedded targets)   |

`renderer-femtovg` (OpenGL ES) is an alternative for the Mali G52 GPU on
the A7Z — swap it in for better animation performance if the software
renderer is too slow at 60 fps.  See `smart-home-slint/Cargo.toml` for the
`femtovg` path.
