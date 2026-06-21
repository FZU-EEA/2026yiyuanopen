# Component Inventory — V2

Each component below is a React component in `../ar-hud-compact-bars-v2.jsx`. This document specifies their public API, dimensions, and behavior.

---

## TopStripV2

Unified status strip across the top of the FOV.

### Props
| Prop | Type | Default | Description |
|---|---|---|---|
| `accent` | hex | `#7BFF59` | Primary color |
| `heading` | number | `47` | Compass heading in degrees |

### Layout
- Width: 100% of frame (less 80 px margin each side)
- Height: ~70 px
- Contains: 3 status pills + battery bar + percentage + time + ride duration + heading badge

### Sizes
- Status dot: 13 × 13 px
- Status label: 26 px / 600 weight / letter-spacing 2
- Battery cell: 8 × 22 px (5 cells)
- Battery %: 30 px / 600 weight
- Time: 52 px / 500 weight / tabular-nums
- Duration sub: 22 px / 500 / letter-spacing 3
- Heading icon: 42 × 42 px
- Heading numerals: 54 px / 500 weight
- "NE" cardinal: 32 px / 600 weight / letter-spacing 3

### Behavior
- All three status pills always visible. Dim to 30% opacity when respective sensor is offline.
- Time uses local timezone, 24-hour format.
- Duration starts at 00:00 on ride start.
- Heading degrees update at 5 Hz; cardinal label updates at 2 Hz.

---

## SpeedHRCompact

Compact pill showing current speed and heart rate side by side.

### Props
| Prop | Type | Default | Description |
|---|---|---|---|
| `speed` | number | `28.4` | km/h, 1 decimal |
| `hr` | number | `142` | bpm |
| `accent` | hex | `#7BFF59` | Speed color |
| `hrAccent` | hex | `#FF59C7` | HR color (pink) |
| `danger` | hex | `#FF3B30` | HR color when bpm > 170 |

### Layout
- Inline-flex, gap 40 px
- Padding: 18 px / 36 px
- Vertical divider between speed and HR (2 × 60 px, accent at 27% alpha)

### Sizes
- Speed numeric: 82 px / 400 weight / letter-spacing −2.5 / tabular-nums
- Speed "KMH": 22 px / 600 / letter-spacing 3
- HR numeric: 64 px / 400 weight / letter-spacing −2 / tabular-nums
- HR "BPM": 22 px / 600 / letter-spacing 3
- HR zone "Z4": 26 px / 700 / letter-spacing 1.5

### Behavior
- HR zone label computed from BPM: Z2 (<125), Z3 (125–145), Z4 (146–165), Z5 (>165).
- When BPM > 170, HR text + label + glow switches to `danger` color (red).
- Glow on numerics: 16–18 px at 33% alpha of the metric's color.

---

## HeadingUpMap

Minimal heading-up navigation map. The rider arrow is fixed at the bottom-center and ALWAYS points up; the map content effectively rotates beneath.

### Props
| Prop | Type | Default | Description |
|---|---|---|---|
| `accent` | hex | `#7BFF59` | Map color |
| `nav` | hex | `#22D3EE` | Route line color |
| `width` | px | `620` | |
| `height` | px | `400` | |
| `heading` | number | `47` | Heading degrees (for north indicator) |

### Layout (top → bottom)
- Header (50 px tall): label "MAP" + heading badge
- Viewport (centered, fills remainder)
- Footer (44 px tall): "↑ TRAVEL" + 200M scale bar

### Map viewport contents
- Tile grid pattern (80 × 80 px cells) at 8% alpha — suggests OSM raster
- One vertical main road through rider position (32% alpha, 3 px stroke)
- One horizontal cross street (22% alpha, 2 px stroke)
- Route polyline: 18 px halo at 22% alpha + 5 px solid line
- Turn waypoint: 9 px filled circle
- 2 street labels (16 px / 600 weight)
- Rider arrow at bottom 14%, 44 px tall, pointing UP
- North indicator (top-right, 40 px) — rotates by `-heading` degrees

### Behavior
- Rider arrow position is FIXED. The entire map content (SVG group) rotates as heading changes.
- North indicator counter-rotates to maintain true-north orientation.
- Route line glows softly when off-route (would shift to danger color — not implemented in mock).

---

## TurnCueV2

Next-maneuver instruction card.

