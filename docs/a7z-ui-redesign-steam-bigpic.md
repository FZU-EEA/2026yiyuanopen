# A7Z AR Glasses — Smart Home UI Redesign Spec
## Steam Big Picture Style · Slint 1.8 + Skia · 1920×1080 · Mali BXM

**Version:** 2.0
**Date:** 2026-06-01
**Author:** Designer (spec for Rust+Slint implementor)
**Status:** Ready for implementation

> **v2 changelog:** Navigation flattened from 3 levels to 2 (TileGridPage ↔ DeviceDetailPage). All features from the original `smart_home_slint_a7z` UI are preserved — routed as special tiles or global chrome. BreadcrumbBar renamed StatusBar (no longer shows navigation path). Section 1 IA replaced entirely. Sections 2, 6, 7, 9, 11 rewritten. Sections 3, 4, 5, 8, 10 preserved with minor arithmetic fixes.

---

## Preface

This document fully specifies the replacement UI for `smart_home_slint_a7z`. The existing left-sidebar + room-page layout is discarded. The replacement is a full-screen tile grid navigator in the spirit of Steam Big Picture and Apple TV: bold tiles, horizontal page-flip navigation, a persistent status bar, and a hint footer — all keyboard/gesture driven, zero mouse/touch dependency.

Navigation depth is exactly **2**: a flat tile-grid page and a full-screen device-detail page. There is no room-level or category-level intermediate screen. Every feature from the original UI appears as either a **special tile** on the grid or **global chrome** always present on screen.

All design tokens come exclusively from `ui/theme.slint` as it exists today (light/pastel palette, JetBrains Mono font, iOS-system accent colors). No new tokens are introduced. Font is JetBrains Mono throughout; CJK characters render via fontconfig fallback as already configured on the A7Z system.

---

## 1. Information Architecture v2

> This section supersedes the v1 multi-level hierarchy. Section 1 from v1 is removed.

### 1.1 Navigation Model

```
TILE GRID PAGE  (Level 0 — the only "home" view)
  One flat page of device tiles arranged in a 6 × 3 grid.
  ← / → flips between pages (horizontal slide, dot indicator at bottom).
  Enter on a focused tile → push DeviceDetailPage (Level 1).
  Esc at Level 0 → no-op (or lock screen trigger, out of scope).

DEVICE DETAIL PAGE  (Level 1 — single-depth stack)
  Full-screen detail view for the focused tile's subject.
  Esc → pop back to TileGridPage (same page, same focused tile restored).
  No further nesting. Maximum depth = 1 below the grid.

OVERLAYS  (not navigation levels; float above current level)
  NotificationBanner     top-right, auto-dismiss 4 s
  DoorbellOverlay        full-screen, explicit dismiss
  TimerSheet             bottom-sheet triggered from DeviceDetailPage
  LockScreen             full-screen, idle-timer driven
  ASR overlay            top status bar extension (see Section 1.3)
```

Navigation stack is always at most `[TileGridPage, DeviceDetailPage?]`. There is never a third level.

### 1.2 Tile Grid Contents

The tile grid contains all of the following tile types, laid out in a single flat sequence in this order:

```
1.  Device tiles          — one per device across all rooms, sorted by room
                            then by on-state (on first) within each room.
2.  Scene tiles           — one per SceneData entry (no cap; they flow naturally
                            into subsequent pages).
3.  安防 tile             — one special tile (always present, opens SecurityDetailPage)
4.  能耗 tile             — one special tile (opens EnergyDetailPage)
5.  音乐 tile             — one special tile (shows current track; Enter opens MusicDetailPage)
6.  自动化 tile           — one special tile (opens AutomationsDetailPage)
7.  活动 tile             — one special tile (opens ActivityFeedDetailPage)
8.  传感器 tile           — one special tile, 2-col-wide, always last
                            (EC200U data: GPS, ASR, env metrics)
```

Special tiles are visually distinct from device tiles (see Section 3.6).

### 1.3 Global Chrome — Always-Present Elements

These elements are rendered on every screen level and are never part of the paged tile grid:

| Chrome element | Position | Content | Update rate |
|---|---|---|---|
| StatusBar | top, full-width, h=72 | Clock · Date · Sensor summary (temp/hum/power) · WiFi/BLE/EC200U status dots · ASR pill when active | Every minute (clock), every ~5 s (sensors) |
| HintBar | bottom, full-width, h=48 | Context-sensitive key hints · Page dot indicator · Page N/M label | On nav context change, on page flip |
| FamilyStrip overlay | StatusBar right cluster | Up to 4 family member presence dots (colored circles) | On presence change |

The StatusBar replaces the old BreadcrumbBar. It shows no navigation path text (no crumbs). The current context is communicated by the tile grid itself and the detail page header.

### 1.4 DeviceDetailPage Variants

When Enter is pressed on a tile, the tile's `tile-kind` property determines which detail page template is pushed:

| tile-kind | Detail page template | Primary controls |
|---|---|---|
| `device` | DeviceDetailPage | Toggle, slider/wheel, timer, "加入场景" |
| `scene` | SceneDetailPage | Scene action list, activate button |
| `security` | SecurityDetailPage | Mode selector (撤防/在家/外出), camera feed(s), motion events |
| `energy` | EnergyDetailPage | Power curve, kWh/yuan/CO₂, room bars, top device usage |
| `music` | MusicDetailPage | Play/pause, progress, title/artist |
| `automations` | AutomationsDetailPage | Automation rule list with enable toggles |
| `activity` | ActivityDetailPage | Activity feed (scrollable) |
| `sensor` | SensorDetailPage | EC200U metrics, ASR full transcript |

All detail page templates share the same two-panel layout (Section 2.3). Their left panel icon and right panel controls differ per template.

### 1.5 Feature Parity Table

Every feature present in the original `smart_home_slint_a7z` UI is mapped to its new location.

| Feature | Original location | New location | tile-kind / chrome | Action on Enter |
|---|---|---|---|---|
| Device cards (lights, AC, curtains, switches, sensors) | Main area home tab, device grid 3-col | Device tiles on TileGrid | `device` | Push DeviceDetailPage |
| Room grouping | Sidebar room list → room-selected → switches `active-room-id` | Tiles sorted by room order; room name shown as tile subtitle | — | No room level; all devices flat on grid |
| Scene list | Sidebar "场景" section, scrollable pill list | Scene tiles on TileGrid | `scene` | Push SceneDetailPage (same SceneDetailDialog adapted as full-screen detail) |
| Favorite devices strip | Home tab top row (FavoriteTile, h=96) | Favorite devices shown first in tile order (on-count sort puts them near top); no separate strip | `device` | Push DeviceDetailPage |
| Sensor strip (temp/hum/power/comfort) | Home tab sensor row h=84 | StatusBar right cluster + SensorDetailPage tile | global chrome + `sensor` tile | StatusBar always shows values; Enter on sensor tile → SensorDetailPage |
| AQ advice bar | Home tab, conditional, above sensor strip | StatusBar extension: when `aq-message` non-empty, StatusBar bottom stripe (h=16) shows colored AQ text | global chrome | None (informational) |
| Activity feed | Activity tab (ActivityRow list) | 活动 tile on TileGrid | `activity` | Push ActivityDetailPage |
| Automations | Automations tab (AutomationRow list with toggle) | 自动化 tile on TileGrid | `automations` | Push AutomationsDetailPage |
| Security page (mode selector + camera feeds + motion events) | Security tab (SecurityPage component) | 安防 tile on TileGrid | `security` | Push SecurityDetailPage |
| Energy page (power curve, kWh, room bars, top usage) | Energy tab (EnergyPage component) | 能耗 tile on TileGrid | `energy` | Push EnergyDetailPage |
| EC200U sensor hero (EcHero, EcMetric, GPS/env/accel) | Sensor tab (EcHero + GlassCard ASR transcript) | 传感器 tile (2-wide) + SensorDetailPage | `sensor` | Push SensorDetailPage showing EcHero + ASR |
| ASR overlay / live transcript | Sensor tab, ASR transcript GlassCard | StatusBar ASR pill (collapsed: shows last word; expanded: push SensorDetailPage) | global chrome | Push SensorDetailPage |
| Music player (title, artist, progress, play/pause) | Sidebar bottom MusicCard | 音乐 tile on TileGrid | `music` | Push MusicDetailPage |
| Family member presence | Sidebar bottom FamilyStrip | StatusBar right cluster: up to 4 colored presence dots | global chrome | None (visual only; no toggle from tile) |
| BLE status / FCM360 detail | Sidebar bottom StatusPill "FCM360 BLE" + BleDetailDialog | StatusBar connectivity dots: BLE dot · WiFi dot · EC200U dot; BLE dot focused → Enter opens BleDetailDialog as overlay | global chrome | Overlay (BleDetailDialog, existing component) |
| WiFi / online status | Sidebar bottom connection dot + "在线/离线" text | StatusBar connectivity dot (green/gray) | global chrome | None |
| Clock + date + greeting | Sidebar top clock block | StatusBar left cluster | global chrome | None |
| Notification banner | Overlay top-right (NotificationBanner component) | Same position, same component | global chrome overlay | Dismiss via Esc or auto |
| Doorbell overlay | Full-screen overlay (DoorbellOverlay component) | Identical — overlay above both levels | global chrome overlay | Answer/unlock/dismiss buttons |
| Lock screen | Full-screen overlay (LockScreen component, idle-timer) | Identical — overlay above both levels | global chrome overlay | Dismissed via any key |
| Device detail dialog (toggle, slider, timer, advanced) | DeviceDetailDialog overlay (show-device-dialog) | Built into DeviceDetailPage right panel | `device` detail | Controls in-page, no separate dialog |
| Timer sheet | TimerSheet overlay (open-timer-sheet callback) | Triggered from DeviceDetailPage "定时" quick-action button | detail page action | TimerSheet overlay above DeviceDetailPage |
| TV remote dialog | TvRemoteDialog overlay | Triggered from DeviceDetailPage "遥控器" advanced button | detail page action | TvRemoteDialog overlay |
| AC panel dialog | AcPanelDialog overlay | Triggered from DeviceDetailPage "高级面板" advanced button | detail page action | AcPanelDialog overlay |
| Camera dialog | CameraDialog overlay | Available via 安防 tile → SecurityDetailPage → camera-icon action | detail page action | CameraDialog overlay |
| Bottom nav bar (6 tabs) | Fixed overlay, full-width, h=64 | Removed. Tab navigation replaced by tile grid pagination. | — | Retired |
| Room bar (sidebar room list) | Sidebar scrollable RoomRow list | Retired — no room navigation level | — | Retired |
| Tab bar | RoomRow / TabBar, top of main | Retired | — | Retired |

---

## 2. Page-Level Layout

All measurements assume 1920×1080, no DPI scaling (A7Z X11 session is 1:1 pixel mapping).

### 2.1 Layout Constants

