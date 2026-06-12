# ar-mode-switcher

A small Rust daemon for the Radxa A7Z board that picks one of two upstream
systemd services to run based on which BLE peripheral is in range:

| BLE name        | Service started     | Use case            |
| --------------- | ------------------- | ------------------- |
| `200helmet`     | `ar-hud.service`    | Cycling HUD         |
| `qsm368_home`   | `smart-home.service`| Smart-home UI       |

If both peripherals are visible the **helmet wins** — riding takes priority.

## State machine

```
Scanning (5s window)
  helmet seen   -> activate ar-hud.service     -> Monitoring(Helmet)
  only home     -> activate smart-home.service -> Monitoring(Home)
  neither       -> sleep 2s, re-scan
Monitoring(X)
  every 3s, re-scan; if X is missing for >10s -> Scanning
SIGTERM/SIGINT  -> stop whichever unit we started, exit 0
```

## Build & deploy

Local source-of-truth: `E:\2026socgit\a7z_ar\ar-mode-switcher\`
On-board path: `/home/radxa/ar-mode-switcher/`

```powershell
# from Windows host: mirror source to A7Z (does not build)
& "D:/anaconda3/python.exe" E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_mode_switcher.py
```

On the A7Z (Debian bullseye, native build):

```bash
cd /home/radxa/ar-mode-switcher
cargo build --release
sudo install -m0755 target/release/ar-mode-switcher /usr/local/bin/
sudo install -m0644 systemd/ar-mode-switcher.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ar-mode-switcher.service
```

## Knobs

All tunables live as `const` at the top of `src/main.rs` and require a
rebuild to change:

- `SCAN_WINDOW_SECS = 5` — per-scan discovery window
- `IDLE_BACKOFF_SECS = 2` — cooldown when neither peripheral is seen
- `MONITOR_INTERVAL_SECS = 3` — re-scan cadence while a unit is active
- `LOST_TIMEOUT_SECS = 10` — grace period before declaring the chosen
  peripheral gone

Runtime log level is `RUST_LOG` (default `info`). Try
`RUST_LOG=info,ar_mode_switcher=debug` to see per-device hits.

## Logs

`/var/log/ar-mode-switcher.log` (systemd `StandardOutput=append:`).
Tail it live:

```bash
sudo tail -f /var/log/ar-mode-switcher.log
```

Journal output also works (`journalctl -u ar-mode-switcher -f`).

## Manual stop

```bash
sudo systemctl stop ar-mode-switcher.service
# daemon handles SIGTERM by stopping whichever target unit it last started,
# so the screen won't be left on a half-running UI.
```

To pin a specific mode for debugging, stop the switcher first and then
`systemctl start ar-hud.service` (or `smart-home.service`) by hand.

## Adapter contract

The switcher's BLE scan is fire-once-per-cycle. It drops the
`discover_devices` stream **before** invoking `systemctl start`, so the
just-activated service's own bluer instance can claim the adapter
without contention.
