# ar-ble-hub

The A7Z's **sole BLE central** for the v2 connection scheme
(`ar-network-spec/10-ble-connection-scheme.md`). One process owns `hci0` and fans out:

| Source | GATT | Routed to |
| ------ | ---- | --------- |
| `glove_L` / `glove_R` | input frame (Notify) | input plane → `InputSink` (uinput delivery = TODO) |
| `200helmet` (`/XR_HUD_ESP32`) | telemetry (Notify) | forward to `ar-hud` (unix socket = TODO) |
| `qsm368_home` | beacon (scan only) | UI mode arbitration |

It replaces `ar-mode-switcher`: instead of starting one UI and parking, it
holds the glove input connections **in both UI modes** and switches the
*display* unit (`ar-hud.service` ↔ `smart-home.service`) based on helmet /
gateway presence.

## Status

Skeleton. **Real**: the multi-source BLE engine (`src/ble.rs`,
scan-once→connect-N→subscribe-N), the 24-byte glove frame parser
(`src/glove.rs`, unit-tested), and mode arbitration (`src/mode.rs`).
**Stubbed (TODO)**: input delivery via `/dev/uinput` (`src/input.rs` logs
only) and helmet-telemetry forwarding to `ar-hud`.

## Layout

```
src/main.rs      orchestrator: engine + dispatch loop + SIGTERM-clean shutdown
src/ble.rs       hci0 engine — HubEvent stream (Scan/Connected/Disconnected/Frame)
src/registry.rs  SourceSpec table + UUIDs (helmet, gloves) + gateway name
src/glove.rs     24-byte input frame parse + InputEvent mapping (+ #[test])
src/input.rs     InputEvent + InputSink trait + LogSink (UinputSink = TODO)
src/mode.rs      Mode (Bike/Home) + systemctl arbitration (helmet wins ties)
systemd/ar-ble-hub.service
```

## Build & deploy (on the A7Z, native)

```bash
cd /home/radxa/ar-ble-hub
cargo build --release
cargo test          # glove frame parser
sudo install -m0755 target/release/ar-ble-hub /usr/local/bin/
sudo install -m0644 systemd/ar-ble-hub.service /etc/systemd/system/
sudo systemctl disable --now ar-mode-switcher.service   # v2 supersedes v1
sudo systemctl daemon-reload
sudo systemctl enable --now ar-ble-hub.service
```

> `ar-ble-hub` and `ar-mode-switcher` both own `hci0` — never enable both
> (the unit declares `Conflicts=ar-mode-switcher.service`).

## Next steps

1. `UinputSink` — open `/dev/uinput`, map `PointerHint`→`REL_X/REL_Y`,
   `Click`→`BTN_LEFT`, `DragStart/End`→button hold.
2. Helmet telemetry → unix socket; port `ar-hud`'s `ble.rs` consumer to read
   it instead of opening its own adapter.
3. Low-duty gateway-presence re-scan windowed to the gateway address so mode
   changes are seen without dropping held connections.