```
SCREEN_W         = 1920
SCREEN_H         = 1080

STATUS_H         = 72      // StatusBar (clock + sensors + connectivity)
FOOTER_H         = 48      // HintBar (key hints + page dots)

GRID_MARGIN_X    = 48      // left and right padding of tile grid
GRID_MARGIN_TOP  = 20      // gap between StatusBar bottom and first tile row
GRID_MARGIN_BOT  = 16      // gap between last tile row and HintBar top

// Derived:
GRID_TOP         = STATUS_H + GRID_MARGIN_TOP                    = 92
GRID_BOTTOM      = SCREEN_H - FOOTER_H - GRID_MARGIN_BOT        = 1016
GRID_HEIGHT      = GRID_BOTTOM - GRID_TOP                        = 924

TILE_W           = 280     // wider than v1 to fill 6 cols comfortably
TILE_H           = 280
TILE_GAP         = 24

// Columns: floor((1920 - 2*48 + 24) / (280 + 24)) = floor(1848/304) = 6
// 6 × 280 = 1680 + 5 × 24 = 120 → total tile span = 1800
// With margins: 1800 + 2*48 = 1896 ≤ 1920 (24px slack, distribute to margin or gap)
// Revised: use GRID_MARGIN_X = 60 to center: 2*60 + 6*280 + 5*24 = 120+1680+120 = 1920. Exact.
COLS             = 6
GRID_MARGIN_X    = 60      // revised to center 6-col grid exactly

// Rows: floor((924 + 24) / (280 + 24)) = floor(948/304) = 3
ROWS             = 3

TILES_PER_PAGE   = COLS × ROWS = 18
PAGE_COUNT       = ceil(total_tiles / 18)
```

Both navigation levels (TileGridPage and DeviceDetailPage) share the same StatusBar and HintBar chrome. Their y-coordinates and heights do not change between levels.

### 2.2 TileGridPage — ASCII Layout

```
┌──────────────────────────────────────────── 1920 ────────────────────────────────────────────────────────────────────────┐
│ ┌ STATUS BAR ─────────────────────────────────────────────── h=72 ────────────────────────────────────────────────────┐  │
│ │  px 0,0                                                                                                    1920,72  │  │
│ │  [⌂]  23:55  周一  5月31日   │  🌡24.2°  💧56%  ⚡734W  │  ● WiFi  ● BLE  ● EC200U  │  [家人 ●●●●] [ASR]  [第1/3页]│  │
│ └───────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                                                         │
│  TILE GRID  x=60, y=92, w=1800, h=924                                                                                  │
│  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                                                                │
│  │ 主灯  │ │ 空调  │ │ 窗帘  │ │ 电视  │ │ 扫地机│ │ 米家  │  row 0, y=92                                              │
│  │  ON  │ │ OFF  │ │  ON  │ │ OFF  │ │ OFF  │ │SCENE │                                                                │
│  └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘                                                                │
│  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                                                                │
│  │ 阅读  │ │ 夜灯  │ │ 安防  │ │ 能耗  │ │ 音乐  │ │ 自动化│  row 1, y=396                                             │
│  │SCENE │ │SCENE │ │SPECIAL│ │SPECIAL│ │SPECIAL│ │SPECIAL│                                                                │
│  └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘                                                                │
│  ┌──────┐ ┌──────┐ ┌────────────────────────┐ ┌──────┐ ┌──────┐                                                        │
│  │ 活动  │ │      │ │  传感器 EC200U (2-wide) │ │      │ │      │  row 2, y=700                                        │
│  │SPECIAL│ │      │ │       SPECIAL          │ │      │ │      │                                                        │
│  └──────┘ └──────┘ └────────────────────────┘ └──────┘ └──────┘                                                        │
│                                                                                                                         │
│ ┌ HINT BAR ───────────────────────────────────────────────── h=48 ───────────────────────────────────────────────────┐ │
│ │  px 0,1032                                                                                                          │ │
│ │   ←→ 翻页    ↑↓←→ 选择    Enter 进入    Esc 无操作                    第 1 / 3 页  ●●○○                             │ │
│ └─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
  px: x=0,y=0                                                                                               x=1920,y=1080
```

Exact pixel coordinates:

| Zone | x | y | w | h |
|------|---|---|---|---|
| StatusBar | 0 | 0 | 1920 | 72 |
| TileGrid | 60 | 92 | 1800 | 924 |
| HintBar | 0 | 1032 | 1920 | 48 |

Tile positions within grid (col c, row r):
```
tile.x = 60 + c * (280 + 24)
tile.y = 92 + r * (280 + 24)
```

### 2.3 DeviceDetailPage — ASCII Layout

Pushing Enter on any tile slides in this full-screen view from the right. Esc slides it back out to the right and restores tile focus.

```
┌───────────────────────────────────────── 1920 ─────────────────────────────────────────────────────────────────────────┐
│ ┌ STATUS BAR h=72 ──────────────────────────────────────────────────────────────────────────────────────────────────┐  │
│ │  [⌂]  23:55  周一   │  🌡24.2°  💧56%  ⚡20W   │  ● WiFi  ● BLE  ● EC200U  │  [●●●●] [ASR]    [← Esc 返回]      │  │
│ └───────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                                                         │
│  LEFT PANEL  x=60, y=92, w=720, h=860           RIGHT PANEL  x=828, y=92, w=1032, h=860                                │
│  ┌────────────────────────────────────────────┐  ┌──────────────────────────────────────────────────────────────────┐  │
│  │                                            │  │  DEVICE NAME (text-2xl 32px w700)                                │  │
│  │       BIG ICON  (96×96, centered)          │  │  主灯                                                            │  │
│  │                                            │  │                                                                  │  │
│  │   TYPE CHIP  [灯光]                         │  │  STATE PILL  [ ● 已开启 ]                                       │  │
│  │                                            │  │                                                                  │  │
│  │   ROOM / CATEGORY TAG                      │  │  VALUE ROW   亮度: 80%                                          │  │
│  │                                            │  │  VALUE ROW   色温: 4000K                                        │  │
│  │   STATUS    已开启  20W                     │  │                                                                  │  │
│  │                                            │  │  CONTROL STRIP (keyboard-navigable, focused item highlighted)   │  │
│  │   STATE GRAPHIC                            │  │  ┌────────────────────────────────────────────────────────────┐  │  │
│  │   (device-specific: light color circle,    │  │  │  [开关]   [亮度 −]  [=========●====]  [亮度 +]            │  │  │
│  │    AC temp ring, curtain bar, etc.)        │  │  │  [色温 −]  [色温调节 =========●==]   [色温 +]             │  │  │
│  │                                            │  │  └────────────────────────────────────────────────────────────┘  │  │
│  │                                            │  │                                                                  │  │
│  │                                            │  │  HISTORY STRIP (last 6h sparkline, read-only)                   │  │
│  │                                            │  │  ──────╮╭────────╮╭──────────                                   │  │
│  │                                            │  │                                                                  │  │
│  │                                            │  │  QUICK ACTIONS   [定时] [加入场景] [遥控器/高级面板]            │  │
│  └────────────────────────────────────────────┘  └──────────────────────────────────────────────────────────────────┘  │
│                                                                                                                         │
│ ┌ HINT BAR h=48 ────────────────────────────────────────────────────────────────────────────────────────────────────┐  │
│ │   ↑↓ 控制项   Enter 激活/切换   Esc 返回                                                                           │  │
│ └───────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | x | y | w | h |
|------|---|---|---|---|
| StatusBar | 0 | 0 | 1920 | 72 |
| LeftPanel | 60 | 92 | 720 | 860 |
| RightPanel | 828 | 92 | 1032 | 860 |
| HintBar | 0 | 1032 | 1920 | 48 |

**Detail page transition:**
- Enter on tile → DeviceDetailPage slides in from right: `x` animates 1920→0 over 400ms, `cubic-bezier(0.16,1,0.3,1)`.
- Esc → slides back out: `x` animates 0→1920 over 350ms, `cubic-bezier(0.55,0,1,0.45)`. After animation completes, page is unmounted and tile focus is restored.

**"← Esc 返回" indicator:** shown in the StatusBar far-right position when `nav-level == 1` (DeviceDetailPage is active). It replaces the page-N/M indicator in that slot.

### 2.4 Special Detail Page Templates

All special tile detail pages use the same two-panel layout as `device` tiles. Only the right-panel content differs:

| Template | Left panel icon | Right panel content |
|---|---|---|
| SceneDetailPage | Scene icon (large, purple tint) | Scene name, description, action list (ActionRow × N), [激活场景] button |
| SecurityDetailPage | Shield icon | Mode selector row (撤防/在家/外出), camera feed(s) inline (CameraView 16:9), motion event list |
| EnergyDetailPage | Bolt icon | kWh/yuan/CO₂ summary row, PowerCurve chart, room bars, top device usage list |
| MusicDetailPage | Music note icon | Track title, artist, progress bar, [⏮] [⏯] [⏭] control row |
| AutomationsDetailPage | Rules icon | Automation list with enable toggles (AutomationRow × N) |
| ActivityDetailPage | History icon | Activity feed (ActivityRow × N, newest first) |
| SensorDetailPage | Satellite icon | EcHero metrics (GPS/env/accel), ASR transcript full card |

---

## 3. Tile Spec — `DeviceTile` Component Contract

### 3.1 Geometry

| Property | Value |
|---|---|
| width | 280px |
| height | 280px |
| border-radius | Theme.r-xl (28px) |
| gap between tiles | 24px |

The 2-wide sensor (传感器) tile:
- width = 280×2 + 24 = 584px
- height = 280px
- Spans columns 2–3 in its row by default (implementor sets x manually for that tile)

### 3.2 Visual States

| State | Background | Border | Icon color | Scale transform | Overlay |
|-------|-----------|--------|------------|-----------------|---------|
| `idle` | `Theme.glass-card` (rgba 255,255,255,0.62) | `Theme.glass-stroke` (rgba 255,255,255,0.48) | `Theme.text3` | 1.0 | none |
| `focused` | `Theme.glass-card-strong` (rgba 255,255,255,0.94) | `Theme.accent` (rgba 0,122,255,0.55 → solid) | `Theme.accent` | 1.05 via width/height enlarge | glow rectangle behind tile |
| `on` | rgba(52,199,89,0.12) tint over glass-card | `Theme.green` (0.6 alpha) | `Theme.green` | 1.0 | ON pip dot top-right |
| `off` | `Theme.glass-card` | `Theme.glass-stroke` | `Theme.text3` | 1.0 | none |
| `on + focused` | glass-card-strong + green tint | `Theme.green` solid | `Theme.green` | 1.05 | glow (green hue) + ON pip |
| `unreachable` | rgba(142,142,147,0.15) | `Theme.separator` | `Theme.text4` | 1.0 | "⚠" badge bottom-right |
| `loading` | `Theme.glass-card` | `Theme.glass-stroke` animated opacity 0.3→1.0→0.3 | `Theme.text4` (pulsing) | 1.0 | spinner arc top-right |
| `special` | See Section 3.6 | See Section 3.6 | per tile-kind | 1.0 / 1.05 focused | none |

**Note on scale:** Slint `Rectangle` has no transform scale property. Implement focus enlargement by animating `width` and `height` to 294px/294px while keeping the center position via `x = base_x - 7px`. This is the standard Slint approach and avoids per-frame canvas operations.

Glow effect: a Rectangle behind the tile with width=tile.width+32, height=tile.height+32, x=tile.x-16, y=tile.y-16, background=radial gradient approximated by a colored border + subtle background tint, border-radius=tile.border-radius+16. Opacity animates 0→1 on focus, 1→0 on blur.

### 3.3 Content Slots (top to bottom)

```
┌─────────────────────────────────┐  y_offset from tile top
│  [ICON BOX 48×48]  [TYPE CHIP]  │  padding-top: 20px
│                                 │  icon-box y: 20px
│  [DEVICE NAME  — text-lg 18px]  │  y: 84px  (icon 48 + gap 16)
│  [STATE TEXT — text-sm 12px]    │  y: 108px (name 18*1.3 + gap 6)
│                 ·               │  spacer flex
│  [ROOM HINT — text-xs 10px]     │  y: tile_h - 36px
│  [VALUE / STATUS — text-md]     │  y: tile_h - 20px
└─────────────────────────────────┘
```

**Slot details:**

- **ICON BOX** — 48×48px, border-radius=Theme.r-md (18px), centered at x=20px from left. Background: `is-on ? rgba(0,122,255,0.18) : rgba(0,0,0,0.05)`. Contains Material Icons glyph at font-size 24px. Animate `background` and icon `color` over `Theme.motion-mid` (350ms) with `cubic-bezier(0.33,1,0.68,1)`.

- **TYPE CHIP** — pill shape (border-radius Theme.r-pill), background `Theme.pill-off`, text `Theme.text3`, font-size `Theme.text-xs` (10px). Positioned top-right of card at x=tile.width-chip.width-12, y=20px. Content is device category in Chinese: "灯光" / "空调" / "窗帘" / "安防" / "电器" / "传感器" / "场景" / "安防" / "能耗" / "音乐" / "自动化" / "活动".

- **DEVICE NAME** — `Theme.text-lg` (18px), weight 600, `Theme.text1`, overflow elide. Max 1 line. x=20px from left.

- **STATE TEXT** — `Theme.text-sm` (12px), `Theme.text3`. Content: "已开启" / "已关闭" / "无法连接" / loading dots "···". Animate `color` on state change.

- **ROOM HINT** — `Theme.text-xs` (10px), `Theme.text4`, shows room name for device tiles; shows brief status for special tiles (e.g., "安全模式" for 安防, "今日 1.2kWh" for 能耗, "正在播放" for 音乐).

- **VALUE / STATUS** — `Theme.text-md` (14px), `Theme.text2`. Shows the primary value: "80%" for lights, "24°C" for AC, "ON/OFF" for switches, "检测到移动" for sensors, etc. Right-aligned in tile.

- **ON STATE PIP** — 8×8px circle, border-radius 4px, background `Theme.green`, positioned top-right corner at x=tile.width-16, y=16. Opacity: `is-on ? 1.0 : 0.0`, animate opacity over `Theme.motion-fast` (200ms).

- **FOCUS GLOW** — see Section 3.2. Rendered as sibling behind the tile in the grid parent, not as child (avoids clip masking the glow).

### 3.4 Animation Timings

| Transition | Property | Duration | Easing |
|-----------|----------|----------|--------|
| Focus enter | width, height | Theme.motion-fast (200ms) | cubic-bezier(0.33,1,0.68,1) |
| Focus leave | width, height | Theme.motion-fast (200ms) | ease-out |
| Focus glow appear | opacity | Theme.motion-fast (200ms) | ease-out |
| ON→OFF toggle | icon background | Theme.motion-mid (350ms) | cubic-bezier(0.33,1,0.68,1) |
| ON→OFF toggle | toggle track background | Theme.motion-mid (350ms) | ease-in-out |
| State text color | color | Theme.motion-mid (350ms) | ease-in-out |
| Page transition (tile grid) | x-offset of page container | Theme.motion-slow (500ms) | cubic-bezier(0.16,1,0.3,1) |
| Detail page enter | x of DeviceDetailPage | 400ms | cubic-bezier(0.16,1,0.3,1) |
| Detail page exit | x of DeviceDetailPage | 350ms | cubic-bezier(0.55,0,1,0.45) |
| Tile appear (new device) | opacity + x | Theme.motion-mid (350ms) | cubic-bezier(0.33,1,0.68,1) |
| Tile remove (fade) | opacity | Theme.motion-fast (200ms) | ease-in |
| Loading pulse | border opacity | 1200ms | ease-in-out (loop) |

All animations use Slint declarative `animate { duration: X; easing: Y; }` blocks. No Rust-side per-frame mutation.

### 3.5 Colors per State — Concrete Token Mapping

| State | tile background | border | icon color | name color | state-text color |
|-------|----------------|--------|------------|-----------|------------------|
| idle/off | Theme.glass-card | Theme.glass-stroke | Theme.text3 | Theme.text1 | Theme.text3 |
| focused/off | Theme.glass-card-strong | Theme.stroke-active (rgba 0,122,255,0.55) | Theme.accent | Theme.text1 | Theme.accent |
| on | Theme.glass-card + rgba(52,199,89,0.12) | rgba(52,199,89,0.6) | Theme.green | Theme.text1 | Theme.green |
| on+focused | Theme.glass-card-strong | Theme.green solid | Theme.green | Theme.text1 | Theme.green |
| unreachable | rgba(142,142,147,0.15) | Theme.separator | Theme.text4 | Theme.text3 | Theme.text4 |
| loading | Theme.glass-card | Theme.glass-stroke (animated) | Theme.text4 | Theme.text3 | Theme.text4 |

For scene tiles, substitute `Theme.accent` with `Theme.purple` for border/icon, and type chip shows "场景".
For sensor summary tile, use `Theme.teal` accent.

### 3.6 Special Tile Visual Treatment

Special tiles (安防, 能耗, 音乐, 自动化, 活动, 传感器) use a distinct visual treatment to differentiate them from plain device tiles:

| Special tile | Type chip text | Icon (Material Icons) | Accent color | Background tint |
|---|---|---|---|---|
| 安防 | "安防" | `security` / `shield` | Theme.warm (#FF9500) | rgba(255,149,0,0.08) |
| 能耗 | "能耗" | `bolt` / `electric_bolt` | Theme.gold (#F7C872) | rgba(247,200,114,0.10) |
| 音乐 | "音乐" | `music_note` | Theme.purple (#AF52DE) | rgba(175,82,222,0.08) |
| 自动化 | "自动化" | `rule` / `auto_fix_high` | Theme.teal (#5AC8FA) | rgba(90,200,250,0.08) |
| 活动 | "活动" | `history` | Theme.mint (#6EE8AE) | rgba(110,232,174,0.08) |
| 传感器 | "传感器" | `satellite_alt` | Theme.teal (#5AC8FA) | rgba(90,200,250,0.08) |

Special tiles never show an ON pip. Their `state-text` shows a summary string (e.g., "外出模式" for 安防, "今日 1.2 kWh" for 能耗, "正在播放 — 歌名" for 音乐). Their `value-text` shows a secondary metric.

---

## 4. Dynamic Layout

### 4.1 Page Count Formula

```
TILES_PER_PAGE = COLS × ROWS = 6 × 3 = 18

