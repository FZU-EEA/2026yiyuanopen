# Design Tokens — V2

All values are **definitive**. Engineers should import these or constant-define them — do not eyeball from screenshots.

---

## Color

### Brand & functional

| Token | Hex | Role |
|---|---|---|
| `accent.primary` | `#7BFF59` | Default UI accent. Status, speed, peripheral data. Tactical green. |
| `accent.nav` | `#22D3EE` | Navigation, route, turn cues. Cyan. |
| `accent.hr` | `#FF59C7` | Heart rate. Pink/magenta — psychologically associated with pulse, distinct from primary so HR doesn't get lost. |
| `state.warn` | `#FFB020` | Closing vehicle warning (40–90 m). Amber. |
| `state.danger` | `#FF3B30` | Critical threat (< 40 m). Bright red. |
| `bg.transparent` | `transparent` | HUD backgrounds are AR — never opaque. |

### Opacity stops (append to any token as 2-digit hex)

| Stop | Hex suffix | Use |
|---|---|---|
| 100 | `ff` | Primary text on dark |
| 88  | `e0` | Body text |
| 75  | `bf` | Secondary text |
| 60  | `99` | Tertiary text, labels |
| 45  | `73` | Inactive, dimmed |
| 25  | `40` | Outline strokes |
| 12  | `1f` | Backgrounds, fills |
| 06  | `0f` | Faintest tile-grid lines |

### Threat color thresholds

