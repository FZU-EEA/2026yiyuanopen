# A7Z Smart Home UI — AR HMD Redesign: 3 Design Options
## Spec for AR HMD at 1920×1080 · Slint 1.8 + Skia · Mali BXM · Gloves + Voice Input

**Version:** 1.0
**Date:** 2026-06-01
**Author:** Designer
**Status:** Option selection — pick A, B, or C

> **Starting point:** v3 `phaseF-v3-grid.png` — dense 4-col pastel card grid, center-heavy,
> opaque cream/mint backgrounds, small text. All 17 current devices present.
>
> **AR constraint authority:** `ar-hud-slint/ui/main.slint` cycling HUD (stage5-production.png).
> That HUD proves transparent-black + edge-anchored + empty-center works on this exact hardware.
> The smart home UI must meet the same standard.

---

## Shared AR Constraints (applies to all 3 options)

Before reading the options, internalize these non-negotiables:

| # | Constraint | Why v3 fails | How all 3 options address it |
|---|---|---|---|
| 1 | **Central FOV protection** — 640×360 region centered on (960,540) must be free of persistent UI | v3 grid fills the entire screen including center | All options route UI to edges; center is empty or passes through |
| 2 | **Transparency-first** — pure black = fully transparent on OLED waveguide | v3 uses cream (#F5EEE6) and mint pastel — these render as frosted overlays obscuring reality | All options use dark/transparent backgrounds; light elements float on pass-through |
| 3 | **Glanceable ≤ 2s** — user finds status and exits gaze | v3's 12-tile dense grid requires scanning; label text is 12-18px | All options have one dominant piece of information per glance state |
| 4 | **Gloves + voice — no hover, no tap precision** | v3 assumes cursor/touch; tiles are 280px min but navigation still requires precise focus | All options: tap targets ≥ 80px, voice-first device access, generous focus rings |
| 5 | **Movement tolerance** — head jitter during walk | v3 has pixel-tight grid boundaries and small text | All options: text ≥ 28px for interactive items, 48px padding around focus indicators |
| 6 | **Resolution / optical working distance** — text < 24px is illegible | v3 uses Theme.text-xs (10px) and text-sm (12px) for key labels | All options: minimum 28px for any interactive label, 36px+ for device names |

**Protected zone coordinates:**
```
FOV_CENTER_X = 960,  FOV_CENTER_Y = 540
FOV_PROTECT_W = 640, FOV_PROTECT_H = 360
Protected rect: x=[640,1280]  y=[360,720]
```

---

## Option A: Edge-Halo

### Tagline
**"All content lives on the 4 screen edges; the center is reality."**

Iron Man / Cyberpunk HUD aesthetic. Four edge-anchored bands surround a completely clear center.
The user sees their living room through the glass; the UI hovers at the periphery like a bracket.
Devices are accessed entirely by voice ("打开主灯") or by an edge-summoned radial picker.

---

### A.1 ASCII Layout — Normal (Ambient) State

```
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗  y=0
║  TOP STRIP  [h=80]                                                                                   ║
║  ┌─────────────────────────────────────────────────────────────────────────────────────────────────┐ ║
║  │  ◈ 23:55  周一 6月1日      🌡24.2°C  💧54%  ⚡727W      ● WiFi  ● BLE  ● EC      [ASR]  第1/2页 │ ║
║  └─────────────────────────────────────────────────────────────────────────────────────────────────┘ ║
║                                                                                                      ║  y=80
║  LEFT EDGE BAND [w=280]    │  ·  ·  CLEAR PASS-THROUGH CENTER  ·  ·  │  RIGHT EDGE BAND [w=280]    ║
║  ┌──────────┐              │                                           │               ┌──────────┐  ║
║  │[◉] 主灯  │              │         ┌─────────────────────────┐       │               │ [◉] 窗帘 │  ║
║  │   ON 80% │              │         │  FOV PROTECTED ZONE     │       │               │  ON 全开 │  ║  y=200
║  ├──────────┤              │         │  640 × 360              │       │               ├──────────┤  ║
║  │[○] 空调  │              │         │  x:[640..1280]          │       │               │[○] 电视  │  ║
║  │  OFF     │              │         │  y:[360..720]           │       │               │  OFF     │  ║  y=320
║  ├──────────┤              │         │                         │       │               ├──────────┤  ║
║  │[◉] 扫地机│              │         │  NO PERSISTENT UI HERE  │       │               │[◉] 床头灯│  ║
║  │  ON 运行 │              │         └─────────────────────────┘       │               │  ON 60%  │  ║  y=440
║  ├──────────┤              │                                           │               ├──────────┤  ║
║  │[○] 加湿器│              │                                           │               │[○] 净水器│  ║
║  │  OFF     │              │                                           │               │  OFF     │  ║  y=560
║  ├──────────┤              │                                           │               ├──────────┤  ║
║  │[◉] 氛围灯│              │                                           │               │[◉] 音箱  │  ║
║  │  ON 彩色 │              │                                           │               │  ON 播放 │  ║  y=680
║  └──────────┘              │                                           │               └──────────┘  ║
║                            │                                           │                            ║  y=800
║  BOTTOM STRIP  [h=120]                                                                               ║
║  ┌─────────────────────────────────────────────────────────────────────────────────────────────────┐ ║
║  │  [场景]      [安防: 外出]      [能耗: 0.8kWh]      [音乐: 正在播放]      ← → 翻页  Enter 选中  │ ║
║  └─────────────────────────────────────────────────────────────────────────────────────────────────┘ ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝  y=1080
  x=0          x=280                     x=640  x=960  x=1280                  x=1640        x=1920
```

**Zone coordinates:**

| Zone | x | y | w | h | Transparent? |
|------|---|---|---|---|---|
| TopStrip | 0 | 0 | 1920 | 80 | Semi (rgba 0,0,0,0.72) |
| LeftBand | 0 | 80 | 280 | 840 | Semi (rgba 0,0,0,0.60) |
| RightBand | 1640 | 80 | 280 | 840 | Semi (rgba 0,0,0,0.60) |
| BottomStrip | 0 | 920 | 1920 | 160 | Semi (rgba 0,0,0,0.72) |
| Center pass-through | 280 | 80 | 1360 | 840 | FULLY TRANSPARENT |

**Protected zone overlap check:**
- FOV protected region: x=[640,1280] y=[360,720]
- LeftBand ends at x=280. No overlap. ✓
- RightBand starts at x=1640. No overlap. ✓
- TopStrip ends at y=80. No overlap. ✓
- BottomStrip starts at y=920. No overlap. ✓

---

### A.2 ASCII Layout — Radial Picker (Gesture-Summoned)

When user presses the gesture button (or says "展开设备"), a radial picker appears centered at (960, 540).
It dismisses after 5 seconds of idle or on selection. It is EPHEMERAL — not persistent UI.

```
                         [自动化]
                     [安防]     [场景]
                 [能耗]               [活动]
    [主卧: 4设备]                           [客厅: 6设备]
                 [音乐]               [传感器]
                     [书房]     [厨房]
                         [卫生间]

            Center: current room name or "选择" label
            Radius: 320px from center (960,540)
            Each node: 80×80px pill, rgba(0,0,0,0.85) bg, white text 28px
            Focus ring: 4px stroke rgba(0,122,255,0.9), 8px gap from pill edge
```

Radial picker exists ONLY during the 5s open window. It is not persistent navigation.
Voice command "打开主灯" bypasses the picker entirely.

---

### A.3 What the User Sees During the 0.5s Glance

**Ambient state glance target:** The LEFT EDGE BAND top item — the device with highest priority
(determined by: currently-on count, recent activity, time-of-day heuristic from Rust).

The leftmost band top row shows:
```
[◉]  主灯
     ON · 80%
```
- Icon: 40px Material Icons glyph, green if on, gray if off
- Device name: 32px JetBrains Mono SemiBold, white
- State + value: 28px, rgba(255,255,255,0.7)

The user knows at a glance: "the main light is on at 80%." That is the single most important fact.
The rest of the bands are peripheral — they exist at the edge of vision without demanding attention.

---

### A.4 Interaction Model — All 17 Devices

**Primary access: Voice**
```
"打开主灯"          → Rust ASR → toggle device, green confirmation pip in TopStrip
"把空调设为26度"     → Rust ASR → set value, value reflected in left/right band row
"离家模式"          → Activate scene, BottomStrip scene chip highlights 1s
"关掉所有灯"        → Rust bulk action, affected rows flash green→dim
```

**Secondary: Edge band navigation**

Left band: 6 device slots (top-priority devices, context-aware order by Rust)
Right band: 6 device slots (remaining high-priority + special functions)
Bottom strip: 4 quick-access chips (场景, 安防, 能耗, 音乐)

Focus moves vertically within a band: ↑/↓. Switch bands: ←/→.
Enter: open detail overlay (slides up from BottomStrip as a panel, not full-screen).

**Tertiary: Radial picker for room-by-room browsing**

Summon: dedicated gesture key or say "展开设备"
Room node selected → band content swaps to show that room's devices (left = first 6, right = next 6)
Dismiss: Esc or 5s idle

**Reaching all 17 devices:**
- 6 left band + 6 right band = 12 slots always visible
- Bottom strip 4 chips cover special functions (场景/安防/能耗/音乐)
- Remaining 5 devices (overflow from 17): accessible via radial picker room node → band swap
- Voice always reaches any device regardless of band state

No device requires more than 2 interactions to reach (voice = 1, band focus + enter = 2, radial + enter = 2).

---

### A.5 Visual Style

**Transparency strategy:** Dark-transparent bands. The center 1360×840px region is a Slint
`Rectangle { background: transparent; }`. On X11 dev board it shows the desktop; on AR optic
it is genuine pass-through. The bands are `rgba(0,0,0,0.60)` — dark enough for text contrast,
light enough to not feel like blinders.

**New tokens (transparent-AR palette — additions to Theme):**

```slint
// Proposed additions — not modifying existing tokens, only extending
out property <color> ar-band-bg:        rgba(0, 0, 0, 0.60);   // edge band background
out property <color> ar-strip-bg:       rgba(0, 0, 0, 0.72);   // top/bottom strip
out property <color> ar-glass-hi:       rgba(255, 255, 255, 0.12); // subtle inner highlight
out property <color> ar-text-primary:   rgba(255, 255, 255, 0.95);
out property <color> ar-text-secondary: rgba(255, 255, 255, 0.60);
out property <color> ar-focus-ring:     rgba(0, 122, 255, 0.90);  // reuses Theme.accent hue
out property <color> ar-on-dot:         rgba(52, 199, 89, 0.95);  // reuses Theme.green hue
out property <color> ar-separator:      rgba(255, 255, 255, 0.10);
```

**Reused Theme tokens:** Theme.accent (focus ring base), Theme.green (ON state), Theme.warm
(warning), Theme.text4 (disabled).

**Typography:**
- Device name in bands: JetBrains Mono SemiBold 32px, ar-text-primary
- State/value label: JetBrains Mono Regular 28px, ar-text-secondary
- Strip labels (clock, sensors): JetBrains Mono Medium 30px, ar-text-primary
- Bottom chips: JetBrains Mono SemiBold 28px, ar-text-primary

All sizes are ≥ 28px — legible at AR working distance through optical waveguide.

**Focus indicator:**
```
Focused band row:
  - Background: rgba(0,122,255,0.18)  (ar-band-bg + accent tint)
  - Left edge accent bar: 4px wide, full row height, rgba(0,122,255,0.9)
  - Row height animates 80px → 96px on focus (generous tap target)
  - No hover state (glove input)
```

**Animation principles (Slint declarative only, Mali BXM safe):**
- Band row focus: height 80px→96px, 200ms, cubic-bezier(0.33,1,0.68,1) — springy
- Radial picker appear: opacity 0→1 + scale via width/height 0.85→1.0, 300ms, ease-out
- Radial picker dismiss: opacity 1→0, 200ms, ease-in
- Voice confirmation pip: opacity 0→1→0 over 800ms total (400ms in, 400ms out)
- ON/OFF toggle: icon color change, 350ms, ease-in-out (reuses Theme.motion-mid)
- Band content swap (room filter): opacity 0→1 per row, staggered 40ms delay per row

---

### A.6 AR-Specific Tradeoffs

| What v3 had | What Option A sacrifices | Mitigation |
|---|---|---|
| All devices visible at once on grid | Only 12 slots always-on in bands; 5 overflow to radial picker | Voice access covers all 17 instantly; radial picker is 1 gesture away |
| Visual grid layout by room | Room grouping implicit in band order, not spatial | Bottom strip has room quick-chips; Radial picker is room-indexed |
| Large tile thumbnails with type chip | Compact band rows — no icon box, just inline icon glyph | Icon glyph 40px + color coding (green=on) is immediately legible |
| Rich detail tile (value, room, state) | Band row shows only: icon + name + state/value (3 fields) | Detail overlay still available on Enter; covers full device detail |
| Scenes as tiles | Scenes reduced to bottom strip chip | Bottom strip chip "场景" opens scene list overlay |
| Pagination with 3 pages | Pagination only applies to radial picker's room nodes | Simpler mental model: bands are "my current 12", voice reaches the rest |

---

### A.7 Implementation Cost — LARGE patch

**Surviving from v3:**
- `DeviceDetailPage` component (right-panel controls, history sparkline, quick actions) — survives intact
- `StatusBar` → becomes `TopStrip` with minor layout changes (same data, narrower y-space)
- Overlay components (DoorbellOverlay, TimerSheet, LockScreen, etc.) — survive unchanged
- `GlassCard` component — not used directly but its border-radius/tint patterns reused
- WS backend protocol — unchanged per brief
- Focus/navigation state machine (Rust FocusState) — needs significant rework for band focus model

**Needs rewriting:**
- `TileGridPage` → replaced entirely by `EdgeBandLayout` (new component, ~200 lines Slint)
- `DeviceTile` (280×280 card) → replaced by `BandRow` (280×80 strip, ~80 lines Slint)
- `HintBar` → replaced by `BottomStrip` with chip row
- `AppScaffold` → major rework for new zone layout
- Rust focus model: 2D grid nav → vertical-in-band + band-switch nav
- New `RadialPicker` overlay component (~120 lines Slint)

**New components needed:**
- `EdgeBandLayout` — root scaffold with 4-zone layout
- `BandRow` — single device row within a band
- `RadialPicker` — gesture-summoned room/device picker
- `BottomChip` — quick-access chip for bottom strip

**Estimate:** ~4 days of implementation work (1 day scaffold, 1.5 days BandRow + band nav, 1 day RadialPicker, 0.5 day integration).

---

### A.8 Pseudo-Slint Snippet — `EdgeBandLayout` Root Scaffold

```slint
// ui/edge-band-layout.slint
// Option A root scaffold — replaces AppScaffold for AR HMD deployment.
// Center is transparent pass-through. Four opaque-dark edge zones frame it.

import { Theme }      from "theme.slint";
import { TopStrip }   from "components/top-strip-ar.slint";
import { BandColumn } from "components/band-column.slint";
import { BottomStrip } from "components/bottom-strip-ar.slint";
import { RadialPicker } from "components/radial-picker.slint";
import { DeviceDetailOverlay } from "device-detail-overlay.slint";

// AR transparent-band color tokens (until Theme is extended)
global ArTheme {
    out property <color> band-bg:   rgba(0, 0, 0, 0.60);
    out property <color> strip-bg:  rgba(0, 0, 0, 0.72);
    out property <color> text-hi:   rgba(255, 255, 255, 0.95);
    out property <color> text-lo:   rgba(255, 255, 255, 0.60);
    out property <color> focus-bar: rgba(0, 122, 255, 0.90);
    out property <color> sep:       rgba(255, 255, 255, 0.10);
}

export component EdgeBandLayout inherits Window {
    width: 1920px; height: 1080px;
    background: transparent;     // OLED pass-through on AR; desktop shows through on X11
    no-frame: true;

    in property <[BandRowData]>  left-devices;   // up to 6 rows
    in property <[BandRowData]>  right-devices;  // up to 6 rows
    in property <int>            focused-band: 0;  // 0=left 1=right 2=bottom
    in property <int>            focused-row: 0;
    in property <bool>           radial-open: false;
    in property <bool>           detail-open: false;
    in property <string>         clock-text;
    in property <string>         sensor-text;     // "24.2°C  54%  727W"

    callback row-selected(int, int);   // band, row-index
    callback radial-dismissed();
    callback gesture-summon();

    // ── Top strip (always-on status)
    TopStrip {
        x: 0; y: 0; width: 1920px; height: 80px;
        background: ArTheme.strip-bg;
        clock-text: root.clock-text;
        sensor-text: root.sensor-text;
    }

    // ── Left edge band
    BandColumn {
        x: 0; y: 80px; width: 280px; height: 840px;
        background: ArTheme.band-bg;
        devices: root.left-devices;
        is-active-band: root.focused-band == 0;
        focused-row: root.focused-band == 0 ? root.focused-row : -1;
        row-selected(r) => { root.row-selected(0, r); }
    }

    // ── Center: fully transparent — no Rectangle here on purpose
    // (adding even an invisible Rectangle would block AR pass-through
    //  on some compositor configurations; leave the region unparented)

    // ── Right edge band
    BandColumn {
        x: 1640px; y: 80px; width: 280px; height: 840px;
        background: ArTheme.band-bg;
        devices: root.right-devices;
        is-active-band: root.focused-band == 1;
        focused-row: root.focused-band == 1 ? root.focused-row : -1;
        row-selected(r) => { root.row-selected(1, r); }
    }

    // ── Bottom strip (scenes + special functions)
    BottomStrip {
        x: 0; y: 920px; width: 1920px; height: 160px;
        background: ArTheme.strip-bg;
        is-active: root.focused-band == 2;
        focused-chip: root.focused-band == 2 ? root.focused-row : -1;
    }

    // ── Radial picker (gesture-summoned, ephemeral)
    if root.radial-open : RadialPicker {
        x: 640px; y: 290px;   // centered on (960,540), picker is 640×500
        width: 640px; height: 500px;
        dismissed => { root.radial-dismissed(); }
        animate opacity { duration: 300ms; easing: ease-out; }
    }

    // ── Detail overlay (slides up from bottom on Enter)
    if root.detail-open : DeviceDetailOverlay {
        x: 280px; y: 200px;
        width: 1360px; height: 720px;
    }

    FocusScope { width: 1920px; height: 1080px; key-pressed(e) => EventResult.accept }
}
```

---

### A.9 Detailed ASCII Art Mockup

```
1920 × 1080 — OPTION A: EDGE-HALO — Ambient State (3 devices on)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
█ TOP STRIP  rgba(0,0,0,0.72)  h=80                                                                        █
█  ◈ 23:55  周一 6月1日  │  🌡24.2°  💧54%  ⚡727W  │  ●WiFi  ●BLE  ●EC  │  [ASR]  第1/2页  ← → 翻页  █
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
█ LEFT BAND █████████                               ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░                ████████ RIGHT BAND █
█ rgba(0,0,0,0.60)  █                               ░  TRANSPARENT PASS-THROUGH   ░                █ rgba(0,0,0,0.60)  █
█ ┌──────────────┐  █  w=280                        ░  Center of user's vision     ░  w=280         █ ┌──────────────┐  █
█ │▐│ ◉ 主灯    │  █  ← FOCUSED ROW                ░  The real world shows here   ░                █ │  ○ 电视      │  █
█ │▐│   ON · 80% │  █  (4px blue left bar)          ░                              ░                █ │    OFF       │  █
█ │▐│            │  █  height=96px animated         ░     ┌──────────────────┐     ░                █ │              │  █
█ ├──────────────┤  █                               ░     │  FOV PROTECTED   │     ░                █ ├──────────────┤  █
█ │  ○ 空调      │  █                               ░     │  640 × 360       │     ░                █ │  ◉ 床头灯    │  █
█ │    OFF       │  █                               ░     │  (nothing here)  │     ░                █ │    ON · 60%  │  █
█ ├──────────────┤  █                               ░     └──────────────────┘     ░                █ ├──────────────┤  █
█ │  ◉ 扫地机    │  █                               ░                              ░                █ │  ◉ 窗帘      │  █
█ │    ON 运行   │  █                               ░                              ░                █ │    ON 全开   │  █
█ ├──────────────┤  █                               ░                              ░                █ ├──────────────┤  █
█ │  ○ 加湿器    │  █                               ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░                █ │  ○ 净水器    │  █
█ │    OFF       │  █                                                                               █ │    OFF       │  █
█ ├──────────────┤  █                                                                               █ ├──────────────┤  █
█ │  ◉ 氛围灯    │  █                                                                               █ │  ○ 音箱      │  █
█ │    ON 彩色   │  █                                                                               █ │    OFF       │  █
█ └──────────────┘  █                                                                               █ └──────────────┘  █
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
█ BOTTOM STRIP  rgba(0,0,0,0.72)  h=160                                                                    █
█  ╔══════════════╗  ╔═══════════════╗  ╔═══════════════════╗  ╔════════════════════╗                     █
█  ║  场景 ▶      ║  ║  安防: 外出   ║  ║  能耗: 0.8 kWh    ║  ║  音乐: 正在播放   ║   ↑↓ 切换  Enter 选 █
█  ╚══════════════╝  ╚═══════════════╝  ╚═══════════════════╝  ╚════════════════════╝                     █
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Legend:  █ = opaque dark band  │  ░ = transparent pass-through  │  ▐│ = 4px blue focus bar
         ◉ = device ON (green)  │  ○ = device OFF (gray)  │  All text white on dark
```

---

---

## Option B: Bottom Capsule Dock

### Tagline
**"One floating glass capsule at the bottom edge; everything else is reality."**

Apple Vision Pro Control Center aesthetic. A single pill-shaped dock floats at the bottom-center,
containing 6–8 big glass capsule buttons. The center and most of the screen are pass-through.
Devices are summoned into a transparent panel that rises from the dock on demand.
Maximum transparency at rest; maximum clarity when needed.

---

### B.1 ASCII Layout — Ambient (Dock-Only) State

```
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗  y=0
║                                                                                                      ║
║                           FULLY TRANSPARENT — PASS-THROUGH                                          ║
║                                                                                                      ║
║                           User sees the real world through the lens.                                 ║
║                           Only corner anchors visible (see below).                                   ║
║                                                                                                      ║
║  ┌─ STATUS ANCHOR (top-left, 240×60) ──────────────────┐                                            ║  y=24
║  │  ◈ 23:55  │  🌡24.2°  ⚡727W                         │                                            ║
║  └─────────────────────────────────────────────────────┘                                            ║
║                                                                                                      ║
║                    ┌─────────────────────────────────────────────┐                                  ║
║                    │  FOV PROTECTED ZONE  640×360  y=[360..720]  │                                  ║
║                    │  (empty in ambient state)                    │                                  ║
║                    └─────────────────────────────────────────────┘                                  ║
║                                                                                                      ║
║                                                                                                      ║
║                                                                                                      ║  y=900
║           BOTTOM DOCK — floats at y=900, centered at x=960                                          ║
║           ┌──────────────────────────────────────────────────────────────────────────────────────┐  ║
║           │  ╔════╗  ╔════╗  ╔════╗  ╔════╗  ╔════╗  ╔════╗  ╔════╗  ╔════╗                    │  ║
║           │  ║ 主灯║  ║ 空调║  ║ 窗帘║  ║ 安防║  ║ 场景║  ║ 能耗║  ║ 音乐║  ║ ···  ║                    │  ║
║           │  ║  ON ║  ║ OFF║  ║  ON ║  ║外出 ║  ║    ║  ║0.8k║  ║ ▶  ║  ║+12  ║                    │  ║
║           │  ╚════╝  ╚════╝  ╚════╝  ╚════╝  ╚════╝  ╚════╝  ╚════╝  ╚════╝                    │  ║
║           └──────────────────────────────────────────────────────────────────────────────────────┘  ║  y=1000
║                                                                                                      ║  y=1080
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝
  x=0                                            x=960                                          x=1920
```

**Zone coordinates — Ambient state:**

| Zone | x | y | w | h | Transparent? |
|------|---|---|---|---|---|
| StatusAnchor | 24 | 24 | 320 | 64 | Semi (rgba 0,0,0,0.68) |
| BottomDock | 120 | 892 | 1680 | 128 | Glass (rgba 8,8,12,0.78) + blur-sim |
| Entire rest of screen | — | — | — | — | Fully transparent |

**Protected zone check (ambient state):**
- StatusAnchor: y=[24,88] — above protected y=[360,720]. ✓
- BottomDock: y=[892,1020] — below protected y=[360,720]. ✓
- No other elements. ✓

---

### B.2 ASCII Layout — Device Panel (Summoned State)

Triggered by: Enter on a dock capsule, or voice "查看设备", or gesture.
Panel rises from the dock over 350ms. Auto-dismisses after 8s idle.

```
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗  y=0
║                                                                                                      ║
║  ┌─ STATUS ANCHOR ────────────────────────────────────┐                                             ║  y=24
║  │  ◈ 23:55  │  🌡24.2°  💧54%  ⚡727W  │  ●WiFi ●BLE│                                             ║
║  └────────────────────────────────────────────────────┘                                             ║
║                                                                                                      ║
║              ╔═════════════════════════════════════════════════════════════════╗                     ║  y=200
║              ║                                                                 ║                     ║
║              ║   DEVICE PANEL — 1200×600  centered (x=360,y=200)              ║                     ║
║              ║   rgba(8,8,12,0.82)  border-radius 32px                        ║                     ║
║              ║                                                                 ║                     ║
║              ║   [◉ 主灯  80%]  [○ 空调  26°C]  [◉ 窗帘  全开]              ║                     ║
║              ║   [◉ 扫地机 ]   [○ 电视      ]   [◉ 床头灯 60%]              ║                     ║
║              ║   [◉ 氛围灯 ]   [○ 加湿器    ]   [○ 净水器   ]               ║                     ║
║              ║   [○ 音箱   ]   [◉ 吸顶灯    ]   [○ 入户门锁]               ║                     ║
║              ║   [○ 风扇   ]   [○ 台灯      ]   [○ 书房空调]               ║                     ║
║              ║   [○ 书房灯 ]   [◉ 厨房灯    ]   [○ 卫生间灯]               ║  y=200..800          ║
║              ║                                                                 ║                     ║
║              ║   Page ●●○   Esc dismiss                                       ║                     ║
║              ╚═════════════════════════════════════════════════════════════════╝                     ║  y=800
║                                                                                                      ║
║           BOTTOM DOCK (same position, now shows which capsule is active)                             ║  y=892
║           ┌──────────────────────────────────────────────────────────────────────────────────────┐  ║
║           │  [主灯▼]  ╔════╗  ╔════╗  [安防]  [场景]  [能耗]  [音乐]  [···]                    │  ║
║           └──────────────────────────────────────────────────────────────────────────────────────┘  ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝
```

**Device panel overlaps FOV protected zone?**
- Panel: y=[200,800], x=[360,1560]
- FOV zone: x=[640,1280], y=[360,720]
- Overlap: YES — the panel intentionally covers the center (it is a summoned overlay, not ambient)
- This is acceptable: the panel is explicitly invoked, auto-dismissed, and the user is actively interacting

The critical rule is **ambient persistent UI must not occupy the center**. Summoned overlays may.

---

### B.3 What the User Sees During the 0.5s Glance

**Ambient glance target:** The bottom dock. The 3 most-important capsules are:
1. The device currently "most active" (leftmost, colored by state — green if ON)
2. 安防 capsule showing current mode ("外出" / "在家" / "已撤防")
3. 音乐 capsule showing ▶ if playing

In 0.5s the user sees: "主灯 ON — security is armed-away — music playing."
The rest of the screen is their real living room. Maximum context preservation.

**StatusAnchor** in top-left (320×64px) shows clock + temp + power.
This is always visible, never occludes center, and gives environmental context at peripheral glance.

---

### B.4 Interaction Model — All 17 Devices

**Dock capsule layout (8 slots):**

```
Slot 0: Top-priority ON device (dynamic — changes based on recent activity)
Slot 1: Second ON device
Slot 2: Curtain / window state (frequently checked)
Slot 3: 安防 — security mode text
Slot 4: 场景 — opens scene picker sheet
Slot 5: 能耗 — shows current wattage
Slot 6: 音乐 — play/pause state
Slot 7: ··· — opens full device panel (all 17)
```

**Voice access (primary, reaches all 17):**
```
"打开主灯"           → immediate action, green flash on 主灯 capsule (if in dock) or confirmation
"空调设为25度"       → immediate, capsule value updates
"查看设备"           → summons device panel
"离家模式"           → 安防 capsule updates, brief highlight
"都关了"             → bulk-off, affected capsules dim
```

**Gesture/key flow:**
1. ←/→ on dock: move focus between capsules (focus ring enlarges capsule 1.08×)
2. Enter on device capsule: summon device panel filtered to that device's detail sheet
3. Enter on ··· capsule: summon full device panel (3×6 grid, all 17 devices)
4. Inside device panel: ↑/↓/←/→ navigate tiles, Enter = detail, Esc = dismiss panel
5. Inside device detail: same as v3 RightPanel controls

**All 17 devices reachable:**
- 2 dynamic device slots always in dock
- ··· capsule opens full 3×6 panel: shows all 17 (page 1: 15 devices, page 2: rest + specials)
- Voice reaches any device by name at any time

**Auto-dismiss rules:**
- Device panel: 8s idle → opacity fade out over 400ms
- Device detail sheet: 12s idle → collapse back to panel
- Panel dismisses on Esc regardless of idle timer

---

### B.5 Visual Style

**Transparency strategy:** Maximum transparency at ambient. The background `Window` has
`background: transparent`. Only the dock (rgba 8,8,12,0.78) and StatusAnchor (rgba 0,0,0,0.68)
are dark. The device panel uses a heavier dark glass (rgba 8,8,12,0.82) — intentional, because
it is an explicitly invoked overlay the user is actively reading.

**Color palette (AR-optimized):**

```slint
global ArTheme {
    // Base surfaces
    out property <color> dock-bg:        rgba(8, 8, 12, 0.78);   // near-black glass for dock
    out property <color> panel-bg:       rgba(8, 8, 12, 0.82);   // heavier for summoned panel
    out property <color> anchor-bg:      rgba(0, 0, 0, 0.68);    // status anchor
    out property <color> capsule-idle:   rgba(255, 255, 255, 0.08); // unselected capsule bg
    out property <color> capsule-on:     rgba(52, 199, 89, 0.20);   // ON state capsule
    out property <color> capsule-focus:  rgba(0, 122, 255, 0.25);   // focused capsule
    // Text
    out property <color> text-hi:        rgba(255, 255, 255, 0.95);
    out property <color> text-lo:        rgba(255, 255, 255, 0.55);
    out property <color> text-on:        rgba(52, 199, 89, 1.0);    // green for ON
    // Borders
    out property <color> border-subtle:  rgba(255, 255, 255, 0.12);
    out property <color> border-on:      rgba(52, 199, 89, 0.45);
    out property <color> border-focus:   rgba(0, 122, 255, 0.85);
}
```

**Reused Theme tokens:** Theme.green, Theme.accent, Theme.warm, Theme.text4 — same hues,
adapted to dark-transparent context.

**Typography:**
- Dock capsule label (device name): JetBrains Mono SemiBold 30px, text-hi
- Dock capsule value (state/value): JetBrains Mono Regular 26px, text-on or text-lo
- Panel device name: JetBrains Mono SemiBold 28px, text-hi
- Panel state chip: JetBrains Mono Regular 24px, text-on or text-lo
- StatusAnchor: JetBrains Mono Medium 28px, text-hi
- All sizes ≥ 24px (26px minimum for secondary labels)

**Capsule geometry:**
- Each dock capsule: w=180px, h=96px, border-radius=48px (fully rounded)
- Gap between capsules: 16px
- Total dock width: 8 × 180 + 7 × 16 = 1552px, centered → x=184px
- Device panel tiles: 360×120px each, 3 columns, border-radius=24px

**Focus indicator:**
- Focused capsule: scale 1.08× (via w/h animation), border 3px rgba(0,122,255,0.85)
- No hover state (glove input)
- Focus ring appears in 200ms, disappears in 200ms

**Animation principles:**
- Dock capsule focus: w/h 180×96 → 194×104, 200ms, cubic-bezier(0.33,1,0.68,1)
- Panel summon: y offset 1080→200 (slide up) + opacity 0→1, 350ms, cubic-bezier(0.16,1,0.3,1)
- Panel dismiss: opacity 1→0 + y shift down 40px, 250ms, ease-in
- Capsule ON→OFF: background 200ms ease-in-out, border 200ms ease-in-out
- Status anchor text: opacity animate on data change, 300ms ease-in-out

---

### B.6 AR-Specific Tradeoffs

| What v3 had | What Option B sacrifices | Mitigation |
|---|---|---|
| All 17 devices visible at once | Ambient state shows only 2 dynamic device slots | ··· opens all 17 in panel; voice instant access |
| Named tiles for every special function | Special functions reduced to 5 dock capsules | Capsule labels show live state (e.g., "外出") |
| Room grouping via tab/page | No room grouping in dock; panel is flat list | Panel can be filtered by room via voice ("客厅的设备") |
| Persistent navigation depth | Detail accessed via panel → detail sheet (2 steps) | Voice "打开[device]" is 0 steps; dock Enter is 1 step |
| Large tile graphics (sparklines, etc.) | Capsule is just text + state color | Full detail sheet (same as v3 DeviceDetailPage) available |
| Screen-wide content | Screen is mostly empty | This is a feature — the real world is your backdrop |

---

### B.7 Implementation Cost — MEDIUM patch

**Surviving from v3:**
- `DeviceDetailPage` right-panel content — survives, used as "device detail sheet" inside panel
- Overlay components (DoorbellOverlay, TimerSheet, LockScreen) — unchanged
- WS backend — unchanged
- Data models (DeviceTileData, etc.) — survive with minor additions (dock-priority field)

**Needs rewriting:**
- `AppScaffold` → `CapsuleDockLayout` (new root, ~160 lines Slint)
- `TileGridPage` + `DeviceTile` → `DockCapsule` (compact, ~100 lines) + `DevicePanel` (summoned grid, ~150 lines)
- `StatusBar` → `StatusAnchor` (compact corner widget, ~60 lines)
- `HintBar` → removed; hints embedded in dock
- Rust focus model: grid nav → dock-focus + panel-grid nav (medium rework)

**New components needed:**
- `CapsuleDockLayout` — root scaffold
- `DockCapsule` — single pill capsule
- `DevicePanel` — summoned device grid
- `StatusAnchor` — compact corner status

**Estimate:** ~2.5 days (0.5 day scaffold, 1 day dock + capsule, 0.5 day panel, 0.5 day integration).

---

### B.8 Pseudo-Slint Snippet — `DockCapsule` Signature Component

```slint
// ui/components/dock-capsule.slint
// Option B — single glass capsule in the bottom dock.
// Glove-friendly: min 96px height, big focus ring, large text.

import { Theme } from "../theme.slint";

export component DockCapsule inherits Rectangle {
    width: 180px; height: 96px;
    border-radius: 48px;

    in property <string> label: "设备";
    in property <string> value-text: "";     // state/value line
    in property <bool>   is-on: false;
    in property <bool>   is-focused: false;
    in property <bool>   is-special: false;  // 安防/场景/能耗/音乐/···

    callback pressed();

    // Size spring on focus
    width:  is-focused ? 194px : 180px;
    height: is-focused ? 104px : 96px;
    animate width, height { duration: 200ms; easing: cubic-bezier(0.33, 1, 0.68, 1); }

    // Background
    background: is-focused
        ? rgba(0, 122, 255, 0.25)
        : is-on
            ? rgba(52, 199, 89, 0.20)
            : rgba(255, 255, 255, 0.08);
    animate background { duration: 200ms; easing: ease-in-out; }

    // Border
    border-width: is-focused ? 3px : 1px;
    border-color: is-focused
        ? rgba(0, 122, 255, 0.85)
        : is-on
            ? rgba(52, 199, 89, 0.45)
            : rgba(255, 255, 255, 0.12);
    animate border-width, border-color { duration: 200ms; easing: ease-out; }

    // Labels
    VerticalLayout {
        alignment: center;
        spacing: 4px;
        padding-left: 20px; padding-right: 20px;

        Text {
            text: label;
            font-family: "JetBrains Mono";
            font-size: 30px;
            font-weight: 600;
            color: rgba(255, 255, 255, 0.95);
            horizontal-alignment: center;
            overflow: elide;
        }

        if value-text != "" : Text {
            text: value-text;
            font-family: "JetBrains Mono";
            font-size: 26px;
            color: is-on ? rgba(52, 199, 89, 1.0) : rgba(255, 255, 255, 0.55);
            horizontal-alignment: center;
            animate color { duration: 350ms; easing: ease-in-out; }
        }
    }

    // Subtle inner top highlight (glass illusion without drop-shadow)
    Rectangle {
        x: 16px; y: 4px;
        width: parent.width - 32px; height: 2px;
        border-radius: 1px;
        background: rgba(255, 255, 255, 0.18);
    }

    cache-rendering-hint: !is-focused;
}
```

---

### B.9 Detailed ASCII Art Mockup

```
1920 × 1080 — OPTION B: BOTTOM CAPSULE DOCK — Ambient State
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
┌─────────────────────┐
│ ◈ 23:55  🌡24.2° ⚡727W │   ←── StatusAnchor  rgba(0,0,0,0.68)  320×64  top-left, y=24
└─────────────────────┘

░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
░                                                                                                           ░
░                              TRANSPARENT PASS-THROUGH                                                    ░
░                              User sees real-world room                                                    ░
░                                                                                                           ░
░            ┌─────────────────────────────────────────────────────────┐                                   ░
░            │          FOV PROTECTED ZONE  640×360                    │                                   ░
░            │          No persistent UI.                              │                                   ░
░            └─────────────────────────────────────────────────────────┘                                   ░
░                                                                                                           ░
░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 BOTTOM DOCK  rgba(8,8,12,0.78)  h=128  centered  1680×128  y=892
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 ╔══════════╗  ╔══════════╗  ╔══════════╗  ╔══════════╗  ╔══════════╗  ╔══════════╗  ╔══════════╗  ╔═════╗
 ║  主灯    ║  ║  空调    ║  ║  窗帘    ║  ║  安防    ║  ║  场景    ║  ║  能耗    ║  ║  音乐    ║  ║ ··· ║
 ║  ON 80%  ║  ║  OFF     ║  ║  ON 全开 ║  ║  外出    ║  ║          ║  ║  0.8kWh  ║  ║   ▶      ║  ║ +12 ║
 ╚══════════╝  ╚══════════╝  ╚══════════╝  ╚══════════╝  ╚══════════╝  ╚══════════╝  ╚══════════╝  ╚═════╝
   w=180 h=96  border-r=48  green border  blue border(focused)  gray border(idle)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  [When "···" Enter or "查看设备" voice]  →  Device panel slides up from dock:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
              ╔═══════════════════════════════════════════════════════════════╗  y=200
              ║  设备面板  (1200×600)  rgba(8,8,12,0.82)  border-r=32       ║
              ║                                                               ║
              ║  [◉ 主灯 80%]   [○ 空调 OFF]   [◉ 窗帘 全开]              ║
              ║  [◉ 扫地机 运行] [○ 电视 OFF]   [◉ 床头灯 60%]             ║
              ║  [◉ 氛围灯 彩色] [○ 加湿器 OFF] [○ 净水器 OFF]             ║
              ║  [○ 音箱 OFF]   [◉ 吸顶灯 ON]  [○ 入户门锁 OFF]           ║
              ║  [○ 风扇 OFF]   [○ 台灯 OFF]   [○ 书房空调 OFF]            ║
              ║  [○ 书房灯 OFF] [◉ 厨房灯 ON]  [○ 卫生间灯 OFF]           ║
              ║                                                               ║
              ║  ● ○  第1/2页          Esc 关闭  ←→↑↓ 选择  Enter 详情   ║
              ╚═══════════════════════════════════════════════════════════════╝  y=800
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

---

---

## Option C: Ambient Corners + Conjured Grid

### Tagline
**"Four persistent micro-pills in the corners; full grid conjured by gesture, vanishes in 5s."**

Snap Spectacles + HoloLens Fluent aesthetic. In ambient state, four tiny status pills live in
the screen corners — absolutely minimal. When the user wants to interact, a single gesture
conjures the full 6×3 device grid (like v3 but AR-adapted: dark background, transparent-black
cards, large text). The grid auto-vanishes after 5s idle. When it is visible the user browses
exactly like v3 but without center-FOV pressure. When it is gone, the world is clean.

---

### C.1 ASCII Layout — Ambient (Corner Pills Only)

```
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗  y=0
║  ┌────────────────────────┐                               ┌─────────────────────────────────────┐  ║
║  │ ◈ 23:55  周一          │                               │  ● WiFi  ● BLE  ● EC  [ASR]         │  ║  y=16
║  └────────────────────────┘                               └─────────────────────────────────────┘  ║  y=68
║   (top-left anchor, 320×52)                                (top-right anchor, 440×52)              ║
║                                                                                                      ║
║                                                                                                      ║
║                                                                                                      ║
║                          FULLY TRANSPARENT PASS-THROUGH                                             ║
║                          ┌─────────────────────────────────────────────┐                            ║
║                          │  FOV PROTECTED ZONE  640×360               │                            ║
║                          │  (empty)                                     │                            ║
║                          └─────────────────────────────────────────────┘                            ║
║                                                                                                      ║
║                                                                                                      ║
║  ┌──────────────────────────────┐                         ┌───────────────────────────────────┐    ║
║  │  🌡24.2°  💧54%  ⚡727W      │                         │  ◉ 主灯 80%  · 已开启 3 设备      │    ║  y=1012
║  └──────────────────────────────┘                         └───────────────────────────────────┘    ║  y=1064
║   (bottom-left, 360×52)                                    (bottom-right, 440×52)                   ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝  y=1080
```

**Zone coordinates — Ambient state:**

| Zone | x | y | w | h | Notes |
|------|---|---|---|---|---|
| TopLeft pill | 16 | 16 | 320 | 52 | Clock + date |
| TopRight pill | 1464 | 16 | 440 | 52 | Connectivity + ASR |
| BottomLeft pill | 16 | 1012 | 360 | 52 | Sensors (temp/hum/power) |
| BottomRight pill | 1464 | 1012 | 440 | 52 | Top active device summary |

**Protected zone check (ambient):**
- All pills are at corners: y≤68 or y≥1012, x≤456 or x≥1464
- FOV protected zone: x=[640,1280] y=[360,720]
- No pill overlaps the protected zone. ✓
- The center and vast majority of the screen is empty. ✓

---

### C.2 ASCII Layout — Conjured Grid (5s Active Window)

Summoned by: gesture button press / voice "展开" / any directional key.
Auto-vanishes: 5s after last interaction (opacity fade 400ms).
The grid overlays the screen but is dark-transparent — the world still shows through the cards.

```
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗  y=0
║  [◈ 23:55 周一]                                           [● WiFi ● BLE ● EC  [ASR]]              ║  y=16..68
║                                                                                                      ║
║  ┌──────────────────────────────────────── CONJURED GRID ─────────────────────────────────────────┐ ║  y=80
║  │                                                                                                  │ ║
║  │  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗                                  │ ║  row 0
║  │  ║ 主灯 ║  ║ 空调 ║  ║ 窗帘 ║  ║ 电视 ║  ║ 扫地机║  ║ 床头灯║                                  │ ║  y=92
║  │  ║  ON  ║  ║  OFF ║  ║  ON  ║  ║  OFF ║  ║  ON  ║  ║  ON  ║                                  │ ║
║  │  ║  80% ║  ║      ║  ║ 全开 ║  ║      ║  ║ 运行 ║  ║  60% ║                                  │ ║
║  │  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝                                  │ ║  y=372
║  │                                                                                                  │ ║
║  │  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗                                  │ ║  row 1
║  │  ║ 氛围灯║  ║ 加湿器║  ║ 吸顶灯║  ║ 安防 ║  ║ 场景 ║  ║ 能耗 ║                                  │ ║  y=396
║  │  ║  ON  ║  ║  OFF ║  ║  OFF ║  ║ SPEC ║  ║ SPEC ║  ║ SPEC ║                                  │ ║
║  │  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝                                  │ ║  y=676
║  │                                                                                                  │ ║
║  │  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗  ╔══════╗                                  │ ║  row 2
║  │  ║ 音乐 ║  ║ 活动 ║  ║ 自动化║  ║ 净水器║  ║ 入户  ║  ║ 传感器║                                  │ ║  y=700
║  │  ║ SPEC ║  ║ SPEC ║  ║ SPEC ║  ║  OFF ║  ║ 门锁  ║  ║ SPEC ║                                  │ ║
║  │  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝  ╚══════╝                                  │ ║  y=980
║  │                                                                                                  │ ║
║  │  ●●○  第1/2页  ← → 翻页  ↑↓←→ 选择  Enter 进入  Esc 关闭    5s后自动消失                    │ ║
║  └──────────────────────────────────────────────────────────────────────────────────────────────────┘ ║  y=1080
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝
```

**Conjured grid geometry (adapted from v3 but AR-tuned):**

| Property | v3 value | Option C value | Reason |
|---|---|---|---|
| Tile size | 280×280px | 260×260px | Slightly smaller to allow more breathing room per tile |
| Tile gap | 24px | 28px | More air reduces visual density |
| Grid margin X | 60px | 80px | More breathing room from edge |
| Columns | 6 | 6 | Same — 6 cols still fit at 260+28 col width |
| Rows | 3 | 3 | Same |
| Tile border-radius | 28px | 28px | Same |
| Tile background | rgba(255,255,255,0.62) cream | rgba(0,0,0,0.72) dark glass | AR transparency |
| Text color | dark (#1C1C1E) | white rgba(255,255,255,0.95) | Invert for dark bg |
| ON state tint | green over cream | green over dark | rgba(52,199,89,0.18) on dark |

Grid coordinates in conjured state:
```
GRID_TOP      = 80px   (below corner pills at y=68)
GRID_BOTTOM   = 980px  (above corner pills at y=1012)
GRID_HEIGHT   = 900px
TILE_W        = 260px
TILE_H        = 260px
TILE_GAP      = 28px
GRID_MARGIN_X = 80px
COLS          = 6
ROWS          = 3
TILES_PER_PAGE = 18

col_span = 260 + 28 = 288
6 cols: 6×260 + 5×28 = 1560 + 140 = 1700, margins: 2×80 = 160 → total: 1860 < 1920 ✓
row_span = 260 + 28 = 288
3 rows: 3×260 + 2×28 = 780 + 56 = 836 → fits in 900px GRID_HEIGHT ✓

tile.x = 80 + col * 288
tile.y = 80 + row * 288
```

**Protected zone vs grid (conjured state):**
- Grid occupies x=[80,1840], y=[80,980] — yes, this covers the FOV protected zone
- This is acceptable: the grid is CONJURED (user-initiated, explicitly active)
- The grid auto-vanishes — it is not persistent UI occupying the center
- Tiles in the protected zone (cols 1–4, rows 1–2) are slightly dimmed (opacity 0.85) as a
  soft visual cue that they are in the optical sweet spot — not a hard restriction

---

### C.3 What the User Sees During the 0.5s Glance

**Ambient glance (no grid summoned):** The bottom-right pill.

```
[◉ 主灯 80%  · 已开启 3 设备]
```

This shows: the most important active device + count of devices currently on.
In 0.5s: "main light is on, 3 devices active." That is enough context to decide whether to
summon the grid or continue with the current environment.

**Grid glance (first 0.5s after conjuring):** Row 0 — the 6 most important devices.
Because v3's on-first sorting is preserved, the top row shows all currently-ON devices first.
User sees green-lit tiles in row 0 at a glance; gray tiles = off.

---

### C.4 Interaction Model — All 17 Devices

**Ambient → Grid summon:**
- Any directional key, gesture button, or voice "展开" → grid conjures in 300ms
- Grid persists for 5s after last interaction, then fades out
- While grid is visible, interaction is identical to v3 grid navigation

**Voice access (works in both ambient and conjured states):**
```
"打开主灯"          → immediate, if grid visible: brief flash on 主灯 tile
"所有灯关掉"         → bulk action, confirmation in bottom-right pill text
"离家模式"           → scene activates, bottom-right pill shows "离家 ✓"
"展开"/"打开面板"    → summon grid
"收起"/"关闭面板"    → dismiss grid
```

**Grid navigation (conjured state — identical to v3):**
- ←/→/↑/↓: navigate tiles (same Rust FocusState logic)
- Enter: push DeviceDetailPage (same as v3, slides in from right)
- Esc: pop detail → back to grid → if grid idle, dismiss
- PageDown/PageUp: flip grid pages
- Grid idle 5s: fade out → ambient state (corner pills only)

**All 17 devices:**
- Page 1: 18 tiles (up to 17 devices + 1 special, or 12 devices + 6 special tiles)
- Page 2: remaining devices + all special tiles
- Voice: instant access to any device regardless of grid state
- The grid is exactly v3's navigation model — the user already knows it

**Idle timer implementation (Rust side):**
```rust
// Every user interaction resets the idle timer.
// slint::Timer fires after 5000ms, sets grid-visible = false.
// Slint animates opacity 1→0 over 400ms on grid-visible change.
let idle_timer = slint::Timer::default();
idle_timer.start(TimerMode::SingleShot, Duration::from_millis(5000), move || {
    ui.set_grid_visible(false);
});
// Reset on any GestureKind event:
fn on_gesture(state: &mut AppState, gesture: GestureKind) {
    state.idle_timer.restart();  // restart 5s countdown
    // ... dispatch gesture normally
}
```

---

### C.5 Visual Style

**Transparency strategy (two-mode):**

*Ambient mode:* Corner pills are `rgba(0,0,0,0.72)` — sharp, minimal. The rest of the screen
is `background: transparent`. Maximum pass-through.

*Conjured mode:* The grid overlay is `rgba(0,0,0,0.55)` full-screen backdrop (applied to a
single large Rectangle behind all tiles), with individual tile backgrounds `rgba(0,0,0,0.72)`.
The user can still see the real world as a dark-tinted layer behind the tiles — AR is not
fully blocked. This is intentional: the grid is a temporary workspace, not a wall.

**Color palette (AR dark-inverted palette):**

```slint
// Option C tokens — dark-inverted version of existing Theme palette
// Background and text values inverted; accent colors preserved

// Tile backgrounds (dark glass — AR transparent)
out property <color> ar-tile-idle:    rgba(0, 0, 0, 0.72);
out property <color> ar-tile-on:      rgba(8, 28, 12, 0.80);   // very dark green tint
out property <color> ar-tile-focused: rgba(0, 16, 48, 0.88);   // very dark blue tint
out property <color> ar-tile-special: rgba(4, 4, 8, 0.80);     // near-black

// Grid backdrop (semi-transparent scrim)
out property <color> ar-grid-scrim:   rgba(0, 0, 0, 0.55);

// Corner pill background
out property <color> ar-pill-bg:      rgba(0, 0, 0, 0.72);

// Text (inverted — white on dark)
out property <color> ar-text1:  rgba(255, 255, 255, 0.95);
out property <color> ar-text2:  rgba(255, 255, 255, 0.72);
out property <color> ar-text3:  rgba(255, 255, 255, 0.50);
out property <color> ar-text4:  rgba(255, 255, 255, 0.30);

// Accents — same hues as Theme, lighter for dark backgrounds
out property <color> ar-accent: rgba(64, 156, 255, 1.0);    // brighter blue for dark bg
out property <color> ar-green:  rgba(80, 220, 110, 1.0);    // brighter green for dark bg
out property <color> ar-warm:   rgba(255, 160, 60, 1.0);    // brighter orange
out property <color> ar-purple: rgba(195, 100, 255, 1.0);   // brighter purple
out property <color> ar-teal:   rgba(100, 220, 255, 1.0);   // brighter teal

// Focus ring
out property <color> ar-focus-ring: rgba(64, 156, 255, 0.90);
out property <color> ar-focus-glow: rgba(64, 156, 255, 0.12);
```

**Typography:**
- Corner pills: JetBrains Mono Medium 28px, ar-text1
- Grid tile device name: JetBrains Mono SemiBold 32px (up from v3's 18px — critical for AR legibility)
- Grid tile state text: JetBrains Mono Regular 26px, ar-text2
- Grid tile room hint: JetBrains Mono Regular 22px, ar-text3
- Grid tile value: JetBrains Mono Medium 26px, ar-text2
- Type chip text: JetBrains Mono Regular 20px (up from v3's 10px)

**Focus indicator (glove-friendly):**
```
Focused tile:
  - border: 4px rgba(64,156,255,0.9)
  - background: ar-tile-focused (dark blue tint)
  - scale: w/h +12px (261→278px effective visual)
  - glow behind tile: rgba(64,156,255,0.12), 32px bleed
Non-focused tiles while focus active: opacity 0.80
```

**Animation principles:**
- Grid conjure: opacity 0→1 + y-offset -24→0, 300ms, cubic-bezier(0.16,1,0.3,1) — fast pop
- Grid dismiss: opacity 1→0 + y-offset 0→+16, 400ms, ease-in
- Corner pill data update: opacity 0.6→1.0 cross-fade, 300ms, ease-in-out
- Tile focus: w/h animate 260→272, 200ms, cubic-bezier(0.33,1,0.68,1)
- ON/OFF toggle: background animate, 350ms ease-in-out
- Page flip: x-offset slide, 500ms cubic-bezier(0.16,1,0.3,1) (same as v3)
- Detail page: slide from right, 400ms cubic-bezier(0.16,1,0.3,1) (same as v3)

---

### C.6 AR-Specific Tradeoffs

| What v3 had | What Option C sacrifices | Mitigation |
|---|---|---|
| Always-visible device grid | Grid is summoned on demand; at rest only 4 pills visible | Voice is always available; summoning is 1 key/gesture; grid looks identical once up |
| Pastel cream/mint aesthetic | Dark-inverted tiles — different visual language | Dark tiles are legible on transparent AR; the aesthetic shift is the entire point |
| Persistent navigation (no time pressure) | 5s idle timer adds pressure | Timer resets on any interaction; voice doesn't need the grid; power users rarely idle |
| Small text (10-18px) acceptable for static display | Must use ≥22px minimum throughout | Larger text means fewer characters per tile — names need abbreviation strategy (Rust side: truncate at 5 CJK chars) |
| Dense 280×280 tile with rich content | Tiles carry less content at 260×260 with 32px text | The information density is still much higher than Options A/B; it's a real grid, just dark |
| Opaque background (always readable) | Grid scrim dims real world to ~45% | User explicitly chose to conjure grid; the dimming is accepted cost of a full-screen overlay |

---

### C.7 Implementation Cost — SMALL-MEDIUM patch

This is the lowest-risk option. The v3 grid logic survives almost entirely. Changes are
concentrated in visual tokens and the conjure/dismiss mechanism.

**Surviving from v3 — mostly intact:**
- `AppScaffold` — survives with modifications to background and grid-visible logic
- `TileGridPage` — survives; x/y/tile math mostly unchanged (minor size adjustments)
- `DeviceTile` — survives with visual token swap (light→dark palette) and text size bumps
- `DeviceDetailPage` — survives entirely (still dark-glass style in detail)
- All overlay components — unchanged
- Rust FocusState — unchanged
- WS backend — unchanged

**Changes needed:**
- `AppScaffold`: add `grid-visible` property; add CornerPill components; window background → transparent
- `DeviceTile`: swap color tokens (cream→dark), increase text sizes (text-lg 18→32px, text-sm 12→26px)
- New `CornerPill` component: 4 instances, ~60 lines Slint
- New `GridScrim` Rectangle: behind tile grid, rgba(0,0,0,0.55), opacity animates with grid-visible
- Rust side: add 5s idle timer to manage grid-visible property
- Theme: add ar-* token block (or apply overrides without modifying Theme.slint)

**Estimate:** ~1.5 days (0.5 day token/text-size sweep, 0.5 day corner pills + scrim, 0.5 day idle timer + integration).

---

### C.8 Pseudo-Slint Snippet — `ConjuredGridScaffold` Root Window

```slint
// ui/conjured-grid-scaffold.slint
// Option C root scaffold — corner pills ambient + conjured dark grid.
// Minimal change from v3 AppScaffold; adds grid-visible gate and corner pills.

import { Theme }         from "theme.slint";
import { CornerPill }    from "components/corner-pill.slint";
import { ArTileGrid }    from "ar-tile-grid.slint";      // v3 TileGridPage, dark-palette variant
import { DeviceDetailPage } from "device-detail-page.slint";  // unchanged from v3

export component ConjuredGridScaffold inherits Window {
    width: 1920px; height: 1080px;
    background: transparent;    // OLED pass-through / X11 desktop shows through
    no-frame: true;
    default-font-family: "JetBrains Mono";

    in property <bool>   grid-visible: false;
    in property <int>    nav-context: 0;        // 0=grid, 1=detail (same as v3)
    in property <int>    current-page: 0;
    in property <int>    page-count: 1;
    in property <int>    focused-index: 0;
    in property <[DeviceTileData]> tiles;

    // Corner status data
    in property <string> clock-text: "00:00";
    in property <string> weekday-text: "—";
    in property <string> sensor-text: "—°C  —%  —W";  // pre-formatted by Rust
    in property <string> connectivity-text: "●WiFi ●BLE ●EC";
    in property <string> asr-text: "";
    in property <string> active-summary: "";  // e.g. "主灯 ON · 3 设备开启"

    callback tile-selected(int);
    callback tile-toggled(int);
    callback navigate-back();
    callback summon-grid();     // Rust calls set_grid_visible(true) + reset idle timer
    callback dismiss-grid();    // Rust calls set_grid_visible(false)

    // ── Semi-transparent grid scrim (behind tiles, above pass-through)
    scrim := Rectangle {
        x: 0; y: 0; width: 1920px; height: 1080px;
        background: rgba(0, 0, 0, 0.55);
        opacity: grid-visible && nav-context == 0 ? 1.0 : 0.0;
        animate opacity { duration: grid-visible ? 300ms : 400ms; easing: ease-in-out; }
    }

    // ── Corner pills — always present, minimal
    // Top-left: clock + date
    CornerPill {
        x: 16px; y: 16px;
        text: root.clock-text + "  " + root.weekday-text;
        visible: true;
    }

    // Top-right: connectivity + ASR
    CornerPill {
        x: 1920px - self.width - 16px; y: 16px;
        text: root.connectivity-text + (root.asr-text != "" ? "  [" + root.asr-text + "]" : "");
    }

    // Bottom-left: sensors
    CornerPill {
        x: 16px; y: 1080px - self.height - 16px;
        text: root.sensor-text;
    }

    // Bottom-right: active device summary
    CornerPill {
        x: 1920px - self.width - 16px; y: 1080px - self.height - 16px;
        text: root.active-summary != "" ? root.active-summary : "全部关闭";
    }

    // ── Conjured dark tile grid
    ArTileGrid {
        x: 80px; y: 80px;
        width: 1760px; height: 900px;
        tiles: root.tiles;
        focused-index: root.focused-index;
        current-page: root.current-page;

        // Slide-in pop from slightly above
        y: grid-visible ? 80px : 104px;
        opacity: grid-visible && nav-context == 0 ? 1.0 : 0.0;
        animate opacity { duration: grid-visible ? 300ms : 400ms;
                          easing: grid-visible ? cubic-bezier(0.16, 1, 0.3, 1) : ease-in; }
        animate y       { duration: grid-visible ? 300ms : 400ms;
                          easing: grid-visible ? cubic-bezier(0.16, 1, 0.3, 1) : ease-in; }

        tile-selected(i) => { root.tile-selected(i); }
        tile-toggled(i)  => { root.tile-toggled(i);  }
    }

    // ── HintBar (appears only while grid is visible)
    Rectangle {
        x: 0; y: 1040px; width: 1920px; height: 40px;
        background: rgba(0, 0, 0, 0.72);
        opacity: grid-visible && nav-context == 0 ? 1.0 : 0.0;
        animate opacity { duration: 300ms; easing: ease-in-out; }
        Text {
            x: 60px; y: 0; height: 40px;
            text: "←→ 翻页  ↑↓←→ 选择  Enter 进入  Esc 关闭  [" + root.current-page + "/" + root.page-count + "]";
            font-size: 22px;
            color: rgba(255, 255, 255, 0.70);
            vertical-alignment: center;
        }
    }

    // ── Detail page (same as v3, dark glass style)
    detail-page := DeviceDetailPage {
        x: nav-context == 1 ? 0px : 1920px;
        y: 0;
        width: 1920px; height: 1080px;
        animate x { duration: nav-context == 1 ? 400ms : 350ms;
                    easing: nav-context == 1 ? cubic-bezier(0.16,1,0.3,1)
                                             : cubic-bezier(0.55,0,1,0.45); }
    }

    FocusScope { width: 1920px; height: 1080px; key-pressed(e) => EventResult.accept }
}
```

---

### C.9 Detailed ASCII Art Mockup

```
1920 × 1080 — OPTION C: AMBIENT CORNERS + CONJURED GRID
════════════════════════════════════════════════════════════════════════════════════════════════════════
AMBIENT STATE (grid not summoned):
════════════════════════════════════════════════════════════════════════════════════════════════════════
[◈ 23:55  周一 6月1日      ]                              [● WiFi  ● BLE  ● EC  [ASR已停止]]
                                                               (corner pills, y=16, h=52, dark glass)

░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░
░                                                                                                     ░
░                             ENTIRE SCREEN IS TRANSPARENT                                            ░
░                             Real world shows through the lens                                       ░
░                             ┌──────────────────────────────────┐                                   ░
░                             │  FOV PROTECTED — empty always    │                                   ░
░                             └──────────────────────────────────┘                                   ░
░                                                                                                     ░
░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░

[🌡24.2°C  💧54%  ⚡727W   ]                              [◉ 主灯 80%  ·  已开启 3 设备  ]
                                                               (bottom-right: glanceable device summary)

════════════════════════════════════════════════════════════════════════════════════════════════════════
CONJURED STATE (after key press / voice "展开" / 300ms appearance):
════════════════════════════════════════════════════════════════════════════════════════════════════════
[◈ 23:55  周一]                                           [● WiFi ● BLE ● EC]
                       ████ DARK SCRIM rgba(0,0,0,0.55) — real world dimmed ████

  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗   row 0
  ║  💡 主灯  ║  ║  ❄ 空调   ║  ║  🪟 窗帘  ║  ║  📺 电视  ║  ║  🤖 扫地机║  ║  💡 床头灯║   y=80
  ║  ON · 80% ║  ║  OFF      ║  ║  ON · 全开║  ║  OFF      ║  ║  ON · 运行║  ║  ON · 60% ║
  ║  客厅     ║  ║  客厅     ║  ║  客厅     ║  ║  客厅     ║  ║  客厅     ║  ║  卧室     ║
  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝   y=340
  tile 260×260   dark glass bg  green-tinted   gray tiles     green-tinted   green-tinted
  rgba(0,0,0,.72) border-r=28   for ON state   for OFF        ON state       ON state

  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗   row 1
  ║ ✨ 氛围灯 ║  ║  💧 加湿器║  ║  💡 吸顶灯║  ║  🛡 安防  ║  ║  🎭 场景  ║  ║  ⚡ 能耗  ║   y=368
  ║  ON · 彩色║  ║  OFF      ║  ║  OFF      ║  ║  外出模式 ║  ║  2 个场景 ║  ║  0.8 kWh  ║
  ║  卧室     ║  ║  卧室     ║  ║  书房     ║  ║  [特殊]   ║  ║  [特殊]   ║  ║  [特殊]   ║
  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝   y=628

  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗  ╔═══════════╗   row 2
  ║  🎵 音乐  ║  ║  📋 活动  ║  ║  🤖 自动化║  ║  💧 净水器║  ║  🔐 入户锁║  ║  📡 传感器║   y=656
  ║  正在播放 ║  ║  5 条记录 ║  ║  3 条规则 ║  ║  OFF      ║  ║  已上锁   ║  ║  GPS在线  ║
  ║  [特殊]   ║  ║  [特殊]   ║  ║  [特殊]   ║  ║  厨房     ║  ║  入户     ║  ║  [特殊]   ║
  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝  ╚═══════════╝   y=916

  [●●○  第1/2页  ←→ 翻页  ↑↓←→ 选择  Enter 进入  Esc 关闭]        ← HintBar y=1040 rgba(0,0,0,0.72)

[🌡24.2° ⚡727W]                                           [◉ 主灯 80% · 已开启 3 设备]

Legend: ║ = dark-glass tile border  │  ╔╗╚╝ = tile corners  │  Bold text = 32px SemiBold
        ON tiles: rgba(8,28,12,0.80) bg + green border  │  OFF tiles: rgba(0,0,0,0.72) + gray border
        FOV zone tiles (row 1 cols 1-4): opacity 0.85 soft dim (optical sweet-spot cue, not blocked)
```

---

---

## Cross-Option Comparison

### Layout Topology by Option

```
         x=0     x=280    x=640   x=960   x=1280   x=1640   x=1920
y=0      ├───────────────────────────────────────────────────────────┤
         │                                                           │
y=80     │  A: [LEFT BAND 280px]  CLEAR  [RIGHT BAND 280px]        │
         │  B: [STATUS ANCHOR]    CLEAR                             │
         │  C: [CORNER PILL]      CLEAR              [CORNER PILL]  │
         │                                                           │
y=360    │  ┌────────────────────────────────────────────────────┐  │
         │  │  FOV PROTECTED ZONE  640×360  (empty in ambient)  │  │
y=720    │  └────────────────────────────────────────────────────┘  │
         │                                                           │
y=920    │  A: BOTTOM STRIP (chips)                                 │
         │  B: BOTTOM DOCK (capsules)                               │
         │  C: [CORNER PILL]                         [CORNER PILL]  │
y=1080   ├───────────────────────────────────────────────────────────┤
```

### Central FOV Compliance

| Option | FOV zone (ambient) | FOV zone (active) | Compliant? |
|---|---|---|---|
| v3 current | Dense tile grid fills center | N/A | FAIL |
| A Edge-Halo | Fully transparent | Radial picker (ephemeral, user-summoned) | PASS |
| B Bottom Capsule | Fully transparent | Device panel (summoned, auto-dismiss 8s) | PASS |
| C Conjured Grid | Fully transparent | Full grid (tiles slightly dimmed in FOV zone, summoned) | PASS (ambient) / ACCEPTABLE (conjured) |

### Transparency by Option

```
Option A:  ████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░████████  bands opaque, center clear
           [LEFT BAND 60%]      [TRANSPARENT]      [RIGHT BAND 60%]

Option B:  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  nearly all transparent
                             [single status anchor]
           ████████████████████████████████████████████████████████  dock strip (1680×128)

Option C:  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ambient: fully transparent
           ████                                                 ████  (corner pills only)
           ████                                                 ████

           [When conjured:  55% dark scrim over full screen + tiles on top]
```

### Glanceable Information Hierarchy

| Option | 0.5s glance target | Information conveyed | AR suitability |
|---|---|---|---|
| A | Left band top row | Highest-priority device ON/OFF | High — text 32px, edge of vision |
| B | Bottom dock top 2 capsules | Top 2 devices + security mode | High — 30px text, lower visual field |
| C (ambient) | Bottom-right corner pill | Active device count + top device | Good — 28px text, corner |
| C (conjured) | Row 0 tiles | All top 6 devices ON/OFF state | Good — 32px text, full grid |

### Device Discoverability

| Option | Devices visible always | Devices in 1 step | Devices in 2 steps | Voice |
|---|---|---|---|---|
| A | 12 (bands) | +5 (radial picker) | — | All 17 |
| B | 2 (dock dynamic slots) | +17 (··· panel) | — | All 17 |
| C | 0 (ambient); 18 (conjured p1) | +remaining p2 | — | All 17 |

### Input Model Fit for AR Gloves

| Requirement | A Edge-Halo | B Bottom Capsule | C Conjured Grid |
|---|---|---|---|
| Min tap target | Band row 80-96px | Capsule 96px tall, 180px wide | Tile 260×260px |
| Focus visibility | Left 4px accent bar, high contrast | 3px border + scale + bg | 4px border + glow, high contrast |
| One-direction nav | ↑↓ within band | ←→ in dock | ←→↑↓ in grid |
| Voice coverage | Full | Full | Full |
| Glove mis-press tolerance | High (rows are large) | High (capsules are large) | Medium (tiles are 260px — fine) |

---

## Existing Component Reuse Map

| v3 Component | Option A | Option B | Option C |
|---|---|---|---|
| `AppScaffold` | Major rewrite → `EdgeBandLayout` | Moderate rewrite → `CapsuleDockLayout` | Minor mod → `ConjuredGridScaffold` |
| `StatusBar` | → `TopStrip` (80px, dark) | → `StatusAnchor` (corner, 320×64) | → 4 `CornerPill` components |
| `TileGridPage` | Retired | Retired (→ `DevicePanel`) | Survives → `ArTileGrid` (token swap) |
| `DeviceTile` | Retired → `BandRow` | Retired → `DevicePanel` mini-tile | Survives with token/size changes |
| `HintBar` | Retired → bottom strip chips | Retired → embedded in dock | Survives as grid-conditional |
| `DeviceDetailPage` | Survives (as overlay panel) | Survives (as sheet within panel) | Survives unchanged |
| `GlassCard` | Not used directly | Capsule uses same pattern | Tile uses dark variant |
| All Overlays (Doorbell, Timer, etc.) | Unchanged | Unchanged | Unchanged |
| WS backend | Unchanged | Unchanged | Unchanged |
| Rust FocusState | Major rework (band model) | Medium rework (dock + panel) | Minor rework (add idle timer) |

---

## Performance Notes (All Options — Mali BXM)

All options maintain the existing Mali BXM constraints from the v3 spec:

- No `drop-shadow-blur > 0` on any element (fillrate killer on Mali G52/BXM)
- No `linear-gradient` on tile/band backgrounds — flat `rgba()` only
- No `clip: true` on scrolling containers
- `cache-rendering-hint: true` on static elements (corner pills, idle band rows, dock capsules)

**Option A specific:** BandColumn rows are small (280×80px each). 12 rows × 280×80 = 2.7MB GPU.
Minimal versus v3's 18 tiles × 280×280 = 5.6MB. Better.

**Option B specific:** DockCapsule (180×96) × 8 = negligible texture cost. DevicePanel (1200×600)
is summoned only when needed; can be cached as one texture when not animating.

**Option C specific:** Same GPU cost as v3 when conjured (18 tiles × 260×260 ≈ 5.1MB). When
ambient (corner pills only) the GPU cost drops to near-zero. Average cost over session is lower
than v3 which is always rendering the full grid.

---

## Detailed Implementation Vectors

### Option A — New Files Required

```
ui/
├── edge-band-layout.slint          (new root scaffold, ~160 lines)
├── components/
│   ├── top-strip-ar.slint          (new, ~80 lines; replaces StatusBar)
│   ├── band-column.slint           (new, ~120 lines; left/right band container)
│   ├── band-row.slint              (new, ~80 lines; single device row)
│   ├── bottom-strip-ar.slint       (new, ~100 lines; bottom chips strip)
│   ├── radial-picker.slint         (new, ~120 lines; gesture-summoned picker)
│   └── device-detail-overlay.slint (adapted from DeviceDetailPage, ~50 lines wrapper)
src/
├── focus_band.rs                   (new; band focus state machine)
└── main.rs                         (modify: use EdgeBandLayout instead of AppScaffold)
```

### Option B — New Files Required

```
ui/
├── capsule-dock-layout.slint       (new root scaffold, ~160 lines)
├── components/
│   ├── status-anchor.slint         (new, ~60 lines)
│   ├── dock-capsule.slint          (new, ~100 lines — shown in snippet above)
│   ├── device-panel.slint          (new, ~150 lines; summoned 3×6 grid)
│   └── panel-mini-tile.slint       (new, ~80 lines; compact tile in panel)
src/
├── focus_dock.rs                   (new; dock + panel focus state machine)
└── main.rs                         (modify: use CapsuleDockLayout)
```

### Option C — Modified Files Only

```
ui/
├── app-scaffold.slint              (modify: add grid-visible, window bg→transparent)
├── ar-tile-grid.slint              (new, ~50 lines; wraps TileGridPage with dark tokens)
├── components/
│   ├── corner-pill.slint           (new, ~60 lines; 4 instances)
│   └── device-tile.slint           (modify: token swap, font sizes ↑; ~30 line diff)
src/
├── main.rs                         (modify: add idle_timer for grid-visible, summon callback)
└── focus_state.rs                  (minor: add grid_visible field, reset on any gesture)
```

---

## Summary Table

| Option | Tagline | Best for | Implementation cost | Biggest AR risk |
|--------|---------|----------|--------------------|----|
| **A — Edge-Halo** | Content lives on 4 edges; center is reality | Users who rarely browse manually (voice-first households) | Large (~4 days) — new layout paradigm | 12-slot band limit: overflow devices are less discoverable without voice. Radial picker adds a new UX pattern to learn. |
| **B — Bottom Capsule** | One floating dock; everything else is reality | Maximum transparency preference; minimal persistent UI | Medium (~2.5 days) — dock + panel replaces grid | Device panel (1200×600) does overlap FOV center when summoned. Auto-dismiss 8s may frustrate users who browse slowly. |
| **C — Conjured Grid** | Corner pills ambient; full grid conjured on demand, vanishes in 5s | Users who want v3 familiarity but with AR compliance | Small (~1.5 days) — token swap + timer + corners | 5s idle timer creates time pressure for slow navigation. Dark-inverted tiles are a visual language shift from v3 pastel aesthetic (may feel unfamiliar initially). |

---

*End of document — pick Option A, B, or C. The author recommends Option C as the lowest-risk
path to AR compliance while preserving the v3 interaction model users already know.*