### Props
| Prop | Type | Default | Description |
|---|---|---|---|
| `accent` | hex | `#22D3EE` | nav color |
| `dist` | number | `240` | Distance to maneuver in meters |
| `dir` | `"left" \| "right"` | `"left"` | Maneuver direction |
| `street` | string | `"Yan'an Rd"` | Target street |
| `eta` | string | `"09:51"` | Estimated arrival |
| `remKm` | number | `14.2` | Remaining distance, km |

### Layout
- Padding: 36 × 48
- Min width: 620 px
- Contents: section label, arrow icon + distance/street row, footer with ETA + KM

### Sizes
- Section label "NEXT MANEUVER": 28 px / 600 / letter-spacing 4
- Arrow SVG: 180 × 180 px / strokeWidth 7 / drop-shadow 18 px
- Distance numeric: 130 px / 400 weight / letter-spacing −4
- Distance unit "M": 56 px / 300 weight
- Street name: 40 px / 500 weight
- Footer ETA / KM: 30 px / 600 / letter-spacing 2.5

### Behavior
- Arrow rotates ±90° based on `dir`.
- Distance number animates down as rider closes in; ticks every 5 m.
- At `dist < 30`, the entire card pulses gently (350 ms cycle).
- After completing maneuver, card slides to next maneuver in route (350 ms ease-in-out).

---

## OmniThreatRingV2

Omnidirectional threat ring. **Supersedes `RearLaneBarsV2`.** Where the lane bars showed only the 3 rear lanes along the screen bottom, this shows threats from **any** bearing as colored arc segments around the viewport edge — so the full 360° of a spinning-LiDAR / point-cloud sensor is used, not just the rear. Colour = distance, with the **same thresholds** as the lane bars. Heading-up: the top of the ring is the direction of travel, so a threat appears in the direction the rider would turn to look.

### Props
| Prop | Type | Description |
|---|---|---|
| `threats` | `Array<{bearing:0–359, dist:m, closing?:kmh}>` | Active threats. `bearing` is **heading-relative**: 0 = dead ahead, clockwise (90 = right, 180 = rear, 270 = left) |
| `sectors` | number | Sector count, default **12** (30° each); tunable 8–16 |
| `radarOk` | bool | Sensor online; `false` → whole ring fail-renders (faint outline only) |
| `accent` / `warn` / `danger` | hex | TRACKED / CLOSING / CRITICAL colours — reuse `accent.primary` / `state.warn` / `state.danger` |

### Layout
- The ring **is** the viewport perimeter: a colored band hugging just inside the frame margins, **outside the 640 × 360 center clear zone**. No center disc — the rider is the implicit center.
- Bearing → perimeter position: heading-relative angle mapped onto the rounded-rect edge, **0° = top-center, sweeping clockwise**. Each sector spans `360 / sectors`° and lights as one arc segment.
- Band thickness: 20 px. Gap between adjacent sectors: 2° of dark so directions stay legible.

### Sizes
- Arc band: 20 px (CRITICAL) / 16 px (CLOSING) / 10 px (TRACKED), see per-state.
- Bearing tick labels (optional, off by default): 18 px / 500 at `12 / 3 / 6 / 9 o'clock`.

### Per-sector visual (nearest threat in each sector wins)
| State | Distance | Arc | Thickness | Animation |
|---|---|---|---|---|
| EMPTY | — | none | faint 6% tick | part of the idle scan sweep |
| TRACKED | ≥ 90 m | `accent` 45% | 10 px | none |
| CLOSING | 40–89 m | `warn` solid | 16 px + `glow.medium` | glow halo, no blink |
| CRITICAL | < 40 m | `danger` solid | 20 px + `glow.strong` | blink 0.7 s |

