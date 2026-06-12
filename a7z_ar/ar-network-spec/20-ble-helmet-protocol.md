# 200helmet BLE Protocol Specification

**Audience**: Embedded engineer implementing the `200helmet` ESP32 (or equivalent) firmware.
**Consumer**: AR HUD glasses on Radxa A7Z (`ar-hud-slint`), pre-existing BlueZ-based scanner/parser at `E:\2026socgit\a7z_ar\ar-hud-slint\src\ble.rs`.
**Status**: v1. Backward-compatible with the existing `XR_HUD_ESP32` line protocol so legacy units stay supported; new V2 fields are additive.

---

## 0. TL;DR for the implementer

- Advertise GAP name **`200helmet`** (exact, case-sensitive, no MAC suffix).
- Run as a **GATT peripheral**. One primary service, one Notify-capable characteristic.
- Push UTF-8 ASCII `KEY:value;KEY:value;...\n` frames at the cadences in §3.
- Frames ≤ 180 bytes each (one MTU on default ATT_MTU=185).
- No back-channel write is required from glasses → helmet for the bike HUD to work.

If you already had a working `XR_HUD_ESP32` firmware, **rename the GAP name to `200helmet` and add the V2 fields** in §2.2. That is the entire delta.

---

## 1. BLE link layer

