# ar-hud-slint

Rust + Slint port of the `ar_hud_linux` Python HUD overlay for the
Radxa Cubie A7Z (QSM368ZP). Replaces pygame with Slint's femtovg
OpenGL ES 2.0 renderer, which works directly on the IMG BXM GPU via
the `linuxkms-noseat` DRM/KMS backend — identical stack to
`smart-home-slint`.

## On-board build (native ARM64)

```sh
# One-time system deps (Ubuntu 22.04 Jammy on A7Z)
sudo apt install -y \
    rustc cargo \
    libfontconfig1-dev libfreetype6-dev \
    libxkbcommon-dev libinput-dev \
    libudev-dev libgbm-dev

cd /opt/ar-hud-slint
cargo build --release
```

Binary lands at `target/release/ar-hud`.

## Cross-compile (x86 host → arm64 target)

Follow the same sysroot pattern as `smart-home-slint`:

```sh
# 1. Install the ARM64 sysroot (once)
sudo mkdir -p /opt/sysroot-jammy-arm64
# ... populate via debootstrap or rsync from board rootfs ...

# 2. Set up the cross toolchain
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc
export PKG_CONFIG_SYSROOT_DIR=/opt/sysroot-jammy-arm64
export PKG_CONFIG_PATH=/opt/sysroot-jammy-arm64/usr/lib/aarch64-linux-gnu/pkgconfig

cargo build --release --target aarch64-unknown-linux-gnu
```

## Deploy

```sh
sudo install -m 755 target/release/ar-hud /usr/local/bin/ar-hud
sudo install -m 644 systemd/ar-hud.service /etc/systemd/system/ar-hud.service
sudo systemctl daemon-reload
sudo systemctl enable --now ar-hud.service
```

Check logs: `sudo journalctl -u ar-hud -f`
or: `sudo tail -f /var/log/ar-hud.log`

## Conflicts

`ar-hud.service` and `smart-home.service` both claim DRM master on
`/dev/dri/card0`. Only one can run at a time:

```sh
sudo systemctl stop smart-home
sudo systemctl start ar-hud
```

## Architecture

```
demo::run(tx)          std::thread, 500 ms/step
      │ mpsc::Sender<HudData>
      ▼
slint::Timer (100 ms)  drains channel, sets MainWindow properties
      │
      ▼
MainWindow             Slint event loop on main thread
  ├── SignalBar ×2     yellow glow + scan stripe (anim-t driven)
  ├── HeartIcon        two-circle heart, 4 Hz beat via animate{}
  ├── InfoBlock ×4     label + value blocks (right side)
  └── Text nodes       clock, speed, turn, status dot
```

For v2: replace `demo::run` with a BLE/MQTT receiver and composite a
tile-map background behind the HUD layer (see `TODO` in main.slint).