page_count = ceil(total_tiles / 18)
page_count minimum = 1  (never 0 pages)
```

The Rust backend exposes `page-count` and `current-page` to Slint via properties on the root window. The StatusBar reads them to render the page indicator. When `nav-level == 1` (detail page active), the page indicator is replaced by the "← Esc 返回" label.

Grid layout is computed entirely on the Rust side and exposed as a flat `[DeviceTileData]` model with a `page-index` field per item. Slint iterates the model and positions tiles using `x = (item.grid-col) * (TILE_W + GAP) + GRID_MARGIN_X` and `y = (item.grid-row) * (TILE_H + GAP) + GRID_TOP`. The page-flip effect slides the container x-offset, not individual tiles.

### 4.2 Grid Autoflow Algorithm (Rust side, not Slint)

```rust
// Pseudocode for Rust layout computation
fn compute_layout(items: &[Item]) -> Vec<TilePosition> {
    let cols = 6;
    let rows = 3;
    let per_page = cols * rows;  // 18

    items.iter().enumerate().map(|(i, item)| {
        TilePosition {
            page:     i / per_page,
            grid_col: (i % per_page) % cols,
            grid_row: (i % per_page) / cols,
            // Special: sensor summary tile is always last and 2-wide
            is_wide:  item.is_sensor_summary,
        }
    }).collect()
}
```

Slint receives the flat model; layout is pure arithmetic — no Slint `for` loop with dynamic grid.

### 4.3 Empty-Page Handling

If `total_items % 18 == 0`, the last page is full. Otherwise, remaining slots on the last page are filled with invisible placeholder rectangles (opacity=0, not interactive) to maintain grid alignment.

If total tiles == 0 (initial load), show a single centered tile:
- Text: "正在加载..."
- Icon: "home" Material glyph
- Colors: Theme.text3, Theme.glass-card
- Not interactive

### 4.4 Newly-Added Device Animation

When Rust pushes a new item to the model:
- The new tile starts with `opacity: 0.0` and `x: base_x + 40px` (shifted right)
- On model insertion, a property `is-appearing: bool` is set true for 350ms then false
- Slint animates: `opacity` 0→1 over 350ms, `x` +40px→0 over 350ms
- Easing: cubic-bezier(0.33,1,0.68,1) for x; ease-out for opacity

```slint
// In DeviceTile:
in property <bool> is-appearing: false;

// Applied offsets:
x: base-x + (is-appearing ? 40px : 0px);
opacity: is-appearing ? 0.0 : 1.0;
animate x { duration: 350ms; easing: cubic-bezier(0.33, 1, 0.68, 1); }
animate opacity { duration: 350ms; easing: ease-out; }
```

Rust sets `is-appearing=true` on insertion, then after 350ms sets it to false. No timer in Slint; use a Rust `tokio::time::sleep` or a `slint::Timer`.

### 4.5 Removed Device Animation

When Rust removes a device:
1. Set `is-removing: bool = true` on the tile.
2. Slint animates opacity 1→0 over 200ms, height 280→0 over 200ms (collapse).
3. After 200ms, Rust removes the item from the model; remaining tiles reflow automatically.

The reflow of neighbors is instantaneous (model index change); no animation on neighbors.

```slint
in property <bool> is-removing: false;
height: is-removing ? 0px : TILE_H;
opacity: is-removing ? 0.0 : 1.0;
animate height { duration: 200ms; easing: ease-in; }
animate opacity { duration: 200ms; easing: ease-in; }
```

---

## 5. Collision Detection / Anti-Overlap Invariants

These are mathematical invariants the implementor must enforce at layout-computation time (Rust side). Slint cannot enforce them declaratively.

### 5.1 Tile-to-Tile

```
∀ tile_a, tile_b on the same page, tile_a ≠ tile_b:
  NOT (tile_a.x < tile_b.x + tile_b.w AND tile_a.x + tile_a.w > tile_b.x
       AND tile_a.y < tile_b.y + tile_b.h AND tile_a.y + tile_a.h > tile_b.y)

Equivalently, since all tiles are on a uniform grid:
  tiles are uniquely assigned (page, col, row) ← guaranteed by the autoflow algorithm.
  2-wide tiles occupy (page, col, row) AND (page, col+1, row) — both slots reserved.
```

### 5.2 Tile-to-Header

```
∀ tile on any page:
  tile.y >= GRID_TOP  (= 92px)

Focus-enlarged tile:
  focused_tile.y = base_y - 7px   // center-of-mass stays fixed
  focused_tile.y >= GRID_TOP      // invariant must hold even when enlarged

Since minimum base_y = GRID_TOP = 92px and enlargement shifts y by -7px:
  min focused tile.y = 92 - 7 = 85px

This violates the header invariant for top-row tiles. Resolution:
  DO NOT animate y for top-row tiles (row 0). Only animate width (left/right).
  Row 0 tiles: y = base_y (no shift), enlarge only width centered (shift x left by 7px).
```

**Implementor rule:** If `tile.grid_row == 0`, focus animation must NOT decrease `tile.y`.
Use `y = base_y` (no shift), enlarge only width centered (shift x left by 7px).

### 5.3 Tile-to-Footer

```
∀ tile on any page:
  tile.y + tile.height <= GRID_BOTTOM - 12px

  GRID_BOTTOM = 1032px (= 1080 - 48)
  Last row tiles: y = GRID_TOP + 2*(TILE_H + GAP) = 92 + 2*304 = 700px
  tile bottom = 700 + 280 = 980px
  980 <= 1032 - 12 = 1020 ✓