### Behavior
- Colour is the primary distance channel; arc **thickness + opacity** reinforce it via `proximity = clamp(1 − dist/150, 0, 1)` (closer → thicker, brighter).
- Rider-frame: when heading changes the ring does **not** spin — only threats move between sectors ("up = where I'm going").
- New threat fades in over `motion.fast` (200 ms colour); a cleared sector fades out over `motion.normal`.
- Empty ring (`radarOk`, no threats) runs a single `motion.scan` (3.5 s) arc once around the ring — the "sensor alive" cue (same role as the lane bars' empty sweep).
- Any sector < 40 m raises **ThreatBannerV2** (unchanged escalation), with the banner showing a bearing/clock label instead of a lane.
- Reduce-motion: blink → sustained high-luminance; drop the scan sweep (per Design Tokens fallback).
- Each sector shows only its **nearest** return; nearest-per-bearing reduction is the producer's job — see `a7z_ar/ar-network-spec/40-radar-threat-frame.md`.

---

## RearLaneBarsV2

> **Superseded by `OmniThreatRingV2`** (omnidirectional). Retained for reference and as a rear-only fallback.

3 lane-segment bars at the screen bottom. Each shows whether a vehicle is in that lane, how close, and how fast it's closing.

### Props
| Prop | Type | Description |
|---|---|---|
| `threats` | `Array<{lane:0\|1\|2, dist:m, closing?:kmh}>` | Active threats |
| `accent` | hex | TRACKED color |
| `danger` | hex | CRITICAL color |
| `warn` | hex | CLOSING color (default `#FFB020`) |

### Layout
- 3 lanes side by side, gap 44 px
- Each lane = 560 px wide
- Total width: 560 × 3 + 44 × 2 = **1768 px**

### Per-lane vertical stack
1. Labels row (height 46): lane label + status text (left) ··· closing speed + distance (right)
2. Bar (height 36 px, border 2.5)
3. Scale row (height 24 px): 0 / 50 / 100 / 150 M markers + "← REAR"

### Sizes
- Lane label "L1": 42 px / 700 / letter-spacing 3
- Lane status "CLOSING": 26 px / 600 / letter-spacing 3
- Distance numeric: 44 px / 600 / tabular-nums
- Closing speed: 30 px / 600 + 20 × 20 caret SVG
- Scale labels: 20 px / 500 / letter-spacing 1

### Per-state visual
| State | Distance | Bar fill | Border | Animation |
|---|---|---|---|---|
| EMPTY | — | none | 33% accent | scan sweep (3.5 s) |
| TRACKED | ≥ 90 m | gradient accent | solid accent | none |
| CLOSING | 40–89 m | gradient warn | solid warn | glow halo 18 px |
| CRITICAL | < 40 m | solid danger | solid danger | blink 0.7 s + glow 32 px |

### Behavior
- Bar fill width = `(1 − dist/180)` clamped to `[0.08, 1.0]`. Fill grows from right (rear) toward left as vehicle approaches.
- Closing-speed indicator (caret + number, e.g., `▲ 32`) appears only when `closing` is provided. If `closing > 25`, the indicator brightens.
- Approach arrow on the bar's rear edge — white, opacity 0.8 at CLOSING, animated 0.4 → 1 at CRITICAL.
- Empty lanes show a scan-sweep gradient that traverses left-to-right every 3.5 s — confirms the sensor is active.

---

## ThreatBannerV2

Full-width critical-threat alert. Appears in place of the SpeedHRCompact (top center) when a critical threat is detected.

### Props
| Prop | Type | Default | Description |
|---|---|---|---|
| `danger` | hex | `#FF3B30` | |
| `lane` | number | `2` | Threat lane (1-indexed for display) |
| `dist` | number | `38` | Distance in m |
| `speed` | number | `64` | Vehicle speed in km/h |

### Layout
- Width: 1300 px (centered)
- Padding: 32 × 56
- Contents: triangle warning icon (96 px) + title block

### Sizes
- Icon: 96 × 96 px
- Title "VEHICLE · LANE 3": 68 px / 700 / letter-spacing 2
- Subtitle "38M · 64 KMH · TTC 2.1S · HOLD LINE": 38 px / 600 / letter-spacing 1.5
- Border: 3.5 px solid `danger`
- Glow: outer 70 px + inset 50 px

### Behavior
- Appears within 100 ms of threat threshold crossing.
- Animation: `blink 0.7s infinite` (50% luminance cycle).
- "HOLD LINE" copy is the recommended action — stays constant; we don't tell the rider to swerve because swerving into another lane could be worse.
- Dismisses automatically when threat clears (no manual dismiss).
- When raised by `OmniThreatRingV2`, the `lane` field is replaced by a **bearing/clock label** (e.g. `VEHICLE · 4 O'CLOCK` / `REAR-RIGHT`) — same layout, threat direction instead of lane number.

---

## Frame container (HUDFrameL)

The 1920 × 1080 viewport simulating the AR projection.

### Notes
- Background is **transparent** in production; the `FOVBackground` rendered in the design canvas is a road-scene placeholder for visualization only.
- Radial vignette (72%/65% ellipse at center, fade to `rgba(0,0,0,0.4)` at edges) simulates the projector's natural light falloff at edges.
- All modules absolute-positioned relative to this frame.

---

## Cross-component rules

- Every module corner uses `BigBrackets` for L-shaped corner indicators in the module's accent color.
- Every module uses `font-variant-numeric: tabular-nums` on numeric displays.
- Glow is additive — never use soft-shadow.
- No rounded corners. The entire design is rectilinear (military aesthetic).
