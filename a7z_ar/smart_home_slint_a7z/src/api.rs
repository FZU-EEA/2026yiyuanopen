//! HTTP + WebSocket client for the Pi5 smart-home backend.
//!
//! Two async loops run concurrently:
//!
//! * `ws_loop` keeps a persistent WebSocket open to `/api/ws` and
//!   calls `on_push` with each frame, so state changes coming from
//!   the board (Flutter UI, simulator, automations) reflect in the
//!   Slint UI within ~50 ms.
//! * `on demand HTTP` — every WS push triggers a fresh GET
//!   `/api/state` to hydrate the full snapshot.  This matches the
//!   pattern the web control used and keeps the model simple.

use futures_util::StreamExt;
use reqwest::Client;
use reqwest::header::{HeaderMap, HeaderValue, AUTHORIZATION};
use serde_json::Value;
use std::sync::Arc;
use tokio::sync::mpsc;
use tokio_tungstenite::connect_async;
use tokio_tungstenite::tungstenite::Message;

use crate::models::{BleStatus, State};

/// Dynamic-protocol frame variants. Phase 10 spec at
/// a7z_ar/docs/dynamic-device-protocol.md §1. Subset — fields we route into
/// v2_nav. `device_update` is the Phase 9 legacy emit; consumers
/// dedupe by id per §4 (prefer device_changed in the same tick).
#[derive(Debug, Clone)]
pub enum DynamicFrame {
    Inventory(Vec<DynamicDevice>),
    DeviceAdded(DynamicDevice),
    DeviceRemoved(String),
    DeviceChanged {
        device_id: String,
        on: bool,
        value: f64,
        value_label: String,
    },
    Other,  // ignored kinds (hello, telemetry_brief, asr, etc.)
}

#[derive(Debug, Clone)]
pub struct DynamicDevice {
    pub id: String,
    pub name: String,
    pub room_id: String,
    pub ty: String,
    pub on: bool,
    pub value: f64,
    pub unit: String,
    pub value_label: String,
    pub capabilities: Vec<String>,
}

fn parse_dynamic_frame(raw: &str) -> Option<DynamicFrame> {
    let v: serde_json::Value = serde_json::from_str(raw).ok()?;
    let kind = v.get("kind")?.as_str()?;
    match kind {
        "inventory" => {
            let inv = v.get("inventory")?;
            let devs = inv.get("devices")?.as_array()?;
            let parsed: Vec<DynamicDevice> = devs.iter().filter_map(parse_one_device).collect();
            Some(DynamicFrame::Inventory(parsed))
        }
        "device_added" => parse_one_device(v.get("device")?).map(DynamicFrame::DeviceAdded),
        "device_removed" => Some(DynamicFrame::DeviceRemoved(
            v.get("deviceId")?.as_str()?.to_string(),
        )),
        "device_changed" => Some(DynamicFrame::DeviceChanged {
            device_id: v.get("deviceId")?.as_str()?.to_string(),
            on: v.get("on").and_then(|x| x.as_bool()).unwrap_or(false),
            value: v.get("value").and_then(|x| x.as_f64()).unwrap_or(0.0),
            value_label: v
                .get("valueLabel")
                .and_then(|x| x.as_str())
                .unwrap_or_default()
                .to_string(),
        }),
        _ => Some(DynamicFrame::Other),
    }
}

fn parse_one_device(v: &serde_json::Value) -> Option<DynamicDevice> {
    Some(DynamicDevice {
        id: v.get("id")?.as_str()?.to_string(),
        name: v.get("name").and_then(|x| x.as_str()).unwrap_or("").to_string(),
        room_id: v
            .get("roomId")
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .to_string(),
        ty: v.get("type").and_then(|x| x.as_str()).unwrap_or("device").to_string(),
        on: v.get("on").and_then(|x| x.as_bool()).unwrap_or(false),
        value: v.get("value").and_then(|x| x.as_f64()).unwrap_or(0.0),
        unit: v.get("unit").and_then(|x| x.as_str()).unwrap_or("").to_string(),
        value_label: v
            .get("valueLabel")
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .to_string(),
        capabilities: v
            .get("capabilities")
            .and_then(|x| x.as_array())
            .map(|arr| {
                arr.iter()
                    .filter_map(|c| c.as_str().map(|s| s.to_string()))
                    .collect()
            })
            .unwrap_or_default(),
    })
}

#[derive(Clone)]
pub struct Api {
    base: Arc<str>,        // e.g. http://192.168.3.200:8765
    ws: Arc<str>,          // ws://...:8765/api/ws (?token=... appended when set)
    ble_base: Arc<str>,    // BLE bridge, default http://<backend-host>:8091
    cam_url: Arc<str>,     // camera MJPEG stream URL, default http://<backend-host>:8090/stream
    http: Client,
}

