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

use std::process::Stdio;
use std::sync::Arc;
use std::time::Duration;

use tokio::io::AsyncWriteExt;
use tokio::process::Command;

/// Default WiFi interface on the board. `wlan1` also exists but the
/// task pins us to `wlan0`. Override with the `WIFI_IFACE` env var.
pub const DEFAULT_IFACE: &str = "wlan0";

/// Timeout for quick `nmcli` queries (scan list parsing, status).
const QUERY_TIMEOUT: Duration = Duration::from_secs(15);

/// Timeout for `nmcli` association operations (connect / disconnect /
/// radio). A WiFi association — DHCP included — can legitimately take
/// 10-20s on a weak link, so this is generous.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(40);

/// Run `cmd` to completion under `timeout`, mapping an elapsed timeout
/// into an `anyhow` error so callers never block the (2-worker) tokio
/// runtime indefinitely on a hung `nmcli`.
async fn output_with_timeout(
    mut cmd: Command,
    timeout: Duration,
    what: &str,
) -> anyhow::Result<std::process::Output> {
    match tokio::time::timeout(timeout, cmd.output()).await {
        Ok(r) => Ok(r?),
        Err(_) => anyhow::bail!("{} timed out after {:?}", what, timeout),
    }
}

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
        let mut cmd = Command::new("nmcli");
        cmd.args([
            "-t",
            "-f",
            "IN-USE,SIGNAL,SECURITY,SSID",
            "dev",
            "wifi",
            "list",
        ]);
        let out = output_with_timeout(cmd, QUERY_TIMEOUT, "nmcli wifi list").await?;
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
        let mut radio_cmd = Command::new("nmcli");
        radio_cmd.args(["radio", "wifi"]);
        let radio = output_with_timeout(radio_cmd, QUERY_TIMEOUT, "nmcli radio wifi").await?;
        if radio.status.success() {
            status.radio_on =
                String::from_utf8_lossy(&radio.stdout).trim() == "enabled";
        }

        // Active SSID + IPv4 — query the device directly.
        // `nmcli -t -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS
        //  dev show <iface>` prints "FIELD:VALUE" lines.
        let mut dev_cmd = Command::new("nmcli");
        dev_cmd.args([
            "-t",
            "-f",
            "GENERAL.CONNECTION,IP4.ADDRESS",
            "dev",
            "show",
            &self.iface,
        ]);
        let dev = output_with_timeout(dev_cmd, QUERY_TIMEOUT, "nmcli dev show").await?;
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
    /// SECURITY: the passphrase is fed to `nmcli` over **stdin**, never
    /// as a command-line argument. Passing `password <pw>` in argv (the
    /// old implementation) leaks the secret to any local user via
    /// `/proc/<pid>/cmdline` for the lifetime of the process. Instead we
    /// run `nmcli --ask dev wifi connect "<ssid>"`: with `--ask`, nmcli
    /// prompts for the passphrase interactively, and we satisfy that
    /// prompt by writing `"<pw>\n"` to the child's stdin. The secret
    /// therefore only ever lives in this process's memory and the pipe
    /// — it is absent from argv and from any other process's view.
    ///
    /// nmcli still stores the resulting connection profile (keyfile,
    /// root-readable) so the board auto-reconnects on reboot, exactly
    /// like before.
    pub async fn connect(&self, ssid: &str, password: &str) -> anyhow::Result<()> {
        tracing::info!("wifi connect: {}", ssid);
        let mut child = Command::new("nmcli")
            .args([
                "--ask", "dev", "wifi", "connect", ssid, "ifname", &self.iface,
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()?;

        // Feed the passphrase to nmcli's `--ask` prompt over stdin.
        // Newline terminates the prompt answer.
        if let Some(mut stdin) = child.stdin.take() {
            let line = format!("{}\n", password);
            // Errors here are non-fatal: nmcli may have already failed
            // and closed the pipe; `wait_with_output` surfaces the real
            // error below.
            let _ = stdin.write_all(line.as_bytes()).await;
            let _ = stdin.flush().await;
            // Drop closes the pipe so nmcli sees EOF if it asks again.
        }

        let out = match tokio::time::timeout(CONNECT_TIMEOUT, child.wait_with_output()).await
        {
            Ok(r) => r?,
            Err(_) => {
                anyhow::bail!(
                    "nmcli connect {} timed out after {:?}",
                    ssid,
                    CONNECT_TIMEOUT
                );
            }
        };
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
        let mut cmd = Command::new("nmcli");
        cmd.args(["dev", "wifi", "connect", ssid, "ifname", &self.iface]);
        let out =
            output_with_timeout(cmd, CONNECT_TIMEOUT, "nmcli connect (open)").await?;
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
        let mut cmd = Command::new("nmcli");
        cmd.args(["dev", "disconnect", &self.iface]);
        let out = output_with_timeout(cmd, CONNECT_TIMEOUT, "nmcli disconnect").await?;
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
        let mut cmd = Command::new("nmcli");
        cmd.args(["radio", "wifi", arg]);
        let out = output_with_timeout(cmd, CONNECT_TIMEOUT, "nmcli radio wifi").await?;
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