Focus enlargement (height +14px at most) on bottom-row tiles:
  980 + 14 = 994 <= 1020 ✓
```

Both row constraints are satisfied.

### 5.4 Wide Tile Bounds

```
2-wide tile: x = 60 + col*(280+24),  width = 584px
  rightmost edge: x + w = 60 + col*304 + 584
  For col=2: 60 + 608 + 584 = 1252 <= 1920 - 60 = 1860 ✓

Wide tile must not span past the last column:
  col + 1 <= COLS - 1 = 5  →  col <= 4 ✓ (col=2 satisfies)
```

### 5.5 Detail Page vs Status Bar

```
detail_left_panel.y = 92px = GRID_TOP
status_bar.bottom  = 72px

Gap = 92 - 72 = 20px. Intentional breathing room.
```

Invariant: `status_bar.bottom <= detail_panel.top - 8px` at all times. ✓

---

## 6. Focus Model

### 6.1 State Variables (Rust-side, exposed as properties to Slint)

There are exactly **2 nav contexts**: `TileGrid` and `Detail`. The focus model is per-context.

```rust
pub enum NavContext {
    TileGrid,
    Detail,
}

pub struct FocusState {
    pub context: NavContext,

    // TileGrid context:
    pub current_page: usize,           // 0-indexed
    pub focused_index_in_page: usize,  // 0-indexed flat index within current page
    pub total_pages: usize,
    pub items_on_current_page: usize,
    pub saved_page: usize,             // restored on Esc from Detail
    pub saved_index: usize,            // restored on Esc from Detail

    // Detail context:
    pub detail_focused_control: usize, // 0-indexed; which control row is focused in RightPanel
    pub detail_control_count: usize,   // total keyboard-navigable controls in current detail page

    // Shared:
    pub input_locked: bool,            // true during page-flip animation (550ms) or detail transition (450ms)
}

// Derived (TileGrid context):
focused_col = focused_index_in_page % COLS   // COLS = 6
focused_row = focused_index_in_page / COLS
```

Slint receives `focused-index-in-page: int` as a property on the grid component. Each `DeviceTile` receives `is-focused: bool = (my-flat-index == focused-index-in-page)`.

### 6.2 Navigation Semantics — TileGrid Context

| Key | Action | Edge behavior |
|-----|--------|---------------|
| `→` | focused_col += 1 | If col == COLS-1: wrap to col=0, row+=1. If last item on page: PageNext (flip to next page, focus=0). If last page last item: no-op. |
| `←` | focused_col -= 1 | If col == 0: wrap to col=COLS-1, row-=1. If row < 0: PagePrev, focus last item on previous page. |
| `↓` | focused_row += 1 | If row == ROWS-1: PageNext, focused_row=0. Same col. |
| `↑` | focused_row -= 1 | If row == 0: PagePrev, focused_row=ROWS-1. Same col. |
| `Enter` | Save (page, index); push DeviceDetailPage; context = Detail; input_locked = true (450ms) | — |
| `Esc` | No-op at TileGrid level | (Could trigger lock screen — out of scope) |
| `PageDown` | PageNext | If on last page: no-op |
| `PageUp` | PagePrev | If on first page: no-op |

**Page-flip lock:** After page flip, `input_locked = true` for 550ms (animation is 500ms + 50ms buffer). All events dropped during lock.

**Clamp:** If `focused_index_in_page >= items_on_current_page`, clamp to `items_on_current_page - 1`.

### 6.3 Navigation Semantics — Detail Context

| Key | Action | Edge behavior |
|-----|--------|---------------|
| `↑` | detail_focused_control -= 1 | If already at 0: no-op |
| `↓` | detail_focused_control += 1 | If at last control: no-op |
| `←` | Decrement current control value (slider −) | Per-control semantics |
| `→` | Increment current control value (slider +) | Per-control semantics |
| `Enter` | Activate / toggle current control | Toggle = flip; button = press |
| `Esc` | Pop Detail; context = TileGrid; restore saved (page, index); input_locked = true (450ms) | — |

There is no breadcrumb navigation. `Esc` always and only means "return to TileGrid". There are no other levels to go back to.

### 6.4 Visual Indicator

- **Focused tile (TileGrid):** scale 1.05 (via width/height), border = `Theme.stroke-active`, background = `Theme.glass-card-strong`, glow behind.
- **Non-focused tiles:** `opacity: 0.85` while any tile on page is focused.
- **Focused control (Detail):** highlighted with `background: Theme.accent.with-alpha(0.15)`, border = `Theme.stroke-active`.
- **Page dot indicator (StatusBar / HintBar):** current page dot filled with `Theme.accent`; others with `Theme.text4`.

```slint
// In DeviceTile:
in property <bool> is-focused: false;
in property <bool> page-has-focus: false;

opacity: page-has-focus && !is-focused ? 0.85 : 1.0;
animate opacity { duration: Theme.motion-fast; easing: ease-out; }
```

### 6.5 Focus Initialization

- On app launch: `context = TileGrid`, `current_page = 0`, `focused_index_in_page = 0`.
- On page flip: `focused_index_in_page = 0` (first tile of new page).
- On Enter (push Detail): save `(current_page, focused_index_in_page)`, set `detail_focused_control = 0`.
- On Esc (pop Detail): restore `(saved_page, saved_index)`.

---

## 7. Gesture Mapping

### 7.1 Keyboard → GestureKind Table

| Physical Key | Slint KeyEvent | GestureKind | Debounce | Repeat interval |
|---|---|---|---|---|
| Arrow Left | `Key::LeftArrow` | `FocusLeft` | 80ms | 150ms after 400ms hold |
| Arrow Right | `Key::RightArrow` | `FocusRight` | 80ms | 150ms after 400ms hold |
| Arrow Up | `Key::UpArrow` | `FocusUp` | 80ms | 150ms after 400ms hold |
| Arrow Down | `Key::DownArrow` | `FocusDown` | 80ms | 150ms after 400ms hold |
| Enter / Return | `Key::Return` | `Select` | 120ms | no repeat |
| Escape | `Key::Escape` | `Back` | 120ms | no repeat |
| Page Down / L2 trigger | `Key::PageDown` | `PageNext` | 200ms | no repeat |
| Page Up / L1 trigger | `Key::PageUp` | `PagePrev` | 200ms | no repeat |
| Space | `Key::Space` | `Select` (alias) | 120ms | no repeat |
| Tab | `Key::Tab` | `FocusRight` (alias) | 80ms | 150ms |

**Repeat behavior:** Arrow keys support key-repeat. 400ms initial delay prevents accidental repeat. Repeat interval 150ms ≈ 6.7 moves/second — comfortable for 6-column navigation. `Enter` and `Esc` never repeat.

### 7.2 Dispatch by Nav Context

```rust
match (gesture_kind, focus_state.context) {
    (FocusLeft | FocusRight | FocusUp | FocusDown, NavContext::TileGrid) => {
        // update focused_index_in_page, possibly flip page
    }
    (FocusLeft | FocusRight, NavContext::Detail) => {
        // adjust current control value (slider)
    }
    (FocusUp | FocusDown, NavContext::Detail) => {
        // move detail_focused_control
    }
    (Select, NavContext::TileGrid) => {
        // save focus, push detail page, lock input 450ms
    }
    (Select, NavContext::Detail) => {
        // activate / toggle detail_focused_control
    }
    (Back, NavContext::TileGrid) => {
        // no-op (or lock screen trigger)
    }
    (Back, NavContext::Detail) => {
        // pop detail page, restore focus, lock input 450ms
    }
    (PageNext | PagePrev, NavContext::TileGrid) => {
        // flip page, lock input 550ms
    }
    (PageNext | PagePrev, NavContext::Detail) => {
        // no-op (page flip not meaningful in detail)
    }
}
```

Input is handled in a single Rust `FocusScope` at the root window level. No nested FocusScopes are needed; the Rust state machine dispatches based on `context`.

### 7.3 Input Priority

1. Overlays (DoorbellOverlay, TimerSheet, TvRemoteDialog, AcPanelDialog, BleDetailDialog, CameraDialog) consume all input while active — these are popped before the Detail context receives events.
2. LockScreen consumes all input while visible — any key calls `lock-screen-dismissed()`.
3. Detail context: ↑↓←→ navigate controls; Enter activates; Esc pops.
4. TileGrid context: ↑↓←→ navigate tiles; Enter pushes Detail; Esc no-op.

### 7.4 Lock Durations

| Event | Lock duration | Reason |
|---|---|---|
| Page flip | 550ms | 500ms slide animation + 50ms buffer |
| Detail page push (Enter) | 450ms | 400ms slide-in + 50ms buffer |
| Detail page pop (Esc) | 400ms | 350ms slide-out + 50ms buffer |

```rust
fn lock_input(state: &mut FocusState, duration: Duration) {
    state.input_locked = true;
    slint::Timer::single_shot(duration, move || {
        state.input_locked = false;
    });
}
// During input_locked, all GestureKind events are dropped.
```

### 7.5 Mock Demo Timer (Auto-Demo Mode)

The mock gesture source is a Rust `slint::Timer` that fires at configurable intervals and emits the same `GestureKind` enum as keyboard input. Default demo sequence:

```rust
let demo_sequence = vec![
    GestureKind::FocusRight,
    GestureKind::FocusRight,
    GestureKind::Select,      // enter device detail
    GestureKind::FocusDown,   // move to brightness control
    GestureKind::FocusRight,  // increase brightness
    GestureKind::FocusRight,
    GestureKind::Back,        // return to grid
    GestureKind::FocusRight,
    GestureKind::Select,      // enter scene tile
    GestureKind::Back,        // return to grid
    // ... repeats
];
```

Demo mode is activated by `--demo` CLI flag.

---

## 8. Performance Budget

### 8.1 Target

Mali BXM @ 1920×1080 with Slint skia renderer: **16.7ms per frame (60fps)**.

### 8.2 GPU Upload Strategy

| Asset | Upload strategy | Rationale |
|-------|----------------|-----------|
| Material Icons font atlas | Once at startup, permanent | ~1MB texture, never changes |
| JetBrains Mono font atlas | Once at startup, permanent | Slint manages glyph atlas automatically |
| DeviceTile (idle state) | `cache-rendering-hint: true` (as in existing DeviceCard) | Steady-state tiles are texture blits only |
| DeviceTile (animating) | Cache invalidated during animation, rebuilt once per state change | Acceptable: at most 1-2 tiles toggle simultaneously |
| StatusBar | `cache-rendering-hint: true` | Invalidated on: clock tick (1/min), sensor update (~5s), page flip |
| HintBar | `cache-rendering-hint: true` | Invalidated on: nav context change, page flip |
| Page background | Single rectangle fill, no texture | Minimal fillrate cost |
| Glow rectangles (focused tile) | NOT cached (opacity animation) | Opacity is composite-only, no raster rebuild |
| DeviceDetailPage panels | `cache-rendering-hint: true` when no animation | Invalidated on control value change or focus move |

### 8.3 Max Concurrent Animations

| Scenario | Animations active | Expected GPU cost |
|---|---|---|
| Idle (no focus change) | 0 | < 1ms |
| Focus move (one tile gains/loses) | 4 (2× width/height, 2× glow opacity) | < 2ms |
| Page flip | 1 (page container x-offset) | ~3ms |
| Device toggle | 3 (icon bg, toggle track, state text) | < 2ms |
| Tile appear | 2 (x, opacity) | < 1ms |
| Detail page enter/exit | 1 (detail page x-offset) | ~3ms |
| Worst case (page flip + 2 focus changes) | 9 | < 6ms |

**Hard limit:** Never exceed 12 concurrent Slint animate blocks.

### 8.4 Tile Count Budget

| Context | Visible tiles | Cache entries | Notes |
|---------|--------------|--------------|-------|
| TileGrid | 18 max/page | 18 | 6 cols × 3 rows |
| DeviceDetailPage | 0 tiles | 0 | Single device view |
| Max across a session | 18 | 18 | Only one page visible at a time |

18 cached tile textures at 280×280 = 18 × ~313KB (RGBA) = ~5.6MB GPU texture memory. Well within Mali BXM's typical 256MB allocation.

### 8.5 Frame Time Breakdown (estimated)

```
Background clear + gradient:    0.5ms
StatusBar blit:                 0.2ms
18 tile blits (cached):         2.8ms   (≈0.155ms each)
Glow rectangle (1 focused):     1.0ms
HintBar blit:                   0.1ms
Composite + present:            1.0ms
Overhead + driver:              2.0ms
Total steady-state:            ~7.6ms   → 60fps headroom: 9.1ms
```

### 8.6 What to Avoid

- DO NOT use `drop-shadow-blur > 0` on tiles. It doubles fillrate cost on Mali G52/BXM.
- DO NOT use `linear-gradient` on tile backgrounds. Use flat `rgba()` tints.
- DO NOT render off-screen pages. Only current page tiles are provided to Slint; off-screen items are hidden via `visible: false` or excluded from the model slice.
- DO NOT use `clip: true` on the tile grid container — it forces an offscreen render target on Mali.

---

## 9. Slint Component Sketches

The three primary components are `TileGridPage`, `DeviceTile`, and `DeviceDetailPage`. The old `BreadcrumbBar` is replaced by `StatusBar`. `SensorStrip` is retired (its content is in StatusBar). `DeviceTileGrid` is renamed `TileGridPage` and now owns the paged navigation.

### 9.1 `AppScaffold` — Outer Window Scaffold

```slint
// ui/app-scaffold.slint
// Replaces the root content of AppWindow in main.slint.
// Contains: StatusBar (top) + TileGridPage OR DeviceDetailPage (middle) + HintBar (bottom).
// Overlays sit above everything via absolute positioning.

