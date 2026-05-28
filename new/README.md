# Smart Home — Slint port

Rust + Slint rewrite of the QSM368ZP Flutter smart-home UI, targeting
60 fps on RK3568 Mali G52.

## Why

The Flutter version was CPU-bound on the Mali G52 + A55 combo (Skia
command generation on a weak CPU, multiple tree traversals per frame,
Dart GC pauses).  Slint compiles the declarative UI to fine-grained
reactive bindings and a flat scene graph — the same hardware that
couldn't sustain 60 fps in Flutter comfortably does so in Slint.

The backend (Pi5 FastAPI at `http://192.168.6.187:8765`) is reused
unchanged; this is a pure client rewrite.

## Layout

```
src/
  main.rs       # entry, event loop, state bridge
  api.rs        # HTTP + WebSocket client
  models.rs     # serde structs mirroring /api/state JSON
ui/
  main.slint    # AppWindow + sidebar + main area
  theme.slint   # design tokens (1:1 port of Flutter AppColors)
  components/
    glass-card.slint   # _FrostedPanel equivalent
    device-card.slint  # _DeviceCard equivalent
    sensor-card.slint
    room-row.slint
    scene-tile.slint
MIGRATION_PLAN.md      # remaining phases
```

## Dev loop

```bash
cd /home/ysara/work/smart_home_slint
BACKEND_URL=http://192.168.6.187:8765 cargo run
```

## Board build

```bash
cargo build --release --target aarch64-unknown-linux-gnu
```

The board binary targets DRM+KMS directly via
`slint::backend::linuxkms-noseat` — drop-in replacement for
`flutter-pi`.
