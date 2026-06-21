# Radar Threat Frame — bearing model (sensor → A7Z)

How a 360° threat picture reaches the bike HUD's `OmniThreatRingV2`
(`AR riding design/spec/Components.md`). It **generalises the rear-only `RADAR:`
line** of `20-ble-helmet-protocol.md` §2.2.4 from **lane** to **bearing**, so the
*same* A7Z parser serves both a future real rear radar (over the helmet
BLE→socket path) and the VLP-16 LiDAR point cloud (over WiFi from the gateway).

---

## 1. Why the gateway produces it (not the A7Z)

The richest omni source today is a Velodyne **VLP-16 LiDAR** (UDP `6699`
broadcast). But it is **wired Ethernet on the qsm368 / RK3568 gateway side**,
where `smart-home-ui/board-services/lidar-bev-server.py` already binds `6699`.
The A7Z is **WiFi-only** (`wlan0`, `192.168.3.203`), and an AP generally does
**not** forward a wired segment's UDP *broadcast* to wireless clients — so the
A7Z cannot reliably sniff `6699` itself. Therefore the **gateway** decodes the
cloud, reduces it to per-bearing nearest threats, and **unicasts** the compact
frame to the A7Z over WiFi (unicast crosses the wired↔wireless bridge fine;
broadcast does not).

---

## 2. Wire format

One ASCII line, `\n`-terminated — same family as the helmet `KEY:value;…` /
`RADAR:` protocol:

```
RADAR:<frame_id>,<bearing_deg>,<dist_m>,<closing_kmh>[|<bearing_deg>,<dist_m>,<closing_kmh> …]\n
```

| Field | Type | Meaning |
|-------|------|---------|
| `frame_id` | u16 (wraps) | lets the consumer detect drops |
| `bearing_deg` | float | **heading-relative**, `0` = dead ahead, clockwise (`90`=right, `180`=rear, `270`=left), range `[0,360)` |
| `dist_m` | float | nearest return in that bearing, metres |
| `closing_kmh` | float | positive = approaching faster than the rider. **Optional / `0` if unknown** — `OmniThreatRingV2` does not render it today (LiDAR has no Doppler; derive by frame-differencing later) |

- Up to **12 threats** per line (one per 30° sector); the producer must have
  already reduced to **nearest-per-bearing**.
- Optional trailing `*HH` XOR checksum (same rule as `20-…` §2.2.5). Any line
  that fails the checksum is dropped — never mutates UI state.

Online/health reuses the existing status key verbatim:

```
RADAR_OK:1      # 0 → OmniThreatRingV2 fail-renders the whole ring
```

### Cadence
| Line | Rate |
|------|------|
| `RADAR:` (only when ≥ 1 threat) | **10 Hz** during active threats, idle otherwise |
| `RADAR_OK` (in the status snapshot) | 5 Hz, with the rest of the status line |

---

## 3. Transport (gateway → A7Z, over WiFi)

**Primary — UDP unicast.** Gateway sends each line as a datagram to
`udp://192.168.3.203:6691` (`AR_RADAR_PORT`, default `6691`). Low-latency,
decoupled from the home data plane, no broadcast. LAN-local; no auth (same
trust level as the helmet BLE link).

**Alternative — WS frame.** A
`{"kind":"radar","frame_id":…,"ok":true,"threats":[{"bearing":…,"dist":…,"closing":…}]}`
frame on the existing `/api/ar/ws` AR channel (`30-wifi-gateway-api.md`),
reusing its Bearer-token + reconnect. Heavier (FastAPI WS, couples to the home
data plane); pick this only if a second UDP listener on the A7Z is undesirable.

---

## 4. Producer (gateway side)

1. Bind UDP `6699`, decode VLP-16: azimuth `az/100°`, range `dist × 0.002 m`,
   elevation per the 16-channel `OMEGA` table.
