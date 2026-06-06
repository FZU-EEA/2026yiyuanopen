//! Home-presence signal — association to the fixed home WiFi SSID.
//!
//! Per the design decision, "am I home" is keyed on the home AP's SSID (which
//! is fixed/known) rather than the gateway's weak BLE beacon. Set the SSID via
//! `AR_HOME_SSID`; if unset, home detection is disabled and the arbiter falls
//! back to helmet-presence + hold-last.

use tokio::process::Command;
use tracing::debug;

/// True iff the board is currently associated to the configured home SSID.
pub async fn on_home_wifi() -> bool {
    let want = match std::env::var("AR_HOME_SSID") {
        Ok(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return false, // not configured → home detection off
    };
    match current_ssid().await {
        Some(ssid) => {
            let home = ssid == want;
            debug!(ssid = %ssid, want = %want, home, "home-wifi check");
            home
        }
        None => false,
    }
}

/// Current associated SSID via `iwgetid`, falling back to `nmcli`.
async fn current_ssid() -> Option<String> {
    let cmd = r#"s=$(iwgetid -r 2>/dev/null); if [ -n "$s" ]; then echo "$s"; else nmcli -t -f active,ssid dev wifi 2>/dev/null | awk -F: '$1=="yes"{print $2; exit}'; fi"#;
    let out = Command::new("sh").arg("-c").arg(cmd).output().await.ok()?;
    let s = String::from_utf8_lossy(&out.stdout).trim().to_string();
    if s.is_empty() {
        None
    } else {
        Some(s)
    }
}