import { Theme } from "theme.slint";
import { StatusBar } from "status-bar.slint";
import { TileGridPage } from "tile-grid-page.slint";
import { DeviceDetailPage } from "device-detail-page.slint";
import { HintBar } from "hint-bar.slint";

export component AppScaffold inherits Rectangle {
    // --- Data in (from Rust via AppWindow) ---
    in property <int>    nav-context: 0;         // 0=TileGrid  1=Detail
    in property <int>    current-page: 0;
    in property <int>    page-count: 1;
    in property <int>    focused-index: 0;        // flat index in current page (TileGrid context)
    in property <int>    detail-focused-control: 0; // focused control index (Detail context)
    in property <bool>   demo-mode: false;

    // Global sensor summary (always shown in StatusBar)
    in property <float>  sensor-temp;
    in property <float>  sensor-hum;
    in property <float>  sensor-power;

    // Connectivity status
    in property <bool>   wifi-online: false;
    in property <bool>   ble-online: false;
    in property <bool>   ec200u-online: false;
    in property <string> ble-status-text: "离线";

    // Family presence (up to 4 dots shown in StatusBar)
    in property <[FamilyMemberData]> family: [];

    // ASR live text (empty = pill hidden)
    in property <string> asr-text: "";

    // AQ advice (empty = hidden)
    in property <string> aq-icon-char;
    in property <string> aq-message;
    in property <color>  aq-color: Theme.warm;

    // Tile model (flat, current page only for tiles; full model for special tiles)
    in property <[DeviceTileData]> tiles;

    // Detail page data (populated by Rust before nav-context flips to 1)
    in property <string> detail-device-id;
    in property <string> detail-device-name;
    in property <string> detail-device-icon;
    in property <string> detail-type-label;
    in property <string> detail-room-name;
    in property <bool>   detail-is-on: false;
    in property <float>  detail-value: 0;
    in property <string> detail-value-label;
    in property <string> detail-value-unit;
    in property <bool>   detail-has-range: false;
    in property <string> detail-tile-kind: "device"; // "device"|"scene"|"security"|"energy"|"music"|"automations"|"activity"|"sensor"

    // Clock
    in property <string> clock-text: "00:00";
    in property <string> clock-date: "—";
    in property <string> weekday-label: "";

    // --- Callbacks out ---
    callback tile-selected(int);         // flat index; Rust routes to correct detail type
    callback tile-toggled(int);          // quick-toggle (device tiles only)
    callback navigate-back();
    callback page-next();
    callback page-prev();
    callback detail-control-activated(int);  // control index in detail page
    callback detail-value-changed(int, float); // control index + new value
    callback open-ble-detail();
    callback family-toggle(string);

    // --- Layout ---
    width: 1920px;
    height: 1080px;
    background: Theme.bg1;

    // Two-tone background
    bg-top := Rectangle { x: 0; y: 0; width: 1920px; height: 540px; background: Theme.bg1; }
    bg-bot := Rectangle { x: 0; y: 540px; width: 1920px; height: 540px; background: Theme.bg3; }

    status := StatusBar {
        x: 0; y: 0; width: 1920px; height: 72px;
        clock-text: root.clock-text;
        clock-date: root.clock-date;
        weekday-label: root.weekday-label;
        sensor-temp: root.sensor-temp;
        sensor-hum: root.sensor-hum;
        sensor-power: root.sensor-power;
        wifi-online: root.wifi-online;
        ble-online: root.ble-online;
        ec200u-online: root.ec200u-online;
        family: root.family;
        asr-text: root.asr-text;
        aq-icon-char: root.aq-icon-char;
        aq-message: root.aq-message;
        aq-color: root.aq-color;
        current-page: root.current-page;
        page-count: root.page-count;
        nav-context: root.nav-context;  // switches page indicator ↔ "Esc 返回" label
        ble-clicked => { root.open-ble-detail(); }
    }

    // TileGridPage — visible when nav-context == 0
    grid-page := TileGridPage {
        x: 60px; y: 92px;
        width: 1800px; height: 924px;
        visible: nav-context == 0;
        tiles: root.tiles;
        focused-index: root.focused-index;
        current-page: root.current-page;
        tile-selected(idx) => { root.tile-selected(idx); }
        tile-toggled(idx)  => { root.tile-toggled(idx);  }
    }

    // DeviceDetailPage — slides in from right when nav-context == 1
    detail-page := DeviceDetailPage {
        // Slide-in from right on push; slide-out to right on pop.
        // Rust sets nav-context=1 then animates; on Esc, animates then sets nav-context=0.
        x: nav-context == 1 ? 0px : 1920px;
        y: 92px;
        width: 1920px; height: 940px;
        animate x { duration: nav-context == 1 ? 400ms : 350ms;
                    easing: nav-context == 1 ? cubic-bezier(0.16,1,0.3,1) : cubic-bezier(0.55,0,1,0.45); }

        device-name: root.detail-device-name;
        device-icon: root.detail-device-icon;
        type-label: root.detail-type-label;
        room-name: root.detail-room-name;
        is-on: root.detail-is-on;
        device-value: root.detail-value;
        value-label: root.detail-value-label;
        value-unit: root.detail-value-unit;
        has-range: root.detail-has-range;
        tile-kind: root.detail-tile-kind;
        focused-control: root.detail-focused-control;
        control-activated(i) => { root.detail-control-activated(i); }
        value-changed(i, v)  => { root.detail-value-changed(i, v); }
    }

    hint := HintBar {
        x: 0; y: 1032px;
        width: 1920px; height: 48px;
        nav-context: root.nav-context;
        current-page: root.current-page;
        page-count: root.page-count;
    }

    fs := FocusScope {
        width: 1920px; height: 1080px;
        key-pressed(event) => { EventResult.accept }
        // All dispatch is in Rust; this FocusScope just ensures the window
        // captures key events unconditionally.
    }
}
```

### 9.2 `TileGridPage` — Paged Grid with Page-Flip

```slint
// ui/tile-grid-page.slint
import { Theme } from "theme.slint";
import { DeviceTile } from "components/device-tile.slint";

export component TileGridPage inherits Rectangle {
    in property <[DeviceTileData]> tiles;
    in property <int>              focused-index;
    in property <int>              current-page;

    callback tile-selected(int);
    callback tile-toggled(int);

    property <length> tile-w: 280px;
    property <length> tile-h: 280px;
    property <length> gap: 24px;
    property <int>    cols: 6;

    clip: false;  // REQUIRED — see perf section

    // Page container slides on X for page transitions.
    // current-page * -(grid width) slides to the correct page.
    page-container := Rectangle {
        x: root.current-page * -(root.width);
        y: 0;
        animate x { duration: Theme.motion-slow; easing: cubic-bezier(0.16, 1, 0.3, 1); }
        clip: false;

        // Glow behind focused tile
        glow := Rectangle {
            property <int> f-col: root.focused-index % 6;
            property <int> f-row: root.focused-index / 6;

            x: f-col * (280px + 24px) - 16px;
            y: f-row * (280px + 24px) - 16px;
            width: 280px + 32px;
            height: 280px + 32px;
            border-radius: 44px;
            border-width: 3px;
            border-color: rgba(0, 122, 255, 0.35);
            background: rgba(0, 122, 255, 0.08);

            animate x, y { duration: Theme.motion-fast; easing: cubic-bezier(0.33, 1, 0.68, 1); }
        }

        for tile[i] in tiles : DeviceTile {
            x: tile.grid-col * (280px + 24px);
            y: tile.grid-row * (280px + 24px);
            width: tile.is-wide ? 584px : 280px;
            height: 280px;

            tile-name:      tile.name;
            tile-icon:      tile.icon;
            type-chip-text: tile.type-chip;
            state-text:     tile.state-text;
            value-text:     tile.value-text;
            room-hint:      tile.room-hint;
            is-on:          tile.is-on;
            is-focused:     i == focused-index;
            page-has-focus: true;
            is-unreachable: tile.is-unreachable;
            is-loading:     tile.is-loading;
            is-appearing:   tile.is-appearing;
            is-removing:    tile.is-removing;
            is-scene:       tile.is-scene;
            is-special:     tile.is-special;
            tile-kind:      tile.tile-kind;
            is-wide:        tile.is-wide;
            grid-row:       tile.grid-row;

            selected() => { root.tile-selected(i); }
            toggled()  => { root.tile-toggled(i);  }
        }
    }
}
```

### 9.3 `DeviceTile` — Core Tile Component

```slint
// ui/components/device-tile.slint
import { Theme } from "../theme.slint";
import { GlassCard } from "glass-card.slint";

