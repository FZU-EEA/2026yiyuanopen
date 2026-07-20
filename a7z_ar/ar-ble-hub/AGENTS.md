# AGENTS — read before editing `ar-ble-hub`

This is the A7Z **BLE central hub** (`ar-glove.service`) for the whole AR network:
one controller (`hci0`), four peripherals (helmet, glove_L, glove_R, radar). A small
"cleanup" here can silently break multi-device connectivity or brick hardware.

**Full spec & rationale:** `../ar-network-spec/50-a7z-multidevice-ble-guardrails.md`.
Read it before changing scanning, discovery, or the glove pipeline.

## Do NOT (irreversible / systemic)

1. **This checkout is STALE.** The live source is on the board at
   `/home/radxa/ar-ble-hub/src` (no git there; `*.orig` backups only). Editing here
   changes nothing running. Build/deploy on the board (`cargo build --release` →
   `/usr/local/bin/ar-ble-hub` → `systemctl restart ar-glove`).
2. **Never `btmgmt power off` / `ensure_central()` on a path reachable while any ACL
   is live.** It drops helmet + both gloves + radar at once. The gentle-scan
   invariant (`any_acl_present()` gates every power-cycle) is load-bearing — see
   spec §4. Do not unify the cold and gentle scan paths.
3. **Never shrink `discovery_uuids()`** below `{AR_NET_SVC, HELMET_SVC, GLOVE_SVC,
   RADAR_SVC}` — dropping the radar/membership UUID makes those devices unfindable.
4. **Never edit the kernel / DP driver / `unbind et7304`** (bricks the glasses), and
   **never flash the helmet EC200U (`COM6`) unattended** — its rotating BLE address
   is vendor-blocked; by-name discovery is the only fix.
5. **Never re-add glove-side judgment / set `FLAG_CALIBRATED`.** The LEFT glove sends
   raw bend with CALIBRATED cleared so the A7Z `DynCalib` owns normalization
   (`FINGER_MAP=[0,1,4,3,2]`, HIGH norm = bent). Reflashing a glove is a bricking-
   risk write — follow memory `glove-flash-reboot-bootrom-trick`.

Hand identity comes ONLY from the frame `hand_bit` (0=left flex/ring, 1=right
pressure). Confirm the board IP each session (DHCP-volatile) via
`HOST=<ip> python C:\2026soc\board.py`.
