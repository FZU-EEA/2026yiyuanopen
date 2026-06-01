# Dynamic Device Protocol — Phase 10

> **Scope**: WebSocket channel between the A7Z AR glasses (client) and the
> smart-home backend (server).  Phase 10 adds four new server-to-client frame
> kinds on top of the existing Phase 9 channel without breaking any legacy
> consumer.

---

## 1. Wire Schema

All frames are JSON objects.  Every frame carries a `kind` discriminator so
the client can route it without inspecting other fields.  CamelCase aliases
are the canonical wire names; snake_case names are used only in server-side
Python source.

### 1.1 `inventory` — full device roster

Sent by the server immediately after a successful WebSocket upgrade (before
`hello`) and again whenever the device-set membership changes (a burst of
`device_added` / `device_removed` events is always followed by a fresh
`inventory` so the client can reconcile in a single pass).

```json
{
  "kind": "inventory",
  "inventory": {
    "revision": 42,
    "ts": 1748736000.123,
    "devices": [
      {
        "id": "dev-001",
        "name": "Living Room Light",
        "roomId": "room-living",
        "type": "light",
        "capabilities": ["toggle", "brightness"],
        "valueMin": 0.0,
        "valueMax": 100.0,
        "unit": "%",
        "valueLabel": "75 %",
        "on": true,
        "value": 75.0
      },
      {
        "id": "dev-002",
        "name": "Bedroom AC",
        "roomId": "room-bed",
        "type": "ac",
        "capabilities": ["toggle", "temperature"],
        "valueMin": 16.0,
        "valueMax": 30.0,
        "unit": "°C",
        "valueLabel": "22 °C",
        "on": false,
        "value": 22.0
      }
    ]
  }
}
```

**`ArInventory` fields**

| Wire name  | Type            | Description |
|------------|-----------------|-------------|
| `revision` | `int`           | Monotonically increasing snapshot counter. Clients that cache inventory skip re-render when they receive a `revision` they have already processed. |
| `ts`       | `float`         | Unix epoch (seconds, fractional) when this snapshot was projected. |
| `devices`  | `ArDeviceMeta[]`| Ordered list of all known devices at this revision. |

**`ArDeviceMeta` fields**

| Wire name    | Type       | Default | Description |
|--------------|------------|---------|-------------|
| `id`         | `string`   | —       | Stable device identifier. |
| `name`       | `string`   | —       | Human-readable label shown in the tile. |
| `roomId`     | `string`   | —       | Parent room for grid grouping. |
| `type`       | `string`   | —       | `light` \| `ac` \| `tv` \| `curtain` \| `fan` \| … |
| `capabilities` | `string[]` | `[]` | Capability tokens (see §1.5). |
| `valueMin`   | `float`    | `0.0`   | Minimum value for slider / range display. |
| `valueMax`   | `float`    | `100.0` | Maximum value for slider / range display. |
| `unit`       | `string`   | `""`    | Physical unit string, e.g. `%`, `°C`. |
| `valueLabel` | `string`   | `""`    | Pre-formatted display string, e.g. `"75 %"`. |
| `on`         | `bool`     | `false` | Current power state. |
| `value`      | `float`    | `0.0`   | Current numeric setpoint or level. |

---

### 1.2 `device_added` — new device joined the roster

```json
{
  "kind": "device_added",
  "device": {
    "id": "dev-099",
    "name": "Kitchen Fan",
    "roomId": "room-kitchen",
    "type": "fan",
    "capabilities": ["toggle", "volume"],
    "valueMin": 0.0,
    "valueMax": 3.0,
    "unit": "spd",
    "valueLabel": "off",
    "on": false,
    "value": 0.0
  }
}
```

The `device` object is a complete `ArDeviceMeta` — the client can add the tile
immediately without a follow-up request.  A full `inventory` frame with an
incremented `revision` is always sent after the burst completes (see §3).

---

### 1.3 `device_removed` — device left the roster

```json
{
  "kind": "device_removed",
  "deviceId": "dev-099"
}
```

| Wire name  | Type     | Description |
|------------|----------|-------------|
| `deviceId` | `string` | ID of the device that was removed. |

The client must drop the tile immediately and apply the focus-collapse rule
(see §2.3).

---

### 1.4 `device_changed` — mutable state update

Sent when a device's `on`, `value`, or `valueLabel` changes without any
structural change to the roster (no add / remove).  Rate-limited to ≤ 10 Hz
per device.

```json
{
  "kind": "device_changed",
  "deviceId": "dev-001",
  "on": true,
  "value": 60.0,
  "valueLabel": "60 %"
}
```