export component DeviceTile inherits Rectangle {
    width: 280px;
    height: 280px;

    in property <string>  tile-name:       "设备";
    in property <string>  tile-icon:       "lightbulb";
    in property <string>  type-chip-text:  "灯光";
    in property <string>  state-text:      "已关闭";
    in property <string>  value-text:      "";
    in property <string>  room-hint:       "";
    in property <bool>    is-on:           false;
    in property <bool>    is-focused:      false;
    in property <bool>    page-has-focus:  false;
    in property <bool>    is-unreachable:  false;
    in property <bool>    is-loading:      false;
    in property <bool>    is-appearing:    false;
    in property <bool>    is-removing:     false;
    in property <bool>    is-scene:        false;
    in property <bool>    is-special:      false;  // special function tiles
    in property <string>  tile-kind:       "device"; // "device"|"scene"|"security"|"energy"|"music"|"automations"|"activity"|"sensor"
    in property <bool>    is-wide:         false;
    in property <int>     grid-row:        0;

    callback selected();
    callback toggled();

    // Accent color derived from tile-kind for special tiles, else standard
    property <color> accent-color:
        is-unreachable ? Theme.text4
        : is-scene ? Theme.purple
        : tile-kind == "security" ? Theme.warm
        : tile-kind == "energy" ? Theme.gold
        : tile-kind == "music" ? Theme.purple
        : tile-kind == "automations" ? Theme.teal
        : tile-kind == "activity" ? Theme.mint
        : tile-kind == "sensor" ? Theme.teal
        : Theme.accent;

    x: is-appearing ? 40px : 0px;
    opacity: (is-appearing || is-removing) ? 0.0 : (page-has-focus && !is-focused ? 0.85 : 1.0);
    height: is-removing ? 0px : 280px;

    animate x       { duration: 350ms; easing: cubic-bezier(0.33, 1, 0.68, 1); }
    animate opacity { duration: 200ms; easing: ease-out; }
    animate height  { duration: 200ms; easing: ease-in; }

    width: is-focused ? 294px : 280px;
    animate width { duration: 200ms; easing: cubic-bezier(0.33, 1, 0.68, 1); }

    card := GlassCard {
        width: 100%; height: 100%;
        radius: 28px;
        tint: is-on ? rgba(240, 255, 244, 0.82)
              : is-special ? accent-color.with-alpha(0.08)
              : Theme.glass-card;
        border-color-override: is-focused
            ? (is-on ? Theme.green : accent-color)
            : (is-on ? rgba(52, 199, 89, 0.6) : Theme.glass-stroke);
        animate tint        { duration: Theme.motion-mid; easing: ease-in-out; }
        animate border-color-override { duration: Theme.motion-fast; easing: ease-out; }
    }

    on-pip := Rectangle {
        x: parent.width - 16px; y: 16px;
        width: 8px; height: 8px;
        border-radius: 4px;
        background: Theme.green;
        opacity: is-on && !is-special ? 1.0 : 0.0;
        animate opacity { duration: Theme.motion-fast; easing: ease-out; }
    }

    type-chip := Rectangle {
        x: parent.width - chip-text.preferred-width - 20px; y: 36px;
        height: 18px;
        width: chip-text.preferred-width + 12px;
        border-radius: Theme.r-pill;
        background: Theme.pill-off;
        chip-text := Text {
            x: 6px; y: 2px;
            text: type-chip-text;
            font-family: "JetBrains Mono";
            font-size: Theme.text-xs;
            color: is-special || is-scene ? accent-color : Theme.text3;
        }
    }

    icon-box := Rectangle {
        x: 20px; y: 20px;
        width: 48px; height: 48px;
        border-radius: Theme.r-md;
        background: is-on
            ? rgba(0, 122, 255, 0.18)
            : is-special || is-scene
                ? accent-color.with-alpha(0.15)
                : rgba(0, 0, 0, 0.05);
        animate background { duration: Theme.motion-mid; easing: cubic-bezier(0.33, 1, 0.68, 1); }

        icon-t := Text {
            width: 48px; height: 48px;
            text: tile-icon;
            font-family: "Material Icons";
            font-size: 24px;
            color: is-on ? Theme.green : (is-special || is-scene ? accent-color : Theme.text3);
            animate color { duration: Theme.motion-mid; easing: cubic-bezier(0.33, 1, 0.68, 1); }
            horizontal-alignment: center;
            vertical-alignment: center;
        }
    }

    warn-badge := Text {
        x: parent.width - 24px; y: 12px;
        text: "⚠";
        font-size: Theme.text-sm;
        color: Theme.warm;
        visible: is-unreachable;
    }

    name-t := Text {
        x: 20px; y: 84px;
        width: parent.width - 40px;
        text: tile-name;
        font-family: "JetBrains Mono";
        font-size: Theme.text-lg;
        font-weight: 600;
        color: Theme.text1;
        overflow: elide;
    }

    state-t := Text {
        x: 20px; y: 108px;
        text: is-unreachable ? "无法连接" : (is-loading ? "···" : state-text);
        font-family: "JetBrains Mono";
        font-size: Theme.text-sm;
        color: is-focused
            ? (is-on ? Theme.green : accent-color)
            : (is-on ? Theme.green : (is-special || is-scene ? accent-color : Theme.text3));
        animate color { duration: Theme.motion-mid; easing: ease-in-out; }
    }

    room-t := Text {
        x: 20px; y: parent.height - 36px;
        text: room-hint;
        font-family: "JetBrains Mono";
        font-size: Theme.text-xs;
        color: Theme.text4;
        visible: room-hint != "";
    }

    value-t := Text {
        x: 20px; y: parent.height - 20px;
        width: parent.width - 40px;
        text: value-text;
        font-family: "JetBrains Mono";
        font-size: Theme.text-md;
        color: Theme.text2;
        horizontal-alignment: right;
    }

    loading-overlay := Rectangle {
        x: 0; y: 0; width: 100%; height: 100%;
        border-radius: 28px;
        border-width: 2px;
        border-color: Theme.accent;
        background: transparent;
        visible: is-loading;
        opacity: 0.4;
        // Rust Timer toggles a property every 600ms to drive pulse.
        // The opacity here is a simplification; see Section 3.4.
    }

    cache-rendering-hint: !is-loading && !is-focused;
}
```

### 9.4 `DeviceDetailPage` — Full-Screen Detail View

```slint
// ui/device-detail-page.slint
import { Theme } from "theme.slint";
import { GlassCard } from "components/glass-card.slint";

export component DeviceDetailPage inherits Rectangle {
    in property <string> device-name;
    in property <string> device-icon;
    in property <string> type-label;
    in property <string> room-name;
    in property <bool>   is-on;
    in property <float>  device-value;
    in property <string> value-label;
    in property <string> value-unit;
    in property <bool>   has-range;
    in property <string> tile-kind: "device";
    in property <int>    focused-control: 0;

    callback control-activated(int);
    callback value-changed(int, float);

    width: 1920px;
    height: 940px;

    // Left panel: icon + meta
    left-panel := GlassCard {
        x: 60px; y: 0; width: 720px; height: 860px;
        tint: Theme.glass-card;

        VerticalLayout {
            padding: 40px;
            spacing: 24px;
            alignment: start;

            // Big icon
            Rectangle {
                height: 120px;
                horizontal-stretch: 1;
                Rectangle {
                    width: 96px; height: 96px;
                    border-radius: 28px;
                    background: is-on ? rgba(0,122,255,0.18) : rgba(0,0,0,0.08);
                    x: (parent.width - self.width) / 2;
                    Text {
                        text: device-icon;
                        font-family: "Material Icons";
                        font-size: 48px;
                        color: is-on ? Theme.accent : Theme.text3;
                        horizontal-alignment: center;
                        vertical-alignment: center;
                    }
                    animate background { duration: Theme.motion-mid; easing: ease-in-out; }
                }
            }

            // Type chip
            Rectangle {
                height: 22px;
                width: chip-t.preferred-width + 16px;
                border-radius: Theme.r-pill;
                background: Theme.pill-off;
                chip-t := Text {
                    x: 8px; y: 3px;
                    text: type-label;
                    font-family: "JetBrains Mono";
                    font-size: Theme.text-xs;
                    color: Theme.text3;
                }
            }

            // Room / context tag
            Text {
                text: room-name;
                font-family: "JetBrains Mono";
                font-size: Theme.text-md;
                color: Theme.text4;
            }

            // Status text
            Text {
                text: is-on ? "已开启" : "已关闭";
                font-family: "JetBrains Mono";
                font-size: Theme.text-lg;
                font-weight: 600;
                color: is-on ? Theme.green : Theme.text3;
                animate color { duration: Theme.motion-mid; easing: ease-in-out; }
            }

            // Value display
            if (has-range) : Text {
                text: value-label + ": " + Math.round(device-value) + value-unit;
                font-family: "JetBrains Mono";
                font-size: Theme.text-md;
                color: Theme.text2;
            }
        }
    }

    // Right panel: controls + history + quick actions
    right-panel := GlassCard {
        x: 828px; y: 0; width: 1032px; height: 860px;
        tint: Theme.glass-card;

        VerticalLayout {
            padding: 40px;
            spacing: 20px;
            alignment: start;

            // Device name
            Text {
                text: device-name;
                font-family: "JetBrains Mono";
                font-size: 32px;
                font-weight: 700;
                color: Theme.text1;
            }

            // State pill
            Rectangle {
                height: 32px;
                width: state-pill-t.preferred-width + 28px;
                border-radius: Theme.r-pill;
                background: is-on ? Theme.green.with-alpha(0.18) : Theme.pill-off;
                border-width: 1px;
                border-color: is-on ? Theme.green.with-alpha(0.6) : transparent;
                animate background { duration: Theme.motion-mid; easing: ease-in-out; }
                state-pill-t := Text {
                    x: 14px; y: 0;
                    height: 32px;
                    text: is-on ? "● 已开启" : "○ 已关闭";
                    font-family: "JetBrains Mono";
                    font-size: Theme.text-sm;
                    color: is-on ? Theme.green : Theme.text3;
                    vertical-alignment: center;
                    animate color { duration: Theme.motion-mid; easing: ease-in-out; }
                }
            }

            // Control strip — keyboard-navigable.
            // Rust provides focused-control (int) to highlight the active row.
            // Actual controls depend on tile-kind; the Slint sketch shows the
            // device-kind pattern. Special-kind detail pages substitute different
            // control sets (handled by Rust populating the correct detail-kind properties).
            Rectangle {
                height: 160px;
                border-radius: Theme.r-lg;
                border-width: 1px;
                border-color: Theme.glass-stroke;
                background: Theme.glass-card-soft;

                VerticalLayout {
                    padding: 16px;
                    spacing: 12px;

                    // Control row 0: Toggle on/off
                    Rectangle {
                        height: 40px;
                        border-radius: Theme.r-md;
                        background: focused-control == 0
                            ? Theme.accent.with-alpha(0.15) : transparent;
                        border-width: focused-control == 0 ? 1px : 0px;
                        border-color: focused-control == 0 ? Theme.stroke-active : transparent;
                        animate background { duration: Theme.motion-fast; easing: ease-out; }
                        Text {
                            x: 16px;
                            height: 40px;
                            text: is-on ? "[开关] 关闭" : "[开关] 开启";
                            font-family: "JetBrains Mono";
                            font-size: Theme.text-md;
                            color: Theme.text1;
                            vertical-alignment: center;
                        }
                    }

                    // Control row 1: Slider (only when has-range)
                    if (has-range) : Rectangle {
                        height: 40px;
                        border-radius: Theme.r-md;
                        background: focused-control == 1
                            ? Theme.accent.with-alpha(0.15) : transparent;
                        border-width: focused-control == 1 ? 1px : 0px;
                        border-color: focused-control == 1 ? Theme.stroke-active : transparent;
                        animate background { duration: Theme.motion-fast; easing: ease-out; }
                        // Slider thumb visual (keyboard-driven, no mouse/touch)
                        // See Section 12 note on slider implementation.
                        Text {
                            x: 16px;
                            height: 40px;
                            text: value-label + ": " + Math.round(device-value) + value-unit + "  ← / →";
                            font-family: "JetBrains Mono";
                            font-size: Theme.text-md;
                            color: Theme.text1;
                            vertical-alignment: center;
                        }
                    }
                }
            }

            // History sparkline strip (last 6h, read-only, decorative in MVP)
            Rectangle {
                height: 64px;
                border-radius: Theme.r-md;
                background: Theme.glass-card-soft;
                border-width: 1px;
                border-color: Theme.glass-stroke;
                Text {
                    x: 16px; y: 0;
                    height: 64px;
                    text: "— 历史趋势 (最近6小时) —";
                    font-family: "JetBrains Mono";
                    font-size: Theme.text-xs;
                    color: Theme.text4;
                    vertical-alignment: center;
                }
                // Actual sparkline canvas: implementor uses PowerCurve component
                // pattern (existing power-curve.slint) with reduced height.
            }

            // Quick actions row (keyboard-selectable as control rows N+1, N+2, ...)
            HorizontalLayout {
                spacing: 12px;

                // Action: 定时
                Rectangle {
                    height: 36px;
                    width: 100px;
                    border-radius: Theme.r-md;
                    border-width: 1px;
                    border-color: Theme.glass-stroke;
                    background: Theme.pill-off;
                    Text {
                        text: "定时";
                        font-family: "JetBrains Mono";
                        font-size: Theme.text-sm;
                        color: Theme.text2;
                        horizontal-alignment: center;
                        vertical-alignment: center;
                    }
                }

                // Action: 加入场景
                Rectangle {
                    height: 36px;
                    width: 120px;
                    border-radius: Theme.r-md;
                    border-width: 1px;
                    border-color: Theme.glass-stroke;
                    background: Theme.pill-off;
                    Text {
                        text: "加入场景";
                        font-family: "JetBrains Mono";
                        font-size: Theme.text-sm;
                        color: Theme.text2;
                        horizontal-alignment: center;
                        vertical-alignment: center;
                    }
                }

                // Action: Advanced (遥控器 / 高级面板) — conditional
                Rectangle {
                    height: 36px;
                    width: 120px;
                    border-radius: Theme.r-md;
                    border-width: 1px;
                    border-color: Theme.accent.with-alpha(0.4);
                    background: Theme.accent.with-alpha(0.08);
                    Text {
                        text: "高级面板";  // Rust overrides to "遥控器" for TV
                        font-family: "JetBrains Mono";
                        font-size: Theme.text-sm;
                        color: Theme.accent;
                        horizontal-alignment: center;
                        vertical-alignment: center;
                    }
                }
            }
        }
    }

    cache-rendering-hint: focused-control == -1;  // cache only when no control is focused
}
```

### 9.5 `StatusBar` — Persistent Top Chrome

```slint
// ui/status-bar.slint
// Replaces BreadcrumbBar. Shows: clock | sensors | connectivity | family | ASR | page indicator OR Esc hint.
import { Theme } from "theme.slint";

