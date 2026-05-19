//! WiFi management for the Settings tab — a thin async wrapper over
//! `nmcli` (NetworkManager).
//!
//! The app runs on an RK3568 Linux board where WiFi is owned by
//! NetworkManager; the WiFi device is `wlan0`. Rather than talk D-Bus,
//! this module shells out to `nmcli` via `tokio::process::Command`,
//! which keeps the dependency surface tiny and matches what an
//! operator would type by hand.
//!
//! Structure intentionally mirrors `src/mqtt.rs` / `src/api.rs`:
//! tokio + tracing, and a cheap `Clone` handle (`Wifi`) holding `Arc`
//! shared config. Every public method is `async` and spawns one
//! `nmcli` invocation.
//!
//! NOTE FOR FUTURE MODIFIERS: this module owns the *network* side of
//! the WiFi feature only. It never touches the bottom-nav model — the
//! Settings tab is a fixed entry registered exactly once in
//! `main::init_bottom_nav`.

use std::sync::Arc;

use tokio::process::Command;

/// Default WiFi interface on the board. `wlan1` also exists but the
/// task pins us to `wlan0`. Override with the `WIFI_IFACE` env var.
pub const DEFAULT_IFACE: &str = "wlan0";

/// One WiFi network discovered by a scan.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Network {
    /// Network name. Empty SSIDs (hidden networks) are dropped before
    /// this struct is built.
    pub ssid: String,
    /// Signal strength, 0..=100 percent.
    pub signal: u8,
    /// `true` when the network requires a passphrase (any non-empty,
    /// non-"--" security field).
    pub secured: bool,
    /// `true` when this is the currently-connected network.
    pub active: bool,
}

/// Current WiFi link status, surfaced to the UI.
#[derive(Debug, Clone, Default)]
pub struct Status {
    /// `true` when the WiFi radio is enabled (`nmcli radio wifi`).
    pub radio_on: bool,
    /// SSID of the active connection, empty when disconnected.
    pub ssid: String,
    /// IPv4 address of the WiFi interface, empty when unavailable.
    pub ip: String,
}

/// Cloneable handle to the WiFi controller.
///
/// Holds no live process — every call spawns a fresh `nmcli`. Clones
/// share only the interface name, so the handle is trivially `Send`
/// and safe to move into UI callbacks.
#[derive(Clone)]
pub struct Wifi {
    /// WiFi interface name, e.g. `wlan0`.
    iface: Arc<str>,
}

impl Wifi {
    /// Build a controller for an explicit interface name.
    pub fn new(iface: &str) -> Self {
        Self {
            iface: Arc::from(iface.trim()),
        }
    }

    /// Build a controller using `WIFI_IFACE` (default `wlan0`).
    pub fn from_env() -> Self {
        let iface =
            std::env::var("WIFI_IFACE").unwrap_or_else(|_| DEFAULT_IFACE.to_string());
        tracing::info!("WiFi interface: {}", iface);
        Self::new(&iface)
    }

    /// The interface name this controller targets — for UI display.
    pub fn iface(&self) -> &str {
        &self.iface
    }

    /// Scan and list visible WiFi networks.
    ///
    /// Runs `nmcli -t -f SSID,SIGNAL,SECURITY,IN-USE dev wifi list` and
    /// parses the colon-separated terse output. Hidden networks (empty
    /// SSID) are dropped. Results are de-duplicated by SSID keeping the
    /// strongest signal, and sorted strongest-first.
    pub async fn scan(&self) -> anyhow::Result<Vec<Network>> {
        let out = Command::new("nmcli")
            .args([
                "-t",
                "-f",
                "IN-USE,SIGNAL,SECURITY,SSID",
                "dev",
                "wifi",
                "list",
            ])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "nmcli wifi list failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        let text = String::from_utf8_lossy(&out.stdout);
        let mut nets: Vec<Network> = Vec::new();
        for line in text.lines() {
            if line.trim().is_empty() {
                continue;
            }
            // SSID is placed LAST in the field list because it may
            // itself contain ':' — split into at most 4 parts so the
            // SSID keeps any embedded colons intact.
            let mut parts = line.splitn(4, ':');
            let in_use = parts.next().unwrap_or("").trim();
            let signal = parts.next().unwrap_or("").trim();
            let security = parts.next().unwrap_or("").trim();
            let ssid = parts.next().unwrap_or("").trim();
            if ssid.is_empty() {
                continue;
            }
            let net = Network {
                ssid: ssid.to_string(),
                signal: signal.parse().unwrap_or(0),
                // An empty or "--" security field marks an open network.
                secured: !security.is_empty() && security != "--",
                // nmcli marks the in-use row with a "*".
                active: in_use == "*",
            };
            // De-dup by SSID — keep the strongest-signal row, but never
            // lose an `active` flag.
            if let Some(existing) = nets.iter_mut().find(|n| n.ssid == net.ssid) {
                if net.signal > existing.signal {
                    existing.signal = net.signal;
                    existing.secured = net.secured;
                }
                existing.active = existing.active || net.active;
            } else {
                nets.push(net);
            }
        }
        nets.sort_by(|a, b| b.signal.cmp(&a.signal));
        tracing::debug!("wifi scan: {} network(s)", nets.len());
        Ok(nets)
    }

