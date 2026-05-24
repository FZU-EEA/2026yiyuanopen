# AR Cycling HUD — Design Spec Package
### Compact + Bottom Bars V2 · 1920×1080 · 45° FOV

This folder contains the complete design reference for the production HUD.

| File | Purpose | Audience |
|---|---|---|
| **`AR HUD V2 Spec.html`** | Annotated visual specification — open in browser. Live renders of each scene with numbered callouts, dimensions, and behavior notes. | Designers, engineers |
| **`Requirements.md`** | Functional & non-functional requirements, use cases, safety constraints. | PM, eng leadership |
| **`Design Tokens.md`** | Color, typography, spacing, motion tokens. Copy-pasteable values. | Front-end engineers |
| **`Components.md`** | Component inventory — props, dimensions, states, animation rules. | Implementing engineers |
| **`Behavior.md`** | State transitions, threat-detection thresholds, navigation rules. | Backend / firmware engineers |

---

## Quick reference

**Target hardware**
- AR glasses with monocular or binocular display
- Resolution: 1920 × 1080
- Field of view: 45° (diagonal)
- Refresh rate: 90 Hz minimum
- Brightness range: 0–3000 nits (HDR)

**Performance budgets**
- Frame time: < 11 ms (90 Hz)
- Threat-detection latency: < 100 ms from sensor to display
- Animation tween durations: 150–700 ms

**Principles, in order of priority**
1. **Safety first** — central FOV is always clear; threat detection is the most prominent UI
2. **Instant readability** — every primary glyph ≥ 60 px tall; glance time ≤ 200 ms per module
3. **Ambient by default** — modules sit at low luminance until something demands attention
4. **Trust the system** — visible "alive" cues so the rider knows sensors are working
5. **No decoration** — every element must justify its presence

---

## How to use this package

1. **Designers** — start with `AR HUD V2 Spec.html` for the visual reference, then `Design Tokens.md` for the underlying scale.
2. **Engineers** — read `Requirements.md` for context, then `Components.md` + `Behavior.md` to implement.
3. **Stakeholders** — `Requirements.md` describes the product; `AR HUD V2 Spec.html` shows what it looks like.

For source components, see the parent project: `../ar-hud-compact-bars-v2.jsx`.