export component StatusBar inherits Rectangle {
    in property <string> clock-text: "00:00";
    in property <string> clock-date: "—";
    in property <string> weekday-label: "";
    in property <float>  sensor-temp;
    in property <float>  sensor-hum;
    in property <float>  sensor-power;
    in property <bool>   wifi-online: false;
    in property <bool>   ble-online: false;
    in property <bool>   ec200u-online: false;
    in property <string> ble-status-text: "离线";
    in property <[FamilyMemberData]> family: [];
    in property <string> asr-text: "";
    in property <string> aq-icon-char;
    in property <string> aq-message;
    in property <color>  aq-color: Theme.warm;
    in property <int>    current-page: 0;
    in property <int>    page-count: 1;
    in property <int>    nav-context: 0;  // 0=TileGrid, 1=Detail

    callback ble-clicked();

    width: 1920px; height: 72px;
    background: Theme.bg1;
    cache-rendering-hint: true;

    separator := Rectangle {
        x: 0; y: 71px; width: 1920px; height: 1px;
        background: Theme.separator;
    }

    // Left: home icon + clock + date
    HorizontalLayout {
        x: 24px; y: 0; width: 480px; height: 72px;
        spacing: 12px; alignment: start;

        Text {
            text: "⌂";
            font-family: "Material Icons";
            font-size: 28px;
            color: Theme.accent;
            vertical-alignment: center;
        }
        Text {
            text: clock-text;
            font-family: "JetBrains Mono";
            font-size: 24px; font-weight: 700;
            color: Theme.text1;
            vertical-alignment: center;
        }
        Text {
            text: weekday-label + "  " + clock-date;
            font-family: "JetBrains Mono";
            font-size: Theme.text-sm;
            color: Theme.text3;
            vertical-alignment: center;
        }
    }

    // Center: sensor summary
    HorizontalLayout {
        x: 520px; y: 0; width: 480px; height: 72px;
        spacing: 20px; alignment: center;

        Text {
            text: "🌡 " + Math.round(sensor-temp * 10) / 10 + "°";
            font-family: "JetBrains Mono"; font-size: Theme.text-md;
            color: Theme.warm; vertical-alignment: center;
        }
        Text {
            text: "💧 " + Math.round(sensor-hum) + "%";
            font-family: "JetBrains Mono"; font-size: Theme.text-md;
            color: Theme.teal; vertical-alignment: center;
        }
        Text {
            text: "⚡ " + Math.round(sensor-power) + "W";
            font-family: "JetBrains Mono"; font-size: Theme.text-md;
            color: Theme.gold; vertical-alignment: center;
        }
    }

    // Right-center: connectivity dots
    HorizontalLayout {
        x: 1020px; y: 0; width: 200px; height: 72px;
        spacing: 12px; alignment: center;

        // WiFi dot
        Rectangle {
            width: 8px; height: 8px; border-radius: 4px;
            background: wifi-online ? Theme.green : Theme.text4;
            y: (parent.height - self.height) / 2;
            animate background { duration: 500ms; easing: ease-in-out; }
        }
        Text {
            text: "WiFi";
            font-family: "JetBrains Mono"; font-size: Theme.text-xs;
            color: wifi-online ? Theme.text3 : Theme.text4;
            vertical-alignment: center;
        }

        // BLE dot (clickable → open BleDetailDialog)
        Rectangle {
            width: 8px; height: 8px; border-radius: 4px;
            background: ble-online ? Theme.accent : Theme.text4;
            y: (parent.height - self.height) / 2;
            animate background { duration: 500ms; easing: ease-in-out; }
        }
        Text {
            text: "BLE";
            font-family: "JetBrains Mono"; font-size: Theme.text-xs;
            color: ble-online ? Theme.accent : Theme.text4;
            vertical-alignment: center;
        }
        ble-ta := TouchArea { clicked => { root.ble-clicked(); } }

        // EC200U dot
        Rectangle {
            width: 8px; height: 8px; border-radius: 4px;
            background: ec200u-online ? Theme.mint : Theme.text4;
            y: (parent.height - self.height) / 2;
            animate background { duration: 500ms; easing: ease-in-out; }
        }
        Text {
            text: "EC";
            font-family: "JetBrains Mono"; font-size: Theme.text-xs;
            color: ec200u-online ? Theme.mint : Theme.text4;
            vertical-alignment: center;
        }
    }

    // Far-right: family dots + ASR pill + page indicator OR Esc hint
    HorizontalLayout {
        x: 1240px; y: 0; width: 656px; height: 72px;
        spacing: 12px; alignment: end;
        padding-right: 24px;

        // Family presence dots (up to 4)
        for m[i] in family: Rectangle {
            width: 20px; height: 20px; border-radius: 10px;
            background: m.color;
            opacity: m.present ? 1.0 : 0.3;
            y: (parent.height - self.height) / 2;
            animate opacity { duration: 300ms; easing: ease-out; }
        }

        // ASR active pill (hidden when asr-text is empty)
        if (asr-text != "") : Rectangle {
            height: 24px;
            width: asr-t.preferred-width + 20px;
            border-radius: Theme.r-pill;
            background: Theme.warm.with-alpha(0.18);
            border-width: 1px;
            border-color: Theme.warm.with-alpha(0.4);
            y: (parent.height - self.height) / 2;
            asr-t := Text {
                x: 10px; y: 0; height: 24px;
                text: "ASR";
                font-family: "JetBrains Mono"; font-size: Theme.text-xs;
                color: Theme.warm; vertical-alignment: center;
            }
        }

        // AQ pill (hidden when aq-message empty)
        if (aq-message != "") : Rectangle {
            height: 24px;
            width: aq-t.preferred-width + 20px;
            border-radius: Theme.r-pill;
            background: aq-color.with-alpha(0.18);
            y: (parent.height - self.height) / 2;
            aq-t := Text {
                x: 10px; y: 0; height: 24px;
                text: aq-icon-char + " " + aq-message;
                font-family: "JetBrains Mono"; font-size: Theme.text-xs;
                color: aq-color; vertical-alignment: center;
                overflow: elide;
            }
        }

        // Page indicator (TileGrid context) OR Esc hint (Detail context)
        if (nav-context == 0 && page-count > 1) : HorizontalLayout {
            spacing: 6px; alignment: center;
            for i in page-count : Rectangle {
                width: 8px; height: 8px; border-radius: 4px;
                background: i == current-page ? Theme.accent : Theme.text4;
                y: (parent.height - self.height) / 2;
                animate background { duration: Theme.motion-fast; easing: ease-out; }
            }
        }
        if (nav-context == 1) : Text {
            text: "← Esc 返回";
            font-family: "JetBrains Mono"; font-size: Theme.text-sm;
            color: Theme.accent; vertical-alignment: center;
        }
    }
}
```

### 9.6 `HintBar` — Footer Navigation Guide

```slint
// ui/hint-bar.slint
import { Theme } from "theme.slint";