    /// Current WiFi status: radio state + connected SSID + IPv4.
    pub async fn status(&self) -> anyhow::Result<Status> {
        let mut status = Status::default();

        // Radio on/off — `nmcli radio wifi` prints "enabled"/"disabled".
        let radio = Command::new("nmcli")
            .args(["radio", "wifi"])
            .output()
            .await?;
        if radio.status.success() {
            status.radio_on =
                String::from_utf8_lossy(&radio.stdout).trim() == "enabled";
        }

        // Active SSID + IPv4 — query the device directly.
        // `nmcli -t -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS
        //  dev show <iface>` prints "FIELD:VALUE" lines.
        let dev = Command::new("nmcli")
            .args([
                "-t",
                "-f",
                "GENERAL.CONNECTION,IP4.ADDRESS",
                "dev",
                "show",
                &self.iface,
            ])
            .output()
            .await?;
        if dev.status.success() {
            let text = String::from_utf8_lossy(&dev.stdout);
            for line in text.lines() {
                let Some((key, val)) = line.split_once(':') else {
                    continue;
                };
                let val = val.trim();
                if key == "GENERAL.CONNECTION" && val != "--" {
                    status.ssid = val.to_string();
                } else if key.starts_with("IP4.ADDRESS") && !val.is_empty() {
                    // Value is "addr/prefix" — keep just the address.
                    status.ip =
                        val.split('/').next().unwrap_or(val).to_string();
                }
            }
        }
        Ok(status)
    }

    /// Connect to a secured network with a passphrase.
    ///
    /// Runs `nmcli dev wifi connect "<ssid>" password "<pw>"`. nmcli
    /// stores the connection profile so it auto-reconnects on reboot.
    pub async fn connect(&self, ssid: &str, password: &str) -> anyhow::Result<()> {
        tracing::info!("wifi connect: {}", ssid);
        let out = Command::new("nmcli")
            .args([
                "dev", "wifi", "connect", ssid, "password", password, "ifname",
                &self.iface,
            ])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "nmcli connect {} failed: {}",
                ssid,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Connect to an open (un-secured) network — no passphrase.
    pub async fn connect_open(&self, ssid: &str) -> anyhow::Result<()> {
        tracing::info!("wifi connect (open): {}", ssid);
        let out = Command::new("nmcli")
            .args(["dev", "wifi", "connect", ssid, "ifname", &self.iface])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "nmcli connect {} failed: {}",
                ssid,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Disconnect the WiFi interface (drops the active connection but
    /// leaves the radio on).
    pub async fn disconnect(&self) -> anyhow::Result<()> {
        tracing::info!("wifi disconnect: {}", self.iface);
        let out = Command::new("nmcli")
            .args(["dev", "disconnect", &self.iface])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "nmcli disconnect failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Turn the WiFi radio on or off (`nmcli radio wifi on|off`).
    pub async fn set_radio(&self, on: bool) -> anyhow::Result<()> {
        let arg = if on { "on" } else { "off" };
        tracing::info!("wifi radio: {}", arg);
        let out = Command::new("nmcli")
            .args(["radio", "wifi", arg])
            .output()
            .await?;
        if !out.status.success() {
            anyhow::bail!(
                "nmcli radio wifi {} failed: {}",
                arg,
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }
}