2. Filter: drop ground (low-elevation channels / `z` below a height gate) and
   self-returns (`r < 0.5 m`).
3. `bearing = (az − az0) mod 360`, where **`az0`** is the LiDAR's forward-mounting
   azimuth (calibration constant; `0` for a bench rig facing forward).
4. Bin into `N` sectors (default 12 × 30°); per sector keep the **nearest** valid
   range (with a K-point noise floor).
5. Optional `closing_kmh = −Δrange/Δt` per tracked sector across revolutions.
6. Emit the `RADAR:` line at the cadence above; set `RADAR_OK` on revolution
   freshness.

---

## 5. Consumer (A7Z side)

The line is parsed by the **same `ParseState` family** as the helmet telemetry
(`ar-hud-slint/src/ble.rs`), with a new `RADAR` branch that fills
`radar_threats: Vec<RadarThreat{ bearing_deg, dist_m, closing_kmh }>`. `ar-hud`
then bins `bearing → sector` and drives `OmniThreatRingV2`.

> **Consumer implemented (2026-06-20, not yet committed).** `ParseState` now
> parses `RADAR:` / `RADAR_OK` lines (with `*HH` checksum + frame_id ordering)
> into `radar_threats`; `RadarThreat.lane` is now `bearing_deg`; `radar_udp.rs`
> runs this Mode-A path; `OmniThreatRingV2` renders the ring. Verified on the
> board (`cargo test --release` 14/14 + visual acceptance on the glasses).

---

## 6. Identity / addressing

| Item | Value |
|------|-------|
| A7Z radar UDP port | `192.168.3.203:6691` (`AR_RADAR_PORT`) |
| Gateway LiDAR ingest | UDP `6699` (VLP-16 broadcast, gateway-local) |
| Bearing origin | heading-relative, `0°` ahead, clockwise |
| Sectors | default `12` (30°), tunable 8–16 |
| Forward-mount calibration | `az0` (LiDAR azimuth that points along travel) |

> **Board note.** This contract targets whichever board owns the VLP-16 and can
> reach the A7Z LAN — current plan calls it an **RK3588** radar producer. The
> smart-home gateway elsewhere in this repo is an **RK3568** (QSM368ZP); if the
> LiDAR/point-cloud producer is a *separate* RK3588 board, that is fine — only
> the §1 "gateway" wording needs reconciling once the board is confirmed.

---

## 7. RK3588 sender — implementation contract

Everything the producer board (RK3588) must do to feed the A7Z. Wire bytes in
§2 still apply; this section pins down **connection, addressing, cadence and
liveness** so the sender can be implemented standalone.

### 7.1 Network prerequisite
- The RK3588 MUST be on the **same LAN as the A7Z: `192.168.3.0/24`** (wired or
  wireless — irrelevant, as long as the AP/router routes unicast between them).
- A7Z is `192.168.3.203` on `wlan0` (WiFi). Its IP is DHCP-assigned — **reserve
  `.203` on the router** (or use the subscribe handshake below, which is
  DHCP-proof).
- **Unicast only.** Do NOT use broadcast/multicast: the AP will not reliably
  forward them onto the A7Z's WiFi. This is the whole reason the producer lives
  here and not on the A7Z (see §1).

### 7.2 Transport
- **UDP**, connectionless, fire-and-forget. No retransmit — a dropped frame is
  superseded by the next at 10 Hz.
- One `\n`-terminated **UTF-8 text** line per datagram (no binary → no
  endianness). Keep each datagram < 1400 B (actual ≈ 300 B); never fragment.

### 7.3 Endpoint / discovery — two modes

**Mode A — subscribe-driven (RECOMMENDED, DHCP-proof, multi-client).**
- RK3588 binds `udp/6692` (`AR_RADAR_SUB_PORT`) and listens for subscriptions.
- A7Z binds `udp/6691` (`AR_RADAR_PORT`) and, every **3 s**, sends a datagram
  `AR-RADAR-SUB v1\n` **from src port 6691** to `udp://<rk3588-ip>:6692`.