impl Api {
    /// `token` may be empty — when set, every HTTP request adds an
    /// `Authorization: Bearer <token>` header (via reqwest default
    /// headers, so existing call sites need no change) and the WS
    /// URL gets `?token=<token>` since WebSocket dispatch in FastAPI
    /// bypasses the HTTP middleware that would otherwise see the
    /// header.
    pub fn new(base_url: &str, token: &str) -> Self {
        let ws_scheme = base_url
            .replace("https://", "wss://")
            .replace("http://", "ws://");
        // Phase 10 — switch from legacy /api/ws (full-fat broadcast) to
        // /api/ar/ws (projected ArWs* frames including device_added /
        // device_removed / device_changed / inventory). Required for the
        // dynamic-device protocol consumer in api.rs::parse_dynamic_frame
        // to ever see those frame kinds.
        let ws = if token.is_empty() {
            format!("{}/api/ar/ws", ws_scheme.trim_end_matches('/'))
        } else {
            format!(
                "{}/api/ar/ws?token={}",
                ws_scheme.trim_end_matches('/'),
                urlencode(token),
            )
        };
        // Derive BLE + camera hosts from backend host (strip port, append 8091/8090).
        // Env vars BLE_URL / CAM_URL override.
        let host = base_url
            .trim_start_matches("http://")
            .trim_start_matches("https://")
            .split(':')
            .next()
            .unwrap_or("127.0.0.1")
            .to_string();
        let ble_base = std::env::var("BLE_URL")
            .unwrap_or_else(|_| format!("http://{}:8091", host));
        let cam_url = std::env::var("CAM_URL")
            .unwrap_or_else(|_| format!("http://{}:8090/stream", host));

        let mut headers = HeaderMap::new();
        if !token.is_empty() {
            if let Ok(mut hv) = HeaderValue::from_str(&format!("Bearer {}", token)) {
                hv.set_sensitive(true);
                headers.insert(AUTHORIZATION, hv);
            }
        }
        Self {
            base: Arc::from(base_url),
            ws: Arc::from(ws.as_str()),
            ble_base: Arc::from(ble_base.as_str()),
            cam_url: Arc::from(cam_url.as_str()),
            http: Client::builder()
                .timeout(std::time::Duration::from_secs(5))
                .default_headers(headers)
                .build()
                .expect("reqwest client"),
        }
    }

    pub fn cam_url(&self) -> &str {
        &self.cam_url
    }

    /// Pull the full state snapshot.
    pub async fn fetch_state(&self) -> anyhow::Result<(State, String)> {
        let url = format!("{}/api/state", self.base);
        let r = self.http.get(&url).send().await?.error_for_status()?;
        let raw = r.text().await?;
        let state: State = serde_json::from_str(&raw)?;
        Ok((state, raw))
    }