| Wire name    | Type     | Default | Description |
|--------------|----------|---------|-------------|
| `deviceId`   | `string` | —       | ID of the device whose state changed. |
| `on`         | `bool`   | —       | New power state. |
| `value`      | `float`  | —       | New numeric value. |
| `valueLabel` | `string` | `""`    | New pre-formatted display string. |

---

### 1.5 Capability token vocabulary

| Token        | Meaning |
|--------------|---------|
| `toggle`     | Device has an on/off switch; render a toggle control. |
| `brightness` | `value` is a brightness level in `[valueMin, valueMax]`; render a slider. |
| `color`      | Device supports RGB color selection (Phase 10.1, future). |
| `temperature`| `value` is a temperature setpoint in °C; render a numeric spinner. |
| `volume`     | `value` is a discrete speed/volume level; render a step control. |

---

## 2. Client-Side FSM

```
         ┌──────────┐
         │  INIT    │  (socket not yet open)
         └────┬─────┘
              │ socket open
              ▼
         ┌──────────┐
         │ AWAIT_INV│  waiting for first inventory frame
         └────┬─────┘
              │ kind == "inventory"
              ▼
         ┌──────────┐
    ┌───►│  LIVE    │◄────────────────────────────────────┐
    │    └────┬─────┘                                     │
    │         │                                           │
    │  ┌──────┴──────────────────────────────────────┐   │
    │  │              frame kind                      │   │
    │  ├──────────────┬──────────────┬───────────────┤   │
    │  ▼              ▼              ▼               ▼   │
    │ hello    telemetry_brief  device_update    inventory│
    │ alert    asr              scene_activated           │
    │ security_mode  (legacy — Phase 9 handlers)          │
    │                                                     │
    │         ┌──────────────┐                           │
    │         │ device_added │──► append tile, relayout  ├─┘
    │         ├──────────────┤
    │         │device_removed│──► drop tile, collapse    │
    │         ├──────────────┤    focus (§2.3)           │
    │         │device_changed│──► mutate tile in-place   │
    │         └──────────────┘                           │
    │                                                     │
    └─────────────────────────────────────────────────────┘
              │ socket close / error
              ▼
         ┌──────────┐
         │ RECONNECT│  back-off, then restart from INIT
         └──────────┘
```

### 2.1 On `inventory`

1. Replace the entire in-memory device list with `inventory.devices`.
2. Store `inventory.revision` as `cachedRevision`.
3. If the incoming `revision` equals `cachedRevision` (duplicate after
   reconnect), skip re-render but still update `ts`.
4. Trigger a full tile-grid layout pass.
5. If client was in `AWAIT_INV`, transition to `LIVE`.

### 2.2 On `device_added`

1. Append `device` to the in-memory device list (no full re-render needed).
2. Create a new tile for the device in the correct `roomId` bucket.
3. Trigger an incremental relayout for the affected room row only.
4. A follow-up `inventory` frame will arrive shortly with the updated
   `revision`; apply §2.1 when it does (idempotent upsert).

### 2.3 On `device_removed` — focus-collapse rule

1. Note the current focused tile index `F` and the total count `N`.
2. Remove the tile for `deviceId` from the in-memory list.
3. Trigger a relayout.
4. New focus index: `min(F, newN - 1)` where `newN = N - 1`.
   This collapses focus to the last tile if the removed tile was the last one,
   and keeps focus stable in all other positions.
5. If `newN == 0`, set focus to `null` (empty-state placeholder).

### 2.4 On `device_changed`

1. Locate the tile for `deviceId` in the in-memory list.
2. Mutate `on`, `value`, and `valueLabel` in-place — do **not** relayout.
3. Re-render only the affected tile's control area.
4. If both a `device_changed` and a legacy `device_update` arrive for the same
   `deviceId` in the same event-loop tick, prefer `device_changed` and discard
   the `device_update` (see §4 for backward-compat details).

### 2.5 On unrecognised `kind`

Silently ignore.  Never crash on unknown frame kinds — the server may be ahead
of the client firmware.

---

## 3. Cadence and Bandwidth Budget

| Frame kind      | Trigger | Max rate |
|-----------------|---------|----------|
| `inventory`     | Connect; after any device-set change | Once per change burst (debounced 200 ms) |
| `device_added`  | Device registered in StateStore | Immediate, then followed by `inventory` |
| `device_removed`| Device unregistered from StateStore | Immediate, then followed by `inventory` |
| `device_changed`| State change from telemetry or control | ≤ 10 Hz per device |

**Payload size estimates** (gzip off, typical home with 20 devices):

| Frame          | Typical size |
|----------------|-------------|
| `inventory`    | ~3 KB       |
| `device_added` | ~150 B      |
| `device_removed` | ~60 B     |
| `device_changed` | ~80 B     |