export component HintBar inherits Rectangle {
    in property <int> nav-context: 0;   // 0=TileGrid, 1=Detail
    in property <int> current-page: 0;
    in property <int> page-count: 1;

    width: 1920px; height: 48px;
    background: Theme.bg1;

    top-sep := Rectangle {
        x: 0; y: 0; width: 1920px; height: 1px;
        background: Theme.separator;
    }

    left-hints := Text {
        x: 48px; y: 0px;
        width: 900px; height: 48px;
        text: nav-context == 1
            ? "↑↓ 控制项   ←→ 调节值   Enter 激活 / 切换   Esc 返回"
            : "←→ 翻页   ↑↓←→ 选择   Enter 进入   Esc 无操作";
        font-family: "JetBrains Mono";
        font-size: Theme.text-sm;
        color: Theme.text4;
        vertical-alignment: center;
    }

    page-label := Text {
        x: 1600px; y: 0px;
        width: 280px; height: 48px;
        text: "第 " + (current-page + 1) + " / " + page-count + " 页";
        font-family: "JetBrains Mono";
        font-size: Theme.text-sm;
        color: Theme.text3;
        horizontal-alignment: right;
        vertical-alignment: center;
        visible: nav-context == 0 && page-count > 1;
    }

    cache-rendering-hint: true;
}
```

---

## 10. Color and Typography Callouts

### 10.1 Token Usage Map (exhaustive)

| UI element | Token | Value |
|---|---|---|
| Page background (top half) | Theme.bg1 | #F5EEE6 (warm cream) |
| Page background (bot half) | Theme.bg3 | #D9E9F4 (sky) |
| StatusBar background | Theme.bg1 | #F5EEE6 |
| Separator lines (header/footer) | Theme.separator | #DCDAE1 |
| Tile surface (idle) | Theme.glass-card | rgba(255,255,255,0.62) |
| Tile surface (focused) | Theme.glass-card-strong | rgba(255,255,255,0.94) |
| Tile surface (soft) | Theme.glass-card-soft | rgba(255,255,255,0.40) |
| Tile border (idle) | Theme.glass-stroke | rgba(255,255,255,0.48) |
| Tile border (focused) | Theme.stroke-active | rgba(0,122,255,0.55) |
| Tile border (on) | rgba(52,199,89,0.6) | derived from Theme.green |
| Accent (focus, selection) | Theme.accent | #007AFF |
| ON state / toggle | Theme.green | #34C759 |
| Scene tile accent | Theme.purple | #AF52DE |
| Security tile accent | Theme.warm | #FF9500 |
| Energy tile accent | Theme.gold | #F7C872 |
| Music tile accent | Theme.purple | #AF52DE |
| Automation tile accent | Theme.teal | #5AC8FA |
| Activity tile accent | Theme.mint | #6EE8AE |
| Sensor tile accent | Theme.teal | #5AC8FA |
| Sensor temp (status bar) | Theme.warm | #FF9500 |
| Sensor humidity | Theme.teal | #5AC8FA |
| Sensor power | Theme.gold | #F7C872 |
| Warning badge | Theme.warm | #FF9500 |
| Unreachable state | Theme.text4 | #AEAEB2 |
| Primary text (names) | Theme.text1 | #1C1C1E |
| Secondary text (values) | Theme.text2 | #3C3C43 |
| Tertiary text (state, hints) | Theme.text3 | #8E8E93 |
| Dim text (room hint, footer) | Theme.text4 | #AEAEB2 |
| Type chip background | Theme.pill-off | #E8E6EE |
| Glow rectangle tint | rgba(0,122,255,0.08) | derived |
| ON tile tint | rgba(240,255,244,0.82) | derived from green |

**No new colors are introduced.** All values above are derivable from existing `theme.slint` tokens.

### 10.2 Typography Scale

| Element | Token | Size | Weight | Family |
|---|---|---|---|---|
| Clock in StatusBar | Theme.text-xl | 24px | 700 | JetBrains Mono |
| Date / weekday in StatusBar | Theme.text-sm | 12px | 400 | JetBrains Mono |
| Sensor values in StatusBar | Theme.text-md | 14px | 400 | JetBrains Mono |
| Connectivity labels in StatusBar | Theme.text-xs | 10px | 400 | JetBrains Mono |
| Tile name | Theme.text-lg | 18px | 600 | JetBrains Mono |
| Tile state text | Theme.text-sm | 12px | 400 | JetBrains Mono |
| Tile value text | Theme.text-md | 14px | 400 | JetBrains Mono |
| Tile room hint | Theme.text-xs | 10px | 400 | JetBrains Mono |
| Type chip | Theme.text-xs | 10px | 400 | JetBrains Mono |
| Footer hint text | Theme.text-sm | 12px | 400 | JetBrains Mono |
| Footer page label | Theme.text-sm | 12px | 400 | JetBrains Mono |
| Detail device name | Theme.text-2xl | 32px | 700 | JetBrains Mono |
| Detail control labels | Theme.text-md | 14px | 500 | JetBrains Mono |
| Detail status/value | Theme.text-lg | 18px | 600 | JetBrains Mono |
| Material Icons glyphs | — | 24px (tile) / 48px (detail left) / 28px (StatusBar logo) | — | Material Icons |

**CJK note:** JetBrains Mono does not include CJK glyphs. The A7Z fontconfig falls back to a CJK font automatically. The implementor does not need to embed a CJK font — confirmed by existing codebase behavior.

### 10.3 Motion Summary

| Token | Value | Used for |
|---|---|---|
| Theme.motion-fast | 200ms | Focus enter/leave, pip opacity, glow appear, connectivity dots |
| Theme.motion-mid | 350ms | Toggle state change, icon color, tile appear |
| Theme.motion-slow | 500ms | Page flip (x-slide of page-container) |
| 400ms | 400ms | Detail page slide-in |
| 350ms | 350ms | Detail page slide-out |
| 600ms | 600ms | Loading pulse (hardcode — not a Theme token) |

---

## 11. Integration Notes for the Rust Implementor

### 11.1 Main Window Changes

In `main.slint`, replace the existing root content:
```slint
// REMOVE:
HorizontalLayout {
    sidebar-panel := GlassCard { ... }  // entire sidebar
    main-col := VerticalLayout { ... }  // tabs + device grid
}
BottomNavBar { ... }
```

Replace with:
```slint
// ADD:
import { AppScaffold } from "app-scaffold.slint";

// Inside AppWindow (after removing sidebar/main-col/BottomNavBar):
scaffold := AppScaffold {
    x: 0; y: 0;
    nav-context: root.nav-context;
    current-page: root.current-page;
    page-count: root.page-count;
    focused-index: root.focused-index;
    // ... wire all properties
}
```

The existing overlay components (DoorbellOverlay, NotificationBanner, TimerSheet, SceneDetailDialog, TvRemoteDialog, AcPanelDialog, BleDetailDialog, CameraDialog, LockScreen) remain as siblings of `AppScaffold` inside `AppWindow` — they float above via z-order. Their wiring to Rust callbacks is unchanged.

`DeviceDetailDialog` (show-device-dialog) is **retired** as a floating overlay — its functionality is absorbed into `DeviceDetailPage`. The `device-detail-dialog.slint` component file is kept for reference but is no longer imported or instantiated.

### 11.2 New Rust State Required

```rust
pub enum NavContext {
    TileGrid = 0,
    Detail = 1,
}

pub enum TileKind {
    Device,
    Scene,
    Security,
    Energy,
    Music,
    Automations,
    Activity,
    Sensor,
}

pub struct BigPictureState {
    pub nav_context: NavContext,

    // TileGrid state
    pub current_page: usize,
    pub focused_index_in_page: usize,
    pub total_pages: usize,
    pub items_on_current_page: usize,
    pub saved_page: usize,      // saved on Detail push; restored on pop
    pub saved_index: usize,

    // Detail state
    pub detail_tile_kind: TileKind,
    pub detail_device_id: String,
    pub detail_focused_control: usize,
    pub detail_control_count: usize,

    // Shared
    pub input_locked: bool,
    pub demo_mode: bool,
    pub demo_sequence_index: usize,
}
```

### 11.3 Slint Model Types (add to main.slint exports)

```slint
export struct DeviceTileData {
    name:           string,
    icon:           string,
    type-chip:      string,
    state-text:     string,
    value-text:     string,
    room-hint:      string,
    is-on:          bool,
    is-unreachable: bool,
    is-loading:     bool,
    is-appearing:   bool,
    is-removing:    bool,
    is-scene:       bool,
    is-special:     bool,
    tile-kind:      string,    // "device"|"scene"|"security"|"energy"|"music"|"automations"|"activity"|"sensor"
    is-wide:        bool,
    grid-col:       int,
    grid-row:       int,
    device-id:      string,
}
// RoomTileData is RETIRED — no room navigation level.
```

### 11.4 Files to Create

```
ui/
  app-scaffold.slint           ← new (Section 9.1)  replaces big-picture-page.slint
  status-bar.slint             ← new (Section 9.5)  replaces breadcrumb-bar.slint
  hint-bar.slint               ← new (Section 9.6)
  tile-grid-page.slint         ← new (Section 9.2)  replaces device-tile-grid.slint
  device-detail-page.slint     ← new (Section 9.4)  replaces device-detail-dialog.slint overlay
  components/
    device-tile.slint          ← new (Section 9.3)
```

Existing files to **keep and reuse as overlays** (unchanged):
- `ui/theme.slint`
- `ui/components/glass-card.slint`
- `ui/components/timer-sheet.slint`
- `ui/components/scene-detail-dialog.slint` — used as SceneDetailPage right-panel content template
- `ui/components/doorbell-overlay.slint`
- `ui/components/notification-banner.slint`
- `ui/components/tv-remote-dialog.slint`
- `ui/components/ac-panel-dialog.slint`
- `ui/components/ble-detail-dialog.slint`
- `ui/components/camera-dialog.slint`
- `ui/components/lock-screen.slint`
- `ui/components/security-page.slint` — used as SecurityDetailPage right-panel content
- `ui/components/energy-page.slint` — used as EnergyDetailPage right-panel content
- `ui/components/activity-row.slint` — used inside ActivityDetailPage
- `ui/components/automation-row.slint` — used inside AutomationsDetailPage
- `ui/components/music-card.slint` — adapted for MusicDetailPage right panel
- `ui/components/ec-hero.slint` — used inside SensorDetailPage
- `ui/components/power-curve.slint` — used inside EnergyDetailPage
- `ui/components/sensor-card.slint` — may be used in StatusBar extension or SensorDetailPage
- `ui/components/family-strip.slint` — adapted: presence dots shown in StatusBar
- `ui/components/status-pill.slint` — used for BLE pill concept in StatusBar

Existing files to **retire** (no longer needed):
- `ui/components/room-row.slint` — no room navigation level
- `ui/components/bottom-nav-bar.slint` — no tab bar
- `ui/components/tab-bar.slint` — no tab bar
- `ui/components/room-bar.slint` — no room bar
- `ui/components/favorite-tile.slint` — favorites shown as first device tiles
- `ui/components/device-detail-dialog.slint` — replaced by DeviceDetailPage in-page
- `ui/components/aq-advice-bar.slint` — content moved into StatusBar AQ pill

---

## 12. Open Questions / Implementor Decisions Deferred

1. **Keyboard-driven slider in DeviceDetailPage:** The spec describes a slider for brightness/color-temperature. Slint's built-in `Slider` requires mouse/touch. Implement as a custom `Rectangle` with a thumb position driven by ←/→ key events when control row 1 is focused. The existing `AcPanelDialog` slider pattern is the reference implementation — adapt it for keyboard-only operation.

2. **Scene tile activation vs detail:** When Enter is pressed on a scene tile, should it activate immediately or push SceneDetailPage? This spec assumes it always pushes SceneDetailPage (showing the action list + activate button) to avoid accidental one-press scene activation. If the UX owner prefers immediate activation, the `tile-selected` callback should call `scene-activated(scene-id)` without pushing a detail page. This is a single-line behavioral change in Rust.

3. **Family member toggle in new model:** In the original UI, `FamilyStrip` had a `toggle-presence(id)` callback, allowing tap-to-toggle a member's presence. In the new model, family presence dots are shown in StatusBar global chrome with no interaction (StatusBar is not part of the navigable tile grid). If toggling is desired, it should be implemented as a keyboard shortcut (e.g., `F1..F4`) or moved to a dedicated "家庭" special tile on the grid. This spec defers the decision: family dots in StatusBar are visual-only.

4. **Detail page content for special tiles (security, energy, etc.):** This spec describes the two-panel layout for all special tile detail pages, but the right-panel content for each special kind reuses existing full-page components (`SecurityPage`, `EnergyPage`, etc.). The implementor must adapt these components to fit the right-panel geometry (w=1032, h=860) rather than the full-screen geometry they currently use. Minor layout adjustments are expected; no redesign is required.

5. **SensorStrip retirement:** The old `SensorStrip` component (h=36) is no longer a separate UI element — its content is absorbed into the StatusBar. The component file `sensor-strip.slint` (from v1 spec) should not be created. The existing `sensor-card.slint` components may still be used inside `SensorDetailPage`.

6. **Sensor summary tile position and page assignment:** This spec places the 2-wide EC200U sensor tile as the last item in the flat tile list, which means it always appears on the final page. An alternative is to pin it to a fixed grid position (e.g., always last slot of page 1 regardless of device count). The autoflow algorithm in Section 4.2 assigns it as the last item; changing this requires a manual position override in Rust before passing the model to Slint.

---

*End of spec. Version 2.0. Total sections: 12. Navigation depth: 2 (TileGrid ↔ Detail). All original UI features accounted for. The implementor has all information needed to proceed without design decisions.*
