//! Xiaomi (米家 / MIoT) bridge client.
//!
//! Talks to a local HTTP bridge — by default `http://127.0.0.1:8088`,
//! overridable via the `XIAOMI_BRIDGE_URL` env var — that proxies the
//! cloud / LAN MIoT protocol. The bridge exposes four endpoints:
//!
//! * `GET  /devices`   — list every paired Xiaomi device.
//! * `POST /prop/get`  — read one or more device properties.
//! * `POST /prop/set`  — write a single device property.
//! * `POST /action`    — invoke an action (e.g. a TV remote key).
//!
//! Devices are keyed by their MIoT `did`. The structure intentionally
//! mirrors `src/api.rs` (tokio + reqwest + tracing, a `Clone` handle
//! holding an `Arc<str>` base + a shared `reqwest::Client`).
//!
//! NOTE FOR FUTURE MODIFIERS: this module owns the *network* side of
//! the 米家 feature only. It never touches the bottom-nav model — the
//! 米家 tab is a fixed entry registered exactly once in
//! `main::init_bottom_nav`. Do NOT push a nav tab from the poll loop;
//! that was the original duplicate-tab bug.

use reqwest::Client;
use serde::Deserialize;
use std::sync::Arc;

/// Default bridge URL when `XIAOMI_BRIDGE_URL` is unset.
pub const DEFAULT_BRIDGE: &str = "http://127.0.0.1:8088";

/// One Xiaomi device as reported by the bridge `/devices` endpoint.
///
/// Only the fields the UI consumes are decoded; unknown fields are
/// ignored so the bridge can evolve without breaking the client.
#[derive(Debug, Clone, Deserialize)]
pub struct XiaomiDevice {
    /// MIoT device id — the stable key used by every other endpoint.
    pub did: String,
    #[serde(default)]
    pub name: String,
    /// Coarse device class: `light`, `tv`, `ac`, `fan`, `plug`, ...
    #[serde(default, rename = "type")]
    pub kind: String,
    /// On/off power state.
    #[serde(default)]
    pub on: bool,
    /// Continuous value (brightness / volume / temperature). 0..100.
    #[serde(default)]
    pub value: f64,
    /// Human-readable value label, if the bridge supplies one.
    #[serde(default, rename = "valueLabel", alias = "value_label")]
    pub value_label: Option<String>,
    /// True when the device supports TV-remote-style key actions.
    #[serde(default)]
    pub remote: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
struct DevicesEnvelope {
    #[serde(default)]
    devices: Vec<XiaomiDevice>,
}

/// Cloneable handle to the Xiaomi bridge.
#[derive(Clone)]
pub struct Xiaomi {
    base: Arc<str>, // e.g. http://127.0.0.1:8088
    http: Client,
}

impl Xiaomi {
    /// Build a client from an explicit bridge URL.
    pub fn new(bridge_url: &str) -> Self {
        Self {
            base: Arc::from(bridge_url.trim_end_matches('/')),
            http: Client::builder()
                .timeout(std::time::Duration::from_secs(5))
                .build()
                .expect("reqwest client"),
        }
    }

    /// Build a client using `XIAOMI_BRIDGE_URL` (default `:8088`).
    pub fn from_env() -> Self {
        let url = std::env::var("XIAOMI_BRIDGE_URL")
            .unwrap_or_else(|_| DEFAULT_BRIDGE.to_string());
        tracing::info!("Xiaomi bridge: {}", url);
        Self::new(&url)
    }

    /// Pull the full device list. The bridge may return either a bare
    /// JSON array or an object `{ "devices": [...] }`; both are
    /// accepted.
    pub async fn list_devices(&self) -> anyhow::Result<Vec<XiaomiDevice>> {
        let url = format!("{}/devices", self.base);
        let r = self.http.get(&url).send().await?.error_for_status()?;
        let body: serde_json::Value = r.json().await?;
        let devices: Vec<XiaomiDevice> = match body {
            serde_json::Value::Array(_) => serde_json::from_value(body)?,
            _ => serde_json::from_value::<DevicesEnvelope>(body)?.devices,
        };
        tracing::debug!("xiaomi /devices refresh: {} device(s)", devices.len());
        Ok(devices)
    }

    /// Read a single property of a device. Returns the raw JSON value
    /// so callers can decode it however they need.
    pub async fn prop_get(
        &self,
        did: &str,
        prop: &str,
    ) -> anyhow::Result<serde_json::Value> {
        let url = format!("{}/prop/get", self.base);
        let r = self
            .http
            .post(&url)
            .json(&serde_json::json!({ "did": did, "prop": prop }))
            .send()
            .await?
            .error_for_status()?;
        let v: serde_json::Value = r.json().await?;
        // Bridge replies `{ "result": <value> }`; unwrap if present.
        Ok(v.get("result").cloned().unwrap_or(v))
    }

    /// Write a single property of a device.
    pub async fn prop_set(
        &self,
        did: &str,
        prop: &str,
        value: serde_json::Value,
    ) -> anyhow::Result<()> {
        let url = format!("{}/prop/set", self.base);
        tracing::debug!("xiaomi prop/set {} {}={}", did, prop, value);
        self.http
            .post(&url)
            .json(&serde_json::json!({ "did": did, "prop": prop, "value": value }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Toggle on/off — convenience wrapper over `prop_set` on `power`.
    pub async fn toggle(&self, did: &str, on: bool) -> anyhow::Result<()> {
        tracing::debug!("xiaomi toggle {} -> {}", did, on);
        self.prop_set(did, "power", serde_json::Value::Bool(on)).await
    }

    /// Set a continuous value (brightness / volume / temp), 0..100.
    pub async fn set_value(&self, did: &str, v: f64) -> anyhow::Result<()> {
        tracing::debug!("xiaomi set_value {} -> {}", did, v);
        self.prop_set(
            did,
            "value",
            serde_json::json!(v),
        )
        .await
    }

    /// Invoke an action on a device (e.g. a TV remote key). `key` is
    /// one of `key_up`, `key_down`, `key_left`, `key_right`, `key_ok`,
    /// `key_power`, `key_vol_up`, `key_vol_down`.
    pub async fn action(&self, did: &str, key: &str) -> anyhow::Result<()> {
        let url = format!("{}/action", self.base);
        tracing::debug!("xiaomi remote {} {}", did, key);
        self.http
            .post(&url)
            .json(&serde_json::json!({ "did": did, "action": key }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }
}
