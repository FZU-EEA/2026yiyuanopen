# Behavior Specification — V2

Defines runtime behavior of the HUD: state transitions, animations, sensor integration thresholds, navigation rules.

---

## 1. Lifecycle

### 1.1 Boot
1. Power on → splash (< 500 ms) showing minimal `AR` glyph
2. Connect to paired sensors in order of priority: GPS → BT (radar) → ANT+ (HR) → WiFi
3. Acquire ≥ 4 GPS sats before transitioning to "ride ready" state
4. If route is loaded, show full HUD; else show "no route" placeholder

### 1.2 Shutdown
- Triggered by power button, watchdog, or low battery (< 3%)
- All animations halt immediately
- Display goes dark within 50 ms

### 1.3 Sleep / wake
- Auto-sleep after 5 min of no motion + no sensor activity
- Wake on motion (IMU) — HUD restored to last state within 200 ms

---

## 2. Threat detection state machine

```
                ┌─────────┐  threat detected
                │  CLEAR  │ ─────────────────► TRACKED
                └─────────┘                       │
                     ▲                            │ dist drops < 90
                     │                            ▼
                  no threats                   CLOSING ─┐
                     │                            │     │
                     │                            │ dist drops < 40
                     │                            ▼     │
                     └───────────── lifted ── CRITICAL ◄┘
                                               + banner
```

### State transitions

| From | To | Trigger |
|---|---|---|
| CLEAR | TRACKED | New vehicle detected within 200 m, in known lane |
| TRACKED | CLOSING | Distance drops below 90 m |
| CLOSING | CRITICAL | Distance below 40 m OR TTC below 2.5 s |
| CRITICAL | CLOSING | Distance recovers above 50 m (10 m hysteresis) |
| CLOSING | TRACKED | Distance recovers above 100 m (10 m hysteresis) |
| any | CLEAR | Vehicle leaves all 3 lanes for > 2 s |

### Hysteresis
All thresholds use 10 m hysteresis to prevent flicker on the boundary.

### TTC (time-to-contact) calculation
`TTC = distance / closingSpeed` where `closingSpeed = (rider_speed - vehicle_speed)` clamped to non-negative.
If `closingSpeed ≤ 5 km/h`, treat as TRACKED regardless of distance.

---

## 3. Threat banner rules

| Rule | Behavior |
|---|---|
| Triggers when | Any lane enters CRITICAL state |
| Position | Top center, y=170, width 1300 px |
| Replaces | SpeedHRCompact (which is hidden while banner is active) |
| Animation | `blink 700ms infinite` (50% luminance oscillation) |
| Audio cue | 2 short beeps at 800 Hz, repeated every 1 s until threat clears |
| Haptic cue | Bone-conduction tap or temple-pad vibration if hardware supports |
| Dismisses when | All lanes return to ≥ CLOSING state for ≥ 300 ms |

If multiple lanes are CRITICAL, the banner shows the most-critical lane (lowest distance). Other CRITICAL lanes still blink red in their respective bars.

---

## 4. Navigation behavior

### 4.1 Heading-up orientation

The rider arrow is FIXED at the bottom center of the map. As the rider turns, the entire map content rotates around the arrow.

