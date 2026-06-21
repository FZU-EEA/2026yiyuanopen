# AR Radar (omnidirectional threat) — BLE GATT protocol

A **BLE-transport variant** of the radar threat frame
(`40-radar-threat-frame.md`): the omni threat source is a **BLE peripheral** the
A7Z connects to as central, instead of pushing frames over WiFi UDP. The
per-bearing frame payload is unchanged (40 §2) — **only the carrier changes**
(GATT Notify instead of UDP datagrams).

---

## 1. Roles
- **Peripheral** = the radar producer (RK3588 + VLP-16). GATT server, GAP name **`ar_radar`**.
- **Central** = A7Z, the **sole BLE central** (`ar-ble-hub` / `ar-glove` hub owns
  hci0). It connects `ar_radar`, subscribes Notify, and **relays the line stream
  to `ar-hud` over `/run/ar-helmet.sock`** → `ParseState` `RADAR` branch →
  `OmniThreatRingV2`.

## 2. Why BLE (vs the WiFi UDP path of 40)
- The A7Z is already the sole BLE central for helmet + gloves; radar becomes a
  **4th peripheral** under the same membership-UUID / name-anchored model — no new
  transport stack on the A7Z.
- No WiFi/AP dependency and **no wired→wireless broadcast problem** (40 §1).
- **Liveness is free**: BLE link up/down ⇒ radar online/offline; the hub
  fail-renders the ring on disconnect — no heartbeat timeout needed.
- Cost: lower bandwidth than WiFi and it shares the AIC8800 **single-LE-initiator**
  scheduling (one more device to reconnect-by-name). A 12-sector threat frame
  (≤ ~300 B at 10 Hz) is well within BLE throughput.

## 3. Service & characteristic UUIDs
Allocated from the AR network family `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a00XX`;
extends the registry in `00-network-architecture.md` §3.3.

| Role | UUID | Properties |
|------|------|------------|
| network-membership marker (in ADV) | `5c8e7a00-…-0000` | advertised |
| radar **service** | `5c8e7a00-…-0005` | — |
| radar **threat-line** characteristic | `5c8e7a00-…-0006` | **Notify** (+ Read fallback) |
| radar **control** characteristic (optional, future) | `5c8e7a00-…-0008` | Write |

**One** Notify characteristic (`…0006`) carries the whole line stream — both
`RADAR:` and `RADAR_OK:` lines — exactly like the helmet's single telemetry
characteristic. The central subscribes Notify right after connect; if Notify is
unavailable it polls Read at 500 ms (mirrors helmet `ble.rs`).

## 4. Frame schema (Notify payload)
Identical grammar to `40-radar-threat-frame.md` §2 — UTF-8, `\n`-terminated lines:

```
RADAR:<frame_id>,<bearing_deg>,<dist_m>,<closing_kmh>[|<bearing_deg>,<dist_m>,<closing_kmh> …]\n
RADAR_OK:<0|1>\n
```

- `bearing_deg`: heading-relative, `0` = ahead, clockwise (`90`=right, `180`=rear,
  `270`=left), `[0,360)`. `dist_m`: nearest return per bearing, metres.
  `closing_kmh`: optional, `0` if unknown (no Doppler).
- ≤ **12** threats per `RADAR:` line (one per 30° sector); the producer reduces to
  nearest-per-bearing.
- Optional trailing `*HH` XOR checksum (20 §2.2.5 rule); a present-but-invalid
  checksum **drops the whole line**.

### 4.1 MTU & fragmentation
- After connect the central negotiates a larger **ATT MTU** (BT 5.4 / AIC8800D80
  supports ≥ 247). One Notify (ATT_HVN) carries up to `MTU − 3` bytes.
- A line longer than one Notify is **split across consecutive Notify packets**;
  the central's `ParseState` buffers raw bytes and frames only on `\n`, so **no
  app-level fragmentation header is needed** — `\n` is the sole frame boundary.
  The grammar is ASCII-only, so a packet boundary may fall anywhere.
- The peripheral SHOULD keep each `RADAR:` line within one Notify when MTU allows
  (cap threats); it MAY split otherwise.

## 5. Cadence
| Line | Rate |
|------|------|
| `RADAR:` (only when ≥ 1 threat) | **10 Hz** |
| `RADAR_OK:` heartbeat | **≥ 2 Hz** (and immediately on any 0↔1 change) |

Connection interval **15–30 ms** comfortably carries 10 Hz Notify (cf. glove input
interval, `10-ble-connection-scheme.md` §6).

