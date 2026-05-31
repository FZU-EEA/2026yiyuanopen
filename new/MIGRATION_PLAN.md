# Flutter → Slint Migration Plan

The Pi5 FastAPI backend is fully separated and will be reused as-is
(17 REST endpoints + `/api/ws` WebSocket). This plan covers ONLY the
client rewrite from Dart/Flutter to Rust/Slint.

## Current state (2026-04-18)

**All phases 0-7 ✓ — app running as systemd service on qsm368 board, avg 62.87fps on 64Hz panel.**

**Phase 0 — Foundation ✓**
- Rust workspace at `/home/ysara/work/smart_home_slint/`
- Slint 1.8 + `femtovg` renderer (OpenGL ES 2.0, ideal for Mali G52)
- tokio + reqwest + tokio-tungstenite for async I/O
- Design tokens ported 1:1 from `lib/theme.dart`
- API client (`src/api.rs`) with WebSocket live-push + REST toggle/scene/value/music/security
- Rust data models (`src/models.rs`) mirroring `/api/state` JSON
- Main window with sidebar (briefing + rooms + scenes) + main area (room hero + sensor strip + device grid)

## Remaining phases

### Phase 1 — Desktop dev parity (1–2 days)
- [ ] Tabs bar: Home / Energy / Security / Activity with spring-animated indicator
- [ ] Favorites row (6 tiles)
- [ ] EC200U采集 hero panel (call `http://<cloud>/data/latest`)
- [ ] Activity feed (scrollable, with category icons + relative time)
- [ ] Family strip (4 avatars with presence pulse)
- [ ] Music card (cover + title/artist + progress + play/pause toggle)
- [ ] BLE FCM360 status tile

### Phase 2 — Missing interactions (2–3 days)
- [ ] Device detail dialog (value slider / brightness / temp)
- [ ] TV remote modal
- [ ] AC panel modal
- [ ] Scene editor dialog (long-press scene)
- [ ] Security page with 4 mode buttons + motion feed + camera grid
- [ ] Settings page: scenes / family / todos / automations
- [ ] Timer picker bottom sheet

### Phase 3 — Advanced widgets (2–3 days)
- [ ] 24 h power curve (SVG-equivalent Slint `Path`)
- [ ] Room breakdown bars
- [ ] Device usage top-5
- [ ] MJPEG camera stream preview (custom native widget via
      `slint::Image::from_rgba8` fed from a tokio decode task)
- [ ] BLE detail dialog with message log + command input

### Phase 4 — Lock screen + screen saver (1 day)
- [ ] Time-of-day gradient background
- [ ] Briefing card (weather + indoor avg + AQ)
- [ ] Siri-orb breathing pulse
- [ ] Star field using Slint `Path` with pre-computed LCG positions
- [ ] Touch-to-wake, idle-to-sleep TickerMode equivalent

### Phase 5 — Notifications & overlays (1 day)
- [ ] Notification banner (slide-in from top, 4 s auto-dismiss)
- [ ] Doorbell full-screen overlay with pulsing halo
- [ ] Activity timeline dialog

### Phase 6 — Performance polish (1 day)
- [ ] 9-patch shadow cache via `drop-shadow` (already hardware-backed in Slint)
- [ ] TickerMode equivalent: pause inactive tabs via `visible` property
- [ ] Single GlassCard instance reuse via compiled-in components

### Phase 7 — Board deployment (1 day)
- [ ] Cross-compile: `cargo build --release --target aarch64-unknown-linux-gnu`
- [ ] Install to `/opt/smart_home_slint/smart_home` on qsm368 board
- [ ] Replace flutter-pi systemd unit with new binary
- [ ] Run on native DRM+KMS (`SLINT_BACKEND=linuxkms-noseat`)
- [ ] Benchmark: compare frame time / CPU / memory vs Flutter baseline

### Phase 8 — Parity verification (0.5 day)
- [ ] Run both UIs side-by-side on desktop, toggle devices from web,
      confirm state propagates equivalently
- [ ] Snapshot tests on each screen

**Estimated total**: 8–10 developer-days. Best tackled in 2-week sprint.

## Architecture notes

- **State flow**: backend WebSocket pushes → Slint UI model updates
  via `invoke_from_event_loop`. No GC pauses, no widget tree rebuild.
- **Animation**: every interactive property uses `animate { duration; easing; }`
  — compile-time expanded, zero-runtime-cost property interpolation.
- **Layout**: Slint layouts are flex-like (`HorizontalLayout`/
  `VerticalLayout`/`GridLayout`); conditional rendering via `if (cond) : Component`.
- **Models**: collections go through `ModelRc<VecModel<T>>` with
  automatic reactivity; tap into `.row_data(i)` for diff updates.

## Running (desktop dev)

```bash
cd /home/ysara/work/smart_home_slint
BACKEND_URL=http://192.168.6.187:8765 cargo run
```

## Cross-compile (board target)

```bash
cd /home/ysara/work/smart_home_slint
cargo build --release --target aarch64-unknown-linux-gnu
# Binary at target/aarch64-unknown-linux-gnu/release/smart_home
scp target/aarch64-unknown-linux-gnu/release/smart_home qsm368:/opt/smart_home_slint/
```
