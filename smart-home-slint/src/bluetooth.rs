//! Bluetooth management for the Settings tab — a thin async wrapper
//! over `bluetoothctl` (BlueZ).
//!
//! The app runs on an RK3568 Linux board where Bluetooth is owned by
//! BlueZ; the controller is `hci0`. Rather than talk D-Bus, this
//! module shells out to `bluetoothctl` via `tokio::process::Command`,
//! which keeps the dependency surface tiny and matches what an
//! operator would type by hand.
//!
//! Structure intentionally mirrors `src/wifi.rs`: tokio + tracing, and
//! a cheap `Clone` handle (`Bluetooth`) holding `Arc` shared config.
//! Every public method is `async` and spawns one `bluetoothctl`
//! invocation.
//!
//! BlueZ-version note (verified on-board, BlueZ 5.64):
//!   • `bluetoothctl show`            → controller status block
//!   • `bluetoothctl devices`         → "Device <MAC> <name>" lines
//!   • `bluetoothctl paired-devices`  → same shape, paired only
//!     (`bluetoothctl devices Paired` is REJECTED on 5.64 with
//!      "Too many arguments" — do NOT use it)
//!   • `bluetoothctl --timeout N scan on` → timed discovery
//!   • `bluetoothctl power on|off`    → radio toggle
//!   • `bluetoothctl pair|connect|disconnect <MAC>`
//!
//! NOTE FOR FUTURE MODIFIERS: this module owns the *Bluetooth* side of
//! the Settings feature only. It never touches the bottom-nav model —
//! the Settings tab is a fixed entry registered exactly once in
//! `main::init_bottom_nav`.

use std::sync::Arc;

use tokio::process::Command;

/// Default scan window in seconds for a discovery pass.
pub const DEFAULT_SCAN_SECS: u32 = 8;

/// One Bluetooth device known to the controller (discovered or paired).
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Device {
    /// Hardware address, e.g. `20:0D:3D:04:52:16`.
    pub mac: String,
    /// Friendly name. When BlueZ has no name it echoes the MAC with
    /// dashes (e.g. `57-A7-27-D2-77-46`); that placeholder is kept
    /// as-is so the UI still has something to render.
    pub name: String,
    /// `true` when the device is currently connected.
    pub connected: bool,
    /// `true` when the device is paired (bonded).
    pub paired: bool,
}

/// Current Bluetooth controller status, surfaced to the UI.
#[derive(Debug, Clone, Default)]
pub struct Status {
    /// `true` when the controller radio is powered on.
    pub powered: bool,
    /// Controller friendly name (e.g. `qsm368zp`).
    pub name: String,
    /// Controller hardware address.
    pub address: String,
}

/// Cloneable handle to the Bluetooth controller.
///
/// Holds no live process — every call spawns a fresh `bluetoothctl`.
/// Clones share only the scan window, so the handle is trivially
/// `Send` and safe to move into UI callbacks.
#[derive(Clone)]
pub struct Bluetooth {
    /// Scan window in seconds passed to `bluetoothctl --timeout`.
    scan_secs: Arc<u32>,
}

impl Bluetooth {
    /// Build a controller with an explicit scan window (seconds).
    pub fn new(scan_secs: u32) -> Self {
        Self {
            scan_secs: Arc::new(scan_secs.max(1)),
        }
    }

    /// Build a controller using `BT_SCAN_SECS` (default 8s).
    pub fn from_env() -> Self {
        let secs = std::env::var("BT_SCAN_SECS")
            .ok()
            .and_then(|s| s.trim().parse().ok())
            .unwrap_or(DEFAULT_SCAN_SECS);
        tracing::info!("Bluetooth scan window: {}s", secs);
        Self::new(secs)
    }

    /// Parse `bluetoothctl devices` / `paired-devices` output into
    /// `Device` rows. Each line looks like `Device <MAC> <name…>`.
    fn parse_devices(text: &str) -> Vec<(String, String)> {
        let mut out = Vec::new();
        for line in text.lines() {
            let line = line.trim();
            // Strip the "Device " prefix; lines without it (CHG/NEW
            // event echoes, blank lines) are ignored.
            let Some(rest) = line.strip_prefix("Device ") else {
                continue;
            };
            // `rest` is "<MAC> <name>" — MAC is the first whitespace
            // token, the remainder (which may contain spaces) is name.
            let mut parts = rest.splitn(2, ' ');
            let mac = parts.next().unwrap_or("").trim().to_string();
            let name = parts.next().unwrap_or("").trim().to_string();
            if mac.is_empty() {
                continue;
            }
            out.push((mac.clone(), if name.is_empty() { mac } else { name }));
        }
        out
    }

    /// Query the connected flag for one device via
    /// `bluetoothctl info <MAC>` — looks for a `Connected: yes` line.
    async fn is_connected(&self, mac: &str) -> bool {
        let out = match Command::new("bluetoothctl")
            .args(["info", mac])
            .output()
            .await
        {
            Ok(o) => o,
            Err(_) => return false,
        };
        if !out.status.success() {
            return false;
        }
        String::from_utf8_lossy(&out.stdout)
            .lines()
            .any(|l| l.trim() == "Connected: yes")
    }

