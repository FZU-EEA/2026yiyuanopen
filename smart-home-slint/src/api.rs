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
use serde_json::Value;
use std::sync::Arc;
use tokio::sync::mpsc;
use tokio_tungstenite::connect_async;
use tokio_tungstenite::tungstenite::Message;

use crate::models::State;

#[derive(Clone)]
pub struct Api {
    base: Arc<str>,        // e.g. http://192.168.6.187:8765
    ws: Arc<str>,          // e.g. ws://192.168.6.187:8765/api/ws
    http: Client,
}

impl Api {
    pub fn new(base_url: &str) -> Self {
        let ws = base_url
            .replace("https://", "wss://")
            .replace("http://", "ws://");
        let ws = format!("{}/api/ws", ws.trim_end_matches('/'));
        Self {
            base: Arc::from(base_url),
            ws: Arc::from(ws.as_str()),
            http: Client::builder()
                .timeout(std::time::Duration::from_secs(5))
                .build()
                .expect("reqwest client"),
        }
    }

    /// Pull the full state snapshot.
    pub async fn fetch_state(&self) -> anyhow::Result<State> {
        let url = format!("{}/api/state", self.base);
        let r = self.http.get(&url).send().await?.error_for_status()?;
        Ok(r.json::<State>().await?)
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

    /// Long-lived WebSocket listener.  Signals `tx` with `()` every
    /// time the backend pushes a frame (we then pull /api/state).
    /// Auto-reconnects with exponential backoff.
    pub async fn ws_loop(&self, tx: mpsc::Sender<()>) {
        let mut backoff_ms: u64 = 500;
        loop {
            tracing::info!("ws: connecting to {}", self.ws);
            match connect_async(self.ws.as_ref()).await {
                Ok((mut stream, _resp)) => {
                    tracing::info!("ws: connected");
                    backoff_ms = 500;
                    // Initial fetch to hydrate immediately
                    let _ = tx.send(()).await;
                    while let Some(msg) = stream.next().await {
                        match msg {
                            Ok(Message::Text(_)) | Ok(Message::Binary(_)) => {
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