| Item | Value |
|------|-------|
| GAP advertised name | `200helmet` (no suffix; the A7Z-side switcher matches this string exactly) |
| Advertised service UUIDs | include the network-membership UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` **and** the telemetry service `4fafc201-1fb5-459e-8fcc-c5c9c331914b` so the A7Z discovery filter surfaces the helmet in a crowded RF room |
| Connectable | yes, ADV_IND (default LE undirected) |
| Advertising interval | 100–200 ms while unpaired; can throttle to 1000 ms once connected |
| Pairing | **None / Just Works** (no PIN). Bonding optional, not required by the consumer. |
| TX power | ≥ 0 dBm so the A7Z (USB BT, ~3 m on the rider) can scan reliably |
| Roles | Peripheral only |
| Connection interval (after connect) | 30–60 ms preferred (matches HR/speed cadence) |

The A7Z's `ar-mode-switcher` daemon expects `200helmet` to appear in `bluer::Adapter::discover_devices` within a 5-second scan window. If the advertised name is anything else, the eyewear stays in scan mode and never switches to bike mode.

---

## 2. GATT structure

### 2.1 Service & characteristic UUIDs

Reuse the legacy `XR_HUD_ESP32` service so existing parsers work unchanged:

| Role | UUID | Properties |
|------|------|------------|
| Primary service | `4fafc201-1fb5-459e-8fcc-c5c9c331914b` | — |
| Telemetry characteristic | `beb5483e-36e1-4688-b7f5-ea07361b26a8` | **Notify** + **Read** |

The glasses subscribe to Notify on the telemetry characteristic immediately after connect. If Notify is unavailable (e.g. controller bug), they fall back to polling Read at 500 ms (already implemented in `ble.rs`).

You MAY expose a write characteristic for future commands (LED dim, beep, etc.) but it is not required and the glasses do not currently use one.

### 2.2 Frame schema (telemetry characteristic body)

Format: UTF-8 text, semicolons between fields, `\n` terminates one frame. Order is irrelevant. Unknown keys MUST be ignored by the consumer (forward-compat). Missing keys → previous value held.

```
HR:142;SPD:28;DEST:围头路;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n
LAT:24.5005;LON:118.6400;BRG:90.0\n
HR:142;SPD_KMH:28.4;HDG:90.5;SAT:9;BAT:87;DUR:1843;BT:1;ANT:1;GPS:1;RADAR_OK:1\n
RADAR:1,L1,42.3,8.0|R2,18.5,12.1\n
```

Each line is **one** Notify packet; the helmet may interleave any combination of the lines above. Glasses' `ParseState::apply_line` already eats every key listed below.

#### 2.2.1 Required keys (must send these or the bike HUD is partly blank)

| Key | Type | Unit / values | Notes |
|------|------|---------------|-------|
| `HR` | int | bpm | Heart rate from ANT+ chest strap or wrist sensor passthrough |
| `SPD` | int | km/h (legacy whole number) | Kept for backward compat with the original ESP32 firmware |
| `SPD_KMH` | float | km/h, one decimal | V2 spec — preferred over SPD. Glasses prefer this when both are present. |
| `HDG` | float | degrees 0–360, true north | Compass heading; drives the heading-up map rotation |
| `LAT` | float | WGS84 latitude, 4–6 decimals | GPS feed |
| `LON` | float | WGS84 longitude, 4–6 decimals | GPS feed |
| `SAT` | int | satellite count | ≥4 means `GPS:1` automatically (glasses derive this) |
| `BAT` | int | helmet battery percent 0–100 | Drives the battery pill |

#### 2.2.2 Recommended keys (V2 spec — populate when available)

| Key | Type | Unit / values | Notes |
|------|------|---------------|-------|
| `DUR` | int | seconds since ride start | Helmet keeps the clock; glasses display `T+ HH:MM:SS` |
| `BT` | bool 0/1 | rider phone link present | drives the BT pill |
| `ANT` | bool 0/1 | ANT+ strap connected | drives the ANT pill |
| `GPS` | bool 0/1 | GPS lock | If absent, glasses derive from `SAT >= 4` |
| `RADAR_OK` | bool 0/1 | rear radar online | When 0, all three lane bars fail-render |
| `BRG` | float | bearing degrees | Legacy alias for HDG; either works |

#### 2.2.3 Navigation overlay (optional, only when active turn-by-turn)

| Key | Type | Notes |
|------|------|-------|
| `DEST` | UTF-8 string | destination label, ≤16 char |
| `TIME` | string `MM:SS` or `HH:MM` | ETA |
| `DIST` | string e.g. `3.2km` | remaining distance |
| `LOC` | UTF-8 string | current street name |
| `TURN` | enum `L`/`R`/`S`/`U`/`SL`/`SR`/`-` | next turn direction |
| `TDIST` | string e.g. `200m` | distance to next turn |
| `LS` | bool 0/1 | left turn signal LED state |
| `RS` | bool 0/1 | right turn signal LED state |

#### 2.2.4 Rear radar (optional, only if helmet has a radar add-on)

One line, pipe-separated threats:

```
RADAR:<frame_id>,<threat>[|<threat>...]\n
threat := <lane>,<dist_m>,<closing_kmh>
lane   := L1|L2|L3   (1=left, 2=center, 3=right rear lane)
dist_m       := float metres (0–200; >200 dropped)
closing_kmh  := float, signed; positive = closing
```

Up to 3 threats per frame. Glasses pick the closest per lane and stack into the three on-screen bars. If no `RADAR:` line is ever sent, glasses display "RADAR OFFLINE".

#### 2.2.5 Optional line integrity (mixed-fleet testing)

On a busy multi-device bench you MAY append an NMEA-style checksum before the
`\n`: `*HH`, where `HH` is the 2-hex-digit XOR of every byte of the line
*before* the `*`. Example: `HR:142;SPD:28*1F\n`. The consumer validates the
checksum when a `*` is present and **drops the line on mismatch**; lines with no
`*` are accepted exactly as before (back-compat). You MAY also send a
`SRC:200helmet` key so logs attribute each line to its device. Both are ignored
by legacy parsers (unknown keys / trailing suffix), so adding them is safe.

---

## 3. Cadence

The glasses rebind UI properties at 50 ms ticks; they don't need higher-than-20 Hz from BLE.

| Frame mix | Suggested rate |
|-----------|----------------|
| `HR;SPD_KMH;HDG;SAT;BAT;DUR;BT;ANT;GPS;RADAR_OK` (status snapshot) | **5 Hz** (every 200 ms) |
| `LAT;LON` | **5 Hz** (interleaved with status) |
| `RADAR:` (only when threats exist) | **10 Hz** during active threat, idle otherwise |
| Navigation overlay (DEST/TURN/...) | **1 Hz** or only on change |

Total air-time per second @ default ATT_MTU is well under 25 kbps. Even on a 1 Mbps PHY this leaves plenty of headroom.

---

## 4. Error / disconnect semantics

- If the link drops, the helmet MUST resume advertising within 1 s so the glasses' switcher can re-discover and reconnect.
- The glasses never write to the helmet; they don't expect any inbound from helmet beyond Notify. No `Notify ACK` / heartbeat needed.
- Helmet MAY include a free-form `STATUS:<text>` line for log debugging (consumer ignores it).

---

## 5. End-to-end behaviour the glasses expect

1. Helmet powers up → starts advertising `200helmet` within 2 s.
2. A7Z `ar-mode-switcher` scans, sees `200helmet`, starts `ar-hud.service`.
3. `ar-hud.service` opens BlueZ adapter, connects to the helmet's GATT, subscribes Notify.
4. Helmet pushes frames at the cadences in §3.
5. Glasses render HR / speed / heading-up map / radar lane bars / turn cue.
6. Helmet powered off OR link drops for > 10 s → switcher goes back to scanning, eventually starts smart-home mode.

A successful integration is: power on helmet near A7Z (already on, no eyewear-side action) → within ~7 s the bike HUD is fully live with non-zero data.

---

## 6. Test fixture (for the helmet engineer)

A Linux laptop with BlueZ ≥ 5.50 + `bluez-peripheral` (PyPI) can stand in for the helmet during glasses development. Reference snippet:

```python
# pip install bluez-peripheral
import asyncio, time
from bluez_peripheral.gatt.service  import Service
from bluez_peripheral.gatt.characteristic import characteristic, CharacteristicFlags
from bluez_peripheral.advert       import Advertisement
from bluez_peripheral.util         import Adapter, get_message_bus