    /// Scan for nearby devices and list everything the controller
    /// knows about.
    ///
    /// Runs a timed `bluetoothctl --timeout <N> scan on` discovery
    /// pass, then `bluetoothctl devices` to enumerate results and
    /// `bluetoothctl paired-devices` to flag bonded ones. The
    /// (relatively cheap, few-in-number) paired devices additionally
    /// get a `bluetoothctl info` connected-state check; un-paired
    /// discovered devices are reported as not-connected.
    pub async fn scan(&self) -> anyhow::Result<Vec<Device>> {
        // Timed discovery — blocks for `scan_secs` then exits.
        let scan = Command::new("bluetoothctl")
            .args([
                "--timeout",
                &self.scan_secs.to_string(),
                "scan",
                "on",
            ])
            .output()
            .await?;
        if !scan.status.success() {
            // A failed scan is not fatal — the controller may still
            // have cached devices. Log and continue to enumeration.
            tracing::warn!(
                "bluetoothctl scan on: {}",
                String::from_utf8_lossy(&scan.stderr).trim()
            );
        }

        // Enumerate all known devices.
        let devs = Command::new("bluetoothctl")
            .args(["devices"])
            .output()
            .await?;
        if !devs.status.success() {
            anyhow::bail!(
                "bluetoothctl devices failed: {}",
                String::from_utf8_lossy(&devs.stderr).trim()
            );
        }
        let devs_text = String::from_utf8_lossy(&devs.stdout);

        // Paired set — used to flag bonded devices.
        let paired = self.paired().await.unwrap_or_default();

        let mut out: Vec<Device> = Vec::new();
        for (mac, name) in Self::parse_devices(&devs_text) {
            let is_paired = paired.iter().any(|p| p.mac == mac);
            // De-dup by MAC (the event echoes can repeat a device).
            if out.iter().any(|d| d.mac == mac) {
                continue;
            }
            // Connected state is only checked for paired devices —
            // they are few, so the per-device `info` call is cheap.
            let connected = if is_paired {
                self.is_connected(&mac).await
            } else {
                false
            };
            out.push(Device {
                mac,
                name,
                connected,
                paired: is_paired,
            });
        }
        // Paired-first, then alphabetical by name for a stable list.
        out.sort_by(|a, b| {
            b.paired
                .cmp(&a.paired)
                .then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase()))
        });
        tracing::debug!("bluetooth scan: {} device(s)", out.len());
        Ok(out)
    }

    /// List paired (bonded) devices via `bluetoothctl paired-devices`.
    pub async fn paired(&self) -> anyhow::Result<Vec<Device>> {
        let out = Command::new("bluetoothctl")
            .args(["paired-devices"])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl paired-devices failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        let text = String::from_utf8_lossy(&out.stdout);
        let devices = Self::parse_devices(&text)
            .into_iter()
            .map(|(mac, name)| Device {
                mac,
                name,
                connected: false,
                paired: true,
            })
            .collect();
        Ok(devices)
    }

    /// Current controller status: powered state + name + address.
    ///
    /// Parses `bluetoothctl show`, whose first lines look like:
    ///   `Controller 20:0D:3D:04:52:16 (public)`
    ///   `\tName: qsm368zp`
    ///   `\tPowered: yes`
    pub async fn status(&self) -> anyhow::Result<Status> {
        let out = Command::new("bluetoothctl")
            .args(["show"])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl show failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        let text = String::from_utf8_lossy(&out.stdout);
        let mut status = Status::default();
        for line in text.lines() {
            let trimmed = line.trim();
            if let Some(rest) = trimmed.strip_prefix("Controller ") {
                // "<MAC> (public)" — keep just the MAC.
                status.address = rest
                    .split_whitespace()
                    .next()
                    .unwrap_or("")
                    .to_string();
            } else if let Some(val) = trimmed.strip_prefix("Name: ") {
                status.name = val.trim().to_string();
            } else if let Some(val) = trimmed.strip_prefix("Powered: ") {
                status.powered = val.trim() == "yes";
            }
        }
        Ok(status)
    }

    /// Turn the controller radio on or off
    /// (`bluetoothctl power on|off`).
    pub async fn set_power(&self, on: bool) -> anyhow::Result<()> {
        let arg = if on { "on" } else { "off" };
        tracing::info!("bluetooth power: {}", arg);
        let out = Command::new("bluetoothctl")
            .args(["power", arg])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl power {} failed: {}",
                arg,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Pair with a device by MAC (`bluetoothctl pair <MAC>`).
    pub async fn pair(&self, mac: &str) -> anyhow::Result<()> {
        tracing::info!("bluetooth pair: {}", mac);
        let out = Command::new("bluetoothctl")
            .args(["pair", mac])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl pair {} failed: {}",
                mac,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Connect to a device by MAC (`bluetoothctl connect <MAC>`).
    pub async fn connect(&self, mac: &str) -> anyhow::Result<()> {
        tracing::info!("bluetooth connect: {}", mac);
        let out = Command::new("bluetoothctl")
            .args(["connect", mac])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl connect {} failed: {}",
                mac,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Disconnect a device by MAC (`bluetoothctl disconnect <MAC>`).
    pub async fn disconnect(&self, mac: &str) -> anyhow::Result<()> {
        tracing::info!("bluetooth disconnect: {}", mac);
        let out = Command::new("bluetoothctl")
            .args(["disconnect", mac])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "bluetoothctl disconnect {} failed: {}",
                mac,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }
}
