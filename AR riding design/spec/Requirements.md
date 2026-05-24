# Requirements

## 1. Product

An AR glasses heads-up display for cyclists that surfaces critical riding information without obstructing the rider's view, with primary emphasis on rear-vehicle threat detection.

### Target user
Road and urban cyclists who already wear cycling glasses. Mix of commuters, recreational riders, and training riders.

### Primary use cases
1. **Daily commute** — see speed/HR while staying aware of traffic
2. **Recreational ride** — follow navigation without stopping to check phone
3. **Training ride** — monitor HR zone + cadence/power without taking eyes off road
4. **Group ride** — keep formation; know when cars approach from rear

### Out of scope
- Phone notifications, messaging, calls
- Video recording / dashcam
- Music playback UI
- Detailed bike-fit metrics

---

## 2. Functional requirements

### 2.1 Display modules — MUST surface, at all times during ride

| # | Module | Information | Source |
|---|---|---|---|
| F1 | Top status strip | BT, GPS sat count, ANT+, battery, time, ride duration, heading | Device sensors + GPS |
| F2 | Speed + HR compact | Speed (km/h, 1 decimal), HR (bpm), HR zone label | GPS, paired HR strap (ANT+/BLE) |
| F3 | Heading-up map | Tile-server raster, route polyline, rider arrow, scale, north indicator | OSM-compatible tile server + GPX/route file |
| F4 | Turn cue | Direction arrow, distance to next maneuver, street name, ETA, KM remaining | Route engine |
| F5 | Rear lane bars | 3 lanes, proximity-fill, closing speed, color-coded state | Rear-facing radar / mmWave sensor |

### 2.2 Display modules — CONDITIONAL

| # | Module | Trigger |
|---|---|---|
| F6 | Threat banner | Any vehicle in rear sensor data with `distance < 40m` or `TTC < 3s` |
| F7 | Critical lane bar (red, blinking) | Same threshold as F6, applied per-lane |

### 2.3 Information hierarchy (paint order, top to bottom in importance)

1. **Threats** — rear vehicles inside the critical window
2. **Navigation** — next turn maneuver, route deviation alerts
3. **Velocity** — current speed
4. **Vitals** — heart rate + zone
5. **Status** — connectivity, battery (only surfaces visibly when problematic)

### 2.4 Threat detection thresholds

| Distance from rider | State | Visual treatment |
|---|---|---|
| ≥ 90 m | TRACKED | Solid bar in primary accent. No banner. |
| 40–89 m | CLOSING | Bar in amber. Glow. No banner. |
| < 40 m | CRITICAL | Bar in danger color, blinking. **Threat banner appears full-width.** |
| Closing speed > 25 km/h at any distance | (modifier) | Closing-speed indicator brightens, banner triggered one threshold earlier |

### 2.5 Navigation

- Heading-up orientation: rider arrow ALWAYS points up on the screen. Map content rotates beneath.
- North indicator shown in top-right of map, rotates as heading changes.
- Route shown as a 6 px line in nav color with 18 px halo at 30% opacity.
- Turn waypoints marked with filled dots in nav color.
- Tile zoom: Z16 fixed at speeds < 35 km/h; Z15 above (more context, less detail).

### 2.6 Auto-brightness

The HUD luminance MUST adapt to ambient light:
- Ambient > 50,000 lux (bright daylight): glyphs at 100% luminance + 0.5 px additional stroke weight
- Ambient 1,000–50,000 lux (overcast / shade): 80% luminance
- Ambient < 1,000 lux (dusk / tunnel): 60% luminance + larger glow halos
- Ambient < 50 lux (night): 50% luminance, danger color shifts toward orange to reduce glare

---

## 3. Non-functional requirements

### 3.1 Performance

| Metric | Target |
|---|---|
| Frame rate | 90 fps sustained, 60 fps minimum during alerts |
| Threat detection → display latency | < 100 ms end-to-end |
| Map tile fetch / cache | All visible tiles + 1-tile buffer in any heading direction |
| Boot to riding state | < 3 s from power-on |
| Battery life | ≥ 4 h of continuous ride at 100% brightness |

### 3.2 Safety

- **Central FOV protection**: a 640 × 360 px region centered on the optical axis must NEVER contain persistent UI. Only threat banner and turn-instruction overlay may enter this zone, and only when triggered.
- **No motion in periphery**: peripheral movement triggers reflexive head-turn; reserve motion exclusively for things that ACTUALLY require a head-turn (i.e., critical threats).
- **No popups blocking entire view** under any circumstance.
- **Threat banner must clear** as soon as the threat is resolved (< 200 ms latency).
- **Power-loss behavior**: if HUD loses power mid-ride, ALL displays MUST go dark immediately; partial display is unsafe.

### 3.3 Reliability

- Sensor fallback: if rear radar fails, lane bars MUST visibly fail (show "—" instead of disappearing silently) so the rider knows the safety feature is offline.
- GPS dropout: rider arrow becomes "last known" with dashed outline; speed becomes "—".
- HR strap dropout: HR display shows "—", does not crash.

### 3.4 Accessibility

- Colorblindness: red/green confusable users must be able to swap the accent and danger colors via Tweaks. Always pair color with shape/motion (threat = red + blink + banner shape, not red alone).
- Reduce-motion preference: disable all blink animations; sustain a high-luminance state for critical threats instead.

### 3.5 Privacy

- No personal data shown on-screen by default (no names, addresses, messages).
- Group-ride identifiers (e.g., "Mei · 80m ahead") are opt-in.

---

## 4. Edge cases / open questions

| ID | Case | Resolution |
|---|---|---|
| E1 | Multiple vehicles in same lane | Show closest; smaller secondary indicator below for #2 |
| E2 | Vehicle approaching from oncoming traffic side | Out of scope for V2 (rear-only); future versions may add front sensor |
| E3 | Tunnel / GPS loss | Use IMU dead-reckoning for up to 30 s; then show degraded state |
| E4 | Battery < 10% | Battery indicator turns amber; below 5% all non-safety modules dim to 40% |
| E5 | Off-route | Route line shows in danger color until rider regains route or accepts re-route |

---

## 5. Deliverables for production

- [ ] Final design tokens locked in (`spec/Design Tokens.md`)
- [ ] Component implementations match `spec/Components.md`
- [ ] Behavior matches `spec/Behavior.md`
- [ ] User testing with N ≥ 8 cyclists in a controlled rolling-road environment
- [ ] Reduce-motion accessibility tested
- [ ] Colorblind mode tested with deuteranopia / protanopia / tritanopia simulators
- [ ] Daylight legibility tested at 50,000 lux
- [ ] Night legibility tested at < 5 lux