**Implementation:**
- Compute `heading` from GPS course (smoothed over 0.5 s window)
- Apply `transform: rotate(-heading deg)` to the SVG group containing tiles, roads, route
- Counter-rotate the North indicator by `+heading` so it points to true north
- Counter-rotate street labels by `+heading` (so text stays readable, doesn't appear upside-down)

### 4.2 Turn cue progression

- At `distance > 500 m`: show next maneuver but at 60% luminance
- At `distance ≤ 500 m`: full luminance
- At `distance ≤ 100 m`: turn arrow gently pulses (350 ms cycle)
- At `distance ≤ 30 m`: full pulse + audio chime ("ding")
- After maneuver completed: slide-transition to next maneuver in route (350 ms ease-in-out)

### 4.3 Route deviation

- After 15 s off route: route line color shifts to amber
- After 30 s off route: route line shifts to red, audio cue "rerouting"
- New route appears within 5 s; subtle slide animation

### 4.4 Tile loading

- Pre-fetch 1 tile in each direction from current viewport
- Use Z16 by default; Z15 when speed > 35 km/h (more context at higher speeds)
- Show cached tiles immediately, stream fresh tiles in background

---

## 5. Sensor failure handling

| Sensor | Failure indicator | Behavior |
|---|---|---|
| GPS | Top status `GPS` pill dims to 30% | Speed shows "—". Rider arrow becomes dashed outline. IMU dead-reckoning for ≤ 30 s. |
| Rear radar | Top status: new "RADAR" pill appears amber | ALL lane bars show "—" with no fill. **The rider MUST see that safety detection is offline.** |
| HR strap | `ANT` pill dims | HR shows "—". |
| BT | `BT` pill dims | Music & phone integrations disabled (out of scope for V2). |
| Battery < 10% | Battery indicator turns amber, "10%" flashes | Non-safety modules dim to 40% to extend life. |

### Hard fail
If the rear radar fails AND a vehicle was previously detected in CRITICAL state, the threat banner remains visible with text "RADAR LOST · CHECK BLIND SPOT" for 5 s.

---

## 6. Animation tokens

| Name | Duration | Curve | Use |
|---|---|---|---|
| `enter` | 350 ms | `cubic-bezier(0.2, 0.8, 0.4, 1.0)` | Module appears |
| `exit` | 250 ms | `cubic-bezier(0.6, 0.0, 0.8, 0.2)` | Module disappears |
| `tick` | 80 ms | `ease-out` | Numeric value updates |
| `pulseAttention` | 350 ms | `ease-in-out`, infinite | Near-turn pulse |
| `blinkCritical` | 700 ms | `linear`, infinite | Critical threat |
| `scanSweep` | 3500 ms | `linear`, infinite | "System alive" on empty lanes |
| `approachArrowPulse` | 500 ms | `linear`, infinite | Critical bar arrow |

### Reduce-motion override
When `prefers-reduced-motion: reduce` is set or user opts in via Tweaks:
- `blinkCritical` → solid high luminance
- `scanSweep` → static gradient
- `pulseAttention` → solid full luminance
- `approachArrowPulse` → solid 1.0 opacity

Audio cues remain unchanged.

---

## 7. Audio & haptic cues

| Event | Audio | Haptic |
|---|---|---|
| Threat → CRITICAL | 2× 800 Hz beep, 80 ms each, repeated 1 Hz | Single temple-pad tap |
| Threat → CLEAR after critical | 1× 400 Hz tone, 200 ms | none |
| Turn ≤ 30 m | "ding" 1200 Hz, 150 ms | none |
| Off-route > 30 s | TTS "rerouting" | none |
| Low battery 10% / 5% | 1× 600 Hz double-beep | none |

Audio uses bone-conduction transducers in the temples. Volume scales with ambient noise (mic sample).

---

## 8. Data input contracts

### Sensor → HUD message format

```ts
type Telemetry = {
  speed_kmh: number;        // GPS-derived ground speed
  heading_deg: number;      // GPS course, 0–360
  position: [lat, lng];
  satellites: number;
  hr_bpm: number | null;
  battery_pct: number;
  radar_threats: Array<{
    lane: 0 | 1 | 2;        // 0=left, 1=center, 2=right (relative to rider)
    distance_m: number;
    relative_speed_kmh: number;  // > 0 = closing
    confidence: number;     // 0–1
  }>;
  bt_connected: boolean;
  ant_connected: boolean;
};
```

HUD ingests at 10 Hz; renders at 90 Hz interpolated.

### Radar lane assignment

The rear radar provides angular position relative to the rider. Lane assignment:
- Angle within ±10° of rear → lane 1 (center)
- Angle 10–35° to the left → lane 0
- Angle 10–35° to the right → lane 2
- Angle > 35° → ignored (vehicle is not in the rider's lane structure)

`confidence < 0.6` → ignore the threat.

---

## 9. Open behavior decisions

| ID | Question | Default for V2 |
|---|---|---|
| B1 | Show HR even when no strap paired? | No — show "—" |
| B2 | Power mode when not riding? | Sleep after 5 min idle |
| B3 | Brightness during alerts? | Force to 100% temporarily |
| B4 | Auto-hide bars when no threats? | No — keep visible with scan-sweep |
| B5 | Show lane bars when stopped? | Yes — still hides nothing |