At 10 Hz across 20 devices the `device_changed` stream is ≤ 16 KB/s — well
within the glasses' 2.4 GHz Wi-Fi budget.  Clients should not request
re-inventory more frequently than once per 5 s to avoid thundering-herd on
reconnect.

---

## 4. Backward Compatibility

Phase 9 clients consume `ArWsDeviceUpdate` (kind `"device_update"`) for
mutable state.  Phase 10 servers emit **both** `device_changed` and
`device_update` for the same state transition so that unupgraded clients
continue to work.

```
Server emits for every state change:
  1. kind="device_update"    ← consumed by Phase 9 clients (ignored by Phase 10)
  2. kind="device_changed"   ← consumed by Phase 10 clients (ignored by Phase 9)
```

A Phase 10 client that receives both in the same tick MUST use `device_changed`
(richer, has `valueLabel`) and discard `device_update`.  Detection is simple:
if the client has already processed an `inventory` frame it is on the Phase 10
channel and can apply this rule.

**No breaking changes** were made to:
- `ArWsHello` — unchanged
- `ArWsTelemetryBrief` — unchanged
- `ArWsAlert` — unchanged
- `ArWsAsr` — unchanged
- `ArWsSecurityMode` — unchanged
- `ArWsSceneActivated` — unchanged
- `ArWsDeviceUpdate` — still emitted, still valid

Phase 9 clients that have not yet processed a `device_added` / `device_removed`
event simply ignore those frame kinds (unknown kind → silent ignore per §2.5).

---

## 5. Versioning via `revision`

The `revision` integer in `ArInventory` is the server's StateStore snapshot
counter.  It is:

- **Monotonically increasing** — a higher value always means a newer snapshot.
- **Stable across reconnects** — if the device set did not change between a
  disconnect and reconnect, the client will receive the same `revision`.
- **Not a sequence number** — gaps are allowed (e.g. revision 7 → 10 after
  three rapid changes coalesced server-side).

**Client caching rule**:

```
if received.revision == cachedRevision:
    update ts only             # reconnect without changes — skip re-render
else:
    replace device list
    cachedRevision = received.revision
    full relayout
```

The `revision` field does not appear in `device_changed` or `device_added` /
`device_removed` frames.  Only `inventory` carries it.  Clients should treat
each delta frame as authoritative for the individual device and wait for the
follow-up `inventory` to confirm the new roster revision.

---

## 6. End-to-End Timeline Example

```
T +0.000  Client opens WebSocket to ws://backend/ws/ar
T +0.050  Server sends kind="inventory"  revision=41  devices=[dev-001, dev-002]
          Client: AWAIT_INV → LIVE, renders 2-tile grid

T +5.000  Sensor reports dev-001 brightness = 75 %
          Server sends kind="device_update"  id="dev-001"  on=true  value=75
          Server sends kind="device_changed" deviceId="dev-001" on=true value=75.0
                                             valueLabel="75 %"
          Client (Phase 10): discards device_update, mutates dev-001 tile in-place

T +12.000 User voice-commands "turn off bedroom AC"
          Server sends kind="device_update"  id="dev-002"  on=false  value=22
          Server sends kind="device_changed" deviceId="dev-002" on=false value=22.0
                                             valueLabel="22 °C"
          Client: mutates dev-002 tile in-place (no relayout)

T +30.000 New device "Kitchen Fan" (dev-099) registered
          Server sends kind="device_added"   device={id:"dev-099", ...}
          Client: appends tile, relayouts kitchen room row
          Server sends kind="inventory"  revision=42  devices=[dev-001, dev-002, dev-099]
          Client: revision 42 ≠ 41 → full replace + relayout (idempotent, same result)
          cachedRevision = 42

T +45.000 dev-099 "Kitchen Fan" removed (unplugged)
          Server sends kind="device_removed"  deviceId="dev-099"
          Client: focused tile was index 2 (dev-099, last tile)
                  newN = 2, new focus = min(2, 2-1) = 1 (dev-002)
                  drops tile, collapses focus to dev-002
          Server sends kind="inventory"  revision=43  devices=[dev-001, dev-002]
          Client: revision 43 ≠ 42 → full replace + relayout
          cachedRevision = 43
```

---

## Appendix: Frame Kind Summary

| `kind`           | Direction   | Carries full metadata | Rate |
|------------------|-------------|----------------------|------|
| `inventory`      | server → client | Yes (all devices) | On connect + after membership change |
| `device_added`   | server → client | Yes (one device)  | On registration |
| `device_removed` | server → client | No (id only)      | On removal |
| `device_changed` | server → client | No (state only)   | ≤ 10 Hz |
| `device_update`  | server → client | No (legacy)       | ≤ 10 Hz (legacy parallel emit) |