    /// Toggle on/off for a device.
    pub async fn toggle_device(&self, device_id: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/devices/{}/toggle", self.base, device_id);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    /// Activate a named scene.
    pub async fn activate_scene(&self, scene_id: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/scenes/{}/activate", self.base, scene_id);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    /// Set a device's continuous value (slider / brightness / temp).
    pub async fn set_device_value(&self, device_id: &str, v: f64) -> anyhow::Result<()> {
        let url = format!("{}/api/devices/{}/value", self.base, device_id);
        self.http
            .post(&url)
            .json(&serde_json::json!({ "value": v }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Music transport command: play / pause / toggle / next / prev.
    pub async fn music_cmd(&self, command: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/music/command", self.base);
        self.http
            .post(&url)
            .json(&serde_json::json!({ "command": command }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Toggle family member presence.
    pub async fn set_family_presence(&self, member_id: &str, present: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/family/{}/presence", self.base, member_id);
        self.http
            .put(&url)
            .json(&serde_json::json!({ "present": present }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Set security mode: disarm / home / away / sleep.
    pub async fn set_security_mode(&self, mode: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/security/mode", self.base);
        self.http
            .put(&url)
            .json(&serde_json::json!({ "mode": mode }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Enable / disable an automation rule.
    pub async fn set_automation_enabled(
        &self,
        automation_id: &str,
        enabled: bool,
    ) -> anyhow::Result<()> {
        let url = format!("{}/api/automations/{}/enabled", self.base, automation_id);
        self.http
            .put(&url)
            .json(&serde_json::json!({ "enabled": enabled }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Schedule a one-shot timer for a device (auto-on / auto-off).
    pub async fn schedule_timer(
        &self,
        device_id: &str,
        action: &str,
        seconds_from_now: f64,
        label: &str,
    ) -> anyhow::Result<()> {
        let url = format!("{}/api/timers", self.base);
        self.http
            .post(&url)
            .json(&serde_json::json!({
                "device_id": device_id,
                "action": action,
                "seconds_from_now": seconds_from_now,
                "label": label,
            }))
            .send()
            .await?
            .error_for_status()?;
        Ok(())
    }

    /// Send a keyed command for an advanced device (TV remote keys, AC mode/fan).
    /// Backend: POST /api/devices/{id}/command with body {"command": "..."}.
    pub async fn set_device_command(
        &self,
        device_id: &str,
        command: &str,
    ) -> anyhow::Result<()> {
        let url = format!("{}/api/devices/{}/command", self.base, device_id);
        // error_for_status intentionally skipped — older backend builds may
        // return 404 for devices lacking a custom handler; we log at caller.
        self.http
            .post(&url)
            .json(&serde_json::json!({ "command": command }))
            .send()
            .await?;
        Ok(())
    }

    /// Poll BLE bridge status. Flutter equivalent: api.dart getBleStatus().
    pub async fn get_ble_status(&self) -> anyhow::Result<BleStatus> {
        let url = format!("{}/status", self.ble_base);
        let r = self.http.get(&url).send().await?.error_for_status()?;
        Ok(r.json::<BleStatus>().await?)
    }

    /// Send a raw command string to the BLE bridge. Flutter uses body=cmd
    /// (no JSON wrapper). Returns {sent: bool}.
    pub async fn ble_send(&self, cmd: &str) -> anyhow::Result<bool> {
        let url = format!("{}/send", self.ble_base);
        let r = self
            .http
            .post(&url)
            .body(cmd.to_string())
            .send()
            .await?
            .error_for_status()?;
        let v: serde_json::Value = r.json().await?;
        Ok(v.get("sent").and_then(|x| x.as_bool()).unwrap_or(false))
    }

    /// Long-lived WebSocket listener.  Signals `tx` with `()` every
    /// time the backend pushes a frame (we then pull /api/state).
    /// Auto-reconnects with exponential backoff.
    pub async fn ws_loop(&self, tx: mpsc::Sender<()>) {
        self.ws_loop_v2(tx, None).await
    }

    /// Phase 10 ws loop. Same as `ws_loop` but additionally parses
    /// dynamic-protocol frames and forwards them via `frame_tx`. When
    /// `frame_tx` is None this behaves identically to `ws_loop`.
    pub async fn ws_loop_v2(
        &self,
        tx: mpsc::Sender<()>,
        frame_tx: Option<mpsc::Sender<DynamicFrame>>,
    ) {
        let mut backoff_ms: u64 = 500;
        loop {
            tracing::info!("ws: connecting to {}", self.ws);
            match connect_async(self.ws.as_ref()).await {
                Ok((mut stream, _resp)) => {
                    tracing::info!("ws: connected");
                    backoff_ms = 500;
                    let _ = tx.send(()).await;
                    while let Some(msg) = stream.next().await {
                        match msg {
                            Ok(Message::Text(t)) => {
                                let _ = tx.send(()).await;
                                if let Some(frame_tx) = frame_tx.as_ref() {
                                    if let Some(frame) = parse_dynamic_frame(&t) {
                                        let _ = frame_tx.send(frame).await;
                                    }
                                }
                            }
                            Ok(Message::Binary(_)) => {
                                let _ = tx.send(()).await;
                            }
                            Ok(Message::Ping(p)) => {
                                use futures_util::SinkExt;
                                let _ = stream.send(Message::Pong(p)).await;
                            }
                            Ok(Message::Close(_)) | Err(_) => break,
                            _ => {}
                        }
                    }
                }
                Err(e) => {
                    tracing::warn!("ws: connect failed: {}", e);
                }
            }
            tokio::time::sleep(std::time::Duration::from_millis(backoff_ms)).await;
            backoff_ms = (backoff_ms * 2).min(10_000);
        }
    }
}

/// Strip a numeric-only JSON value into a plain f64, accepting
/// numbers, string numerics, and null.
#[allow(dead_code)]
pub fn as_f64(v: &Value) -> f64 {
    match v {
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        Value::String(s) => s.parse().unwrap_or(0.0),
        _ => 0.0,
    }
}

/// Minimal urlencoder used for the token query param. `secrets.token_urlsafe`
/// on the backend only emits `[A-Za-z0-9_-]`, but we keep the safety net
/// so a richer secret won't silently corrupt the URL.
fn urlencode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}