## 6. Central (A7Z) behaviour
- The **hub** (`ar-ble-hub` / `ar-glove`) — not `ar-hud` — owns the radio. It adds
  `{membership, radar-svc}` to its BlueZ discovery filter, connects `ar_radar` **by
  GAP name** (MAC may churn → the name is the anchor), negotiates MTU, subscribes
  Notify on `…0006`, and **relays the raw line stream to `/run/ar-helmet.sock`**
  (the same pipe as helmet telemetry).
- `ar-hud`'s `ParseState` already parses `RADAR:` / `RADAR_OK:` → `radar_threats`
  → `OmniThreatRingV2`, so **`ar-hud` needs no change**; only the hub gains a radar
  reader (sibling of the helmet reader in `l2cap.rs`).
- **Liveness**: on BLE disconnect the hub emits `RADAR_OK:0` (or stops relaying) →
  ring fail-renders; on reconnect it resumes. Single-initiator note: radar
  reconnect uses the same cooperative yield / name-rescan as the helmet.
- **Budget**: helmet + 2 gloves + radar = **4 LE links** of ~14 (10 §6) — ample.

## 7. Peripheral (RK3588) behaviour
- Advertise **connectable**, GAP name `ar_radar`, include the **membership UUID**
  (and the radar service UUID) in the ADV / scan-response so the hub's filter sees
  it.
- Produce the frame content exactly as `40-radar-threat-frame.md` §4 / §7.6
  (decode VLP-16 → filter ground/self → `bearing = (az − az0) mod 360` → 12-sector
  nearest). **Only the transport differs** (GATT Notify vs UDP).
- After connect: support **ATT MTU exchange** (≥ 185 recommended); stream lines on
  Notify `…0006` at the §5 cadence.
- LE random address is fine (name is the anchor). On disconnect, resume
  advertising within 1 s (helmet §4) so the hub re-discovers.

## 8. Identity registry additions (→ `00-network-architecture.md`)
- GAP name: **`ar_radar`** (radar peripheral).
- service `…0005`; threat-line char `…0006` (Notify); optional control char
  `…0008` (Write).

## 9. Disconnect / error
- Link drop ⇒ radar offline ⇒ ring fail-render; the peripheral re-advertises within
  1 s; the central reconnects by name. No ACK / heartbeat beyond Notify (the BLE
  link layer already ACKs every PDU; the `*HH` checksum guards against firmware /
  reassembly faults, not on-air corruption).

## 10. BLE vs WiFi-UDP (40) — choosing a transport
| | BLE (this doc) | WiFi UDP (40) |
|--|----------------|---------------|
| A7Z dependency | BLE central (already present) | WiFi + known A7Z IP |
| broadcast problem | none | avoided via unicast |
| liveness | free (link state) | heartbeat + 1 s timeout |
| bandwidth | lower (threat-level only) | higher (could carry richer/raw data) |
| scheduling | shares AIC8800 single-initiator (4th link) | independent of BLE |
| consumer code | hub radar reader → existing socket + `ParseState` | `radar_udp.rs` |

Pick **BLE** for one coherent BLE fleet with no WiFi dependency; pick **WiFi-UDP**
when the producer is already WiFi-attached and you may later stream richer data.

## Appendix — optional compact binary frame
For a bandwidth-tight link you MAY use a binary Notify instead of ASCII (then the
central needs a binary parser, not the line `ParseState`):

```
u16 frame_id | u8 flags (bit0 = radar_ok) | u8 count |
count × { u8 bearing_half (deg/2, 0..179) ; u16 dist_cm ; i8 closing_kmh }
```

≈ `4 + 4×count` bytes (12 threats ≈ 52 B → one Notify, no fragmentation). ASCII is
**preferred** for parser reuse; use binary only if profiling demands it.

## 11. Reference implementation (peripheral)
`ref/ar_radar_ble_peripheral.py` — a deployable RK3588 peripheral: `bluez-peripheral`
GATT server (advertises `ar_radar` + membership UUID, service `…0005`, Notify char
`…0006`) + a numpy VLP-16 decoder (UDP 6699 → ground/self filter → `bearing =
(az − az0) mod 360` → 12-sector nearest) that streams sparse `RADAR:` / `RADAR_OK:`
lines at 10 Hz / 2 Hz, chunked to the MTU. The decode/binning is verified against
the A7Z consumer's `nearest_per_sector` (same `((bearing+15)/30) % 12`). The BLE
plumbing needs the board + `pip install bluez-peripheral numpy` + a VLP-16 to test.