| Distance | Color | State label | Behavior |
|---|---|---|---|
| ≥ 90 m | `accent.primary` (#7BFF59) | TRACKED | Solid fill, no animation |
| 40–89 m | `state.warn` (#FFB020) | CLOSING | Glow halo, no blink |
| < 40 m | `state.danger` (#FF3B30) | CRITICAL | Blink 0.7 s, strong glow, full threat banner |

These thresholds are the single distance encoding shared by `RearLaneBarsV2` (bar fill) and `OmniThreatRingV2` (arc colour).

---

## Typography

**Family:** `'JetBrains Mono', monospace` — used for ALL HUD text. Monospace ensures numeric stability (digits don't shift width as values change).

### Scale

| Token | Size (px) | Weight | Use |
|---|---|---|---|
| `display.xl` | 220 | 300 | Velocity (primary metric) — *deprecated in V2, see compact* |
| `display.lg` | 130 | 400 | Turn distance |
| `display.md` | 112 | 400 | Heart rate (in big block) |
| `display.sm` | 82 | 400 | Velocity (compact pill) |
| `display.xs` | 64 | 400 | Heart rate (compact pill) |
| `heading.lg` | 68 | 700 | Threat banner title |
| `heading.md` | 52 | 500 | Top time, threat banner subtitle |
| `heading.sm` | 44 | 600 | Lane distance, alert metrics |
| `label.lg` | 42 | 700 | Lane number (L1/L2/L3) |
| `label.md` | 32 | 600 | Heading "047°" |
| `label.sm` | 28 | 600 | Top status, route timeline numbers |
| `body.lg` | 26 | 600 | Lane status (TRACKED/CLOSING/CRITICAL) |
| `body.md` | 22 | 500 | Map header, ETA |
| `body.sm` | 20 | 500 | Map subtext, scale labels |
| `caption` | 18 | 500 | Map street labels, footnotes |

### Letter-spacing

| Style | Value | Use |
|---|---|---|
| Tight | `-2 to -8 px` | Display numerics (`tabular-nums`) |
| Normal | `0` | Body text |
| Wide | `2–3 px` | Section labels, status text |
| Wider | `3.5–4 px` | Section headers (ROUTE, NEXT MANEUVER) |

**Always use `font-variant-numeric: tabular-nums`** on any numeric display so digits maintain alignment as values change.

---

## Spacing

8-pt baseline grid; allowed values: `4, 8, 12, 16, 20, 24, 28, 32, 40, 48, 60, 80, 100`.

### Module padding

| Component | Padding |
|---|---|
| Speed/HR compact pill | `18 36` |
| Heading-up map | `0` (internals: `14 18` for header/footer) |
| Turn cue | `36 48` |
| Threat banner | `32 56` |
| Lane bars container | `0` (gap between lanes: 44) |

### Frame margins (1920 × 1080 frame)

| Edge | Margin |
|---|---|
| Top strip | `top: 60, left/right: 80` |
| Speed pill (top center) | `top: 180` |
| Map / Turn cue (bottom row) | `bottom: 220, left/right: 70` |
| Lane bars (legacy) | `bottom: 42` |
| Threat ring (omni) | perimeter band 20 px, inside frame margins, outside the 640 × 360 clear zone |
| Threat banner (when active) | `top: 170, centered, width: 1300` |

### Center clear zone

Approx. **640 × 360 px** kept clear of all persistent UI to preserve the rider's primary sight line. Only the threat banner and turn-instruction overlay are permitted to enter this zone.

---

## Omnidirectional threat ring

Geometry tokens for `OmniThreatRingV2` (the colour thresholds are the shared Threat-color set above):

| Token | Value |
|---|---|
| `ring.sectors` | `12` (30° each); tunable 8–16 |
| `ring.origin` | heading-relative, `0°` = top-center, clockwise |
| `ring.band` | `20px` CRITICAL / `16px` CLOSING / `10px` TRACKED |
| `ring.gap` | `2°` dark between adjacent sectors |
| `ring.placement` | viewport perimeter, inside frame margins, **outside** the 640 × 360 clear zone |
| `ring.proximity` | `clamp(1 − dist/150, 0, 1)` → arc thickness + opacity |
| `ring.empty` | 6% tick per empty sector; one `motion.scan` sweep when fully idle |

---

## Borders & strokes

| Token | Value |
|---|---|
| `stroke.hair` | `1px solid {color}33` — tile grid, scale ticks |
| `stroke.thin` | `1.5px solid {color}55` — separators |
| `stroke.normal` | `2px solid {color}` — bar borders |
| `stroke.heavy` | `2.5px solid {color}` — alert states |
| `stroke.banner` | `3.5px solid #FF3B30` — threat banner |

### Brackets

Module corners use 16–20 px L-brackets in the module's accent color. See `BigBrackets` in source.

---

## Shadows / Glows

All "shadow" tokens are actually **glow** — AR HUDs render on transparent backgrounds, so we use additive glow, not soft shadow.

| Token | Value | Use |
|---|---|---|
| `glow.subtle` | `0 0 18px {color}55` | Small numerics |
| `glow.medium` | `0 0 28px {color}66` | Speed value |
| `glow.strong` | `0 0 32px {color}aa, inset 0 0 18px {color}55` | Critical alert bar |
| `glow.banner` | `0 0 70px #FF3B30 66, inset 0 0 50px #FF3B30 22` | Threat banner |

---

## Motion

| Token | Duration | Easing | Use |
|---|---|---|---|
| `motion.fast` | 200 ms | `ease-out` | Color shift on threat state change |
| `motion.normal` | 350 ms | `ease-in-out` | Module enter/exit |
| `motion.blink` | 700 ms | `linear`, infinite | Critical threat blink |
| `motion.scan` | 3500 ms | `linear`, infinite | "System alive" sweep on empty lane bars |
| `motion.alertPulse` | 500 ms | `linear`, infinite | Approach-arrow brightness pulse |

### Reduce-motion fallback
If the device reports `prefers-reduced-motion`, replace all blinking with a sustained high-luminance state and remove the scan-sweep entirely.

---

## Z-stacking (paint order)

1. AR background (transparent / camera passthrough)
2. Module bracket frames
3. Static text & numerics
4. Animated glows and shimmer
5. **Threat banner (top priority — always on top)**

*The `OmniThreatRingV2` arcs paint at layer 4 (peripheral glow), always below the banner.*

---

## Reference values for tweak presets

Currently exposed in `Tweaks` panel:
- `tacticalAccent`: `["#FFB020", "#7BFF59", "#00E5FF", "#FF7AC6"]`
- `modernAccent`: `["#22D3EE", "#A78BFA", "#F472B6", "#FBBF24"]`
- `nav`: `["#22D3EE", "#7BFF59", "#FFB020", "#A78BFA"]`
- `danger`: `["#FF3B30", "#FF7A00", "#FF2D7B", "#FFD400"]`
- `hr`: `["#FF59C7", "#FF3B7A", "#A78BFA", "#FF7AC6"]`