- RK3588 records each subscriber's source `(ip, port)` and **streams the frames
  back to that address** (so replies land on the A7Z's 6691 listener). It needs
  **no preconfigured A7Z IP** — it learns it from the SUB source.
- RK3588 **drops a subscriber after 10 s** with no renewed SUB.
- A7Z needs only one config value: `AR_RADAR_HOST = <rk3588-ip>`.

**Mode B — static push (fallback).**
- RK3588 is configured with `A7Z = 192.168.3.203:6691` and streams
  unconditionally. Use only with a reserved `.203`; no discovery, single client.

### 7.4 Liveness / health
- Send `RADAR_OK:1\n` as a **heartbeat at ≥ 2 Hz even with zero threats**, so the
  A7Z knows the sensor is alive (the empty ring runs its "alive" sweep).
- If the LiDAR revolution goes stale (no fresh sweep > 500 ms) → send
  `RADAR_OK:0\n` → the A7Z fail-renders the whole ring.
- The A7Z also self-protects: **no datagram at all for 1 s → fail-render**
  regardless. The producer MUST therefore emit *something* at least every < 1 s.

### 7.5 Ordering
- `frame_id` is an unsigned decimal that **increments per emitted `RADAR:` line
  and wraps 0–65535**. UDP may reorder; the consumer keeps the last accepted id
  and drops a frame that is "older" within a half-range wrap window.

### 7.6 Producer obligations (before emitting)
1. Decode VLP-16: azimuth `az/100°`, range `dist × 0.002 m`, elevation per the
   16-channel `OMEGA` table.
2. Filter out: ground returns (low-elevation channels / `z` below a height
   gate), self-returns (`r < 0.5 m`), and `dist > 200 m`.
3. `bearing = (az − az0) mod 360`; result is **heading-relative, 0 = travel
   direction, clockwise**. Document the `az0` used.
4. **Bin into 12 sectors (30° each); emit at most one threat per sector** = the
   nearest valid `dist_m`. ≤ 12 threats per line.
5. Optional `closing_kmh = −Δrange/Δt` per tracked sector across revolutions;
   send `0` if not derived.
6. Optionally append `*HH` (§2.2.5) and/or a `SRC:rk3588-lidar` key.

### 7.7 Cadence (sender side)
| Line | Rate |
|------|------|
| `RADAR:` (only when ≥ 1 threat) | **10 Hz** |
| `RADAR_OK:` heartbeat | **2 Hz** (and immediately on any 0↔1 transition) |
| (A7Z → RK3588 `AR-RADAR-SUB`, Mode A) | every **3 s** |

### 7.8 Worked examples (literal datagrams)
```
RADAR:1024,135.0,30.4,18.0|180.0,95.0,0.0|225.0,62.1,8.0\n
        └ right-rear 30.4 m closing 18 → CRITICAL red arc, lower-right
                          └ dead-rear 95 m → TRACKED green, bottom
                                       └ left-rear 62 m → CLOSING amber, lower-left
RADAR:1025,135.0,29.8,19.2*4B\n          (single threat, with checksum)
RADAR_OK:1\n                              (heartbeat, no threats)
RADAR_OK:0\n                              (LiDAR stale → ring fail-renders)
```
A7Z→RK3588 subscription datagram (Mode A): `AR-RADAR-SUB v1\n`

### 7.9 Addressing summary (additions to §6)
| Item | Value |
|------|-------|
| A7Z radar listen / SUB src port | `udp/6691` (`AR_RADAR_PORT`) |
| RK3588 subscription listen port | `udp/6692` (`AR_RADAR_SUB_PORT`) |
| SUB renewal / subscriber timeout | 3 s / 10 s |
| A7Z fail-render timeout | 1 s with no datagram |
| frame_id | u16, monotonic++, wraps |