SVC = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
CHR = "beb5483e-36e1-4688-b7f5-ea07361b26a8"

class HelmetSvc(Service):
    def __init__(self):
        super().__init__(SVC, True)
    @characteristic(CHR, CharacteristicFlags.NOTIFY | CharacteristicFlags.READ)
    def telemetry(self, options):
        return b""

async def main():
    bus = await get_message_bus()
    svc = HelmetSvc(); await svc.register(bus)
    adv = Advertisement("200helmet", [SVC], 0, 60); await adv.register(bus, Adapter("hci0"))
    hr = 90; spd = 25.0
    while True:
        line = f"HR:{hr};SPD_KMH:{spd:.1f};HDG:90.0;LAT:24.5005;LON:118.6400;SAT:9;BAT:87;DUR:{int(time.time())%3600};BT:1;ANT:1;GPS:1;RADAR_OK:1\n"
        svc.telemetry.changed(line.encode())
        hr = (hr % 30) + 90; spd = (spd + 0.3) % 50
        await asyncio.sleep(0.2)

asyncio.run(main())
```

This advertises as `200helmet` and pushes the minimum required key set at 5 Hz. Pair this with an A7Z that has `ar-mode-switcher` enabled, and the bike HUD should come up automatically.

---

## 7. Compatibility matrix

| Consumer firmware | What it reads | Result if helmet sends V2 |
|------------------|--------------|--------------------------|
| Legacy `XR_HUD_ESP32`-targeted glasses (before V2 work) | `HR;SPD;DEST;TIME;DIST;LOC;TURN;TDIST;LS;RS;LAT;LON;BRG` | V2 keys silently ignored. HR + speed + nav still render. |
| Current `ar-hud-slint` (V2) | All keys in §2.2.1–2.2.4 | Full HUD: speed precision, heading-up map, radar bars, battery, status pills. |

Both consumer versions accept the same wire format; the V2 firmware simply has more fields to populate. **Always send the legacy `SPD` integer alongside `SPD_KMH` so degraded firmware still has a number on screen.**

---

## 8. Open questions for the helmet engineer

- [ ] Does `200helmet` MAC address need to be stable across resets? (Glasses key on GAP name only, so MAC churn is fine.)
- [ ] Will the helmet ever boot without GPS lock? If yes, what default `LAT;LON` to send? Suggest omitting both keys until first fix, glasses will hold the last value.
- [ ] Is there a button on the helmet to manually force re-advertise / re-pair? Useful for field debug; not required.
- [ ] PSK / bonding required by local regulation? (Default JustWorks above is the simplest.)
