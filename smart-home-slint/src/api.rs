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

use crate::models::{
    BleLampState, BleScanEnvelope, BleStatus, BluetoothDevicesEnvelope,
    BluetoothStatus, Ec200uReading, LampsEnvelope, MmwaveTarget, PresenceSensor, State,
    WifiNetworksEnvelope, WifiStatus, XiaomiDevicesEnvelope,
};

/// Tag emitted by `ws_loop` whenever the backend pushes a frame.
///
/// `Generic` = a state change that warrants a full `/api/state`
/// rehydrate (device/scene/automation/family — the user actually
/// interacted with something and the home page needs a refresh).
///
/// `TelemetryOnly` = sensor drift / music progress / time-series
/// point — frames the backend emits on a steady tick (5 s, 30 s,
/// 60 s).  Rehydrating the whole state for these stutters the home
/// page noticeably; receivers can ignore them or do a cheap targeted
/// refresh instead.
///
/// The Phase 8 specific variants (`LampsChanged` … `AsrChanged`) are
/// the driver pushes added in this PR and route to their dedicated
/// slice-refresh helpers.
#[derive(Debug, Clone)]
pub enum WsEvent {
    Generic,
    TelemetryOnly,
    LampsChanged,
    XiaomiChanged,
    WifiChanged,
    BluetoothChanged,
    EcMetricsChanged,
    AsrChanged,
    /// 毫米波雷达走廊人员目标(带稳定 id),payload 直接在 WS 帧里。
    Mmwave(Vec<MmwaveTarget>),
    /// 人体存在传感器(12B)状态,payload 直接在 WS 帧里。
    Presence(Vec<PresenceSensor>),
}

#[derive(Clone)]
pub struct Api {
    base: Arc<str>,        // e.g. http://192.168.6.187:8765
    ws: Arc<str>,          // e.g. ws://192.168.6.187:8765/api/ws
    ble_base: Arc<str>,    // BLE bridge, default http://<backend-host>:8091
    cam_url: Arc<str>,     // camera MJPEG stream URL, default http://<backend-host>:8090/stream
    http: Client,
}

impl Api {
    pub fn new(base_url: &str) -> Self {
        let ws = base_url
            .replace("https://", "wss://")
            .replace("http://", "ws://");
        let ws = format!("{}/api/ws", ws.trim_end_matches('/'));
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
        Self {
            base: Arc::from(base_url),
            ws: Arc::from(ws.as_str()),
            ble_base: Arc::from(ble_base.as_str()),
            cam_url: Arc::from(cam_url.as_str()),
            http: Client::builder()
                .timeout(std::time::Duration::from_secs(5))
                .build()
                .expect("reqwest client"),
        }
    }

    pub fn cam_url(&self) -> &str {
        &self.cam_url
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

    // ---- EC200U 云控制(经板子后端 /api/ec/* 代理到云 5000) ----
    pub async fn ec_tts(&self, text: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/ec/tts", self.base);
        self.http.post(&url).json(&serde_json::json!({ "text": text }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn ec_set_alert_enabled(&self, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/ec/alert", self.base);
        self.http.post(&url).json(&serde_json::json!({ "enabled": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn ec_set_threshold(&self, v: f64) -> anyhow::Result<()> {
        let url = format!("{}/api/ec/alert", self.base);
        self.http.post(&url).json(&serde_json::json!({ "threshold": v }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    /// 拉当前报警配置(enabled/threshold/number)供采集页显示。
    pub async fn fetch_ec_alert(&self) -> anyhow::Result<(bool, f64, String)> {
        let url = format!("{}/api/ec/alert", self.base);
        let v: serde_json::Value =
            self.http.get(&url).send().await?.error_for_status()?.json().await?;
        Ok((
            v.get("enabled").and_then(|x| x.as_bool()).unwrap_or(false),
            v.get("threshold").and_then(|x| x.as_f64()).unwrap_or(25.0),
            v.get("number").and_then(|x| x.as_str()).unwrap_or("").to_string(),
        ))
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

    // ====================================================================
    // Phase 8 — methods proxying the new backend endpoints.  Each used
    // to live in a dedicated UI-side module (mqtt::Mqtt, xiaomi::Xiaomi,
    // wifi::Wifi, bluetooth::Bluetooth, plus the inline EC200U reqwest
    // poll); all of that hardware/protocol logic now lives in the
    // FastAPI backend.  The UI just calls REST.
    // ====================================================================

    // ---- DSLamp (MQTT, via /api/lamps/*) -------------------------------

    pub async fn list_lamps(&self) -> anyhow::Result<LampsEnvelope> {
        let url = format!("{}/api/lamps", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<LampsEnvelope>().await?)
    }

    pub async fn lamp_set_power(&self, suffix: &str, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/power", self.base, suffix);
        self.http.post(&url).json(&serde_json::json!({ "on": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_set_brightness(&self, suffix: &str, value: f64) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/brightness", self.base, suffix);
        self.http.post(&url).json(&serde_json::json!({ "value": value.clamp(0.0, 1.0) }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_set_color(&self, suffix: &str, rgb: [u8; 3]) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/color", self.base, suffix);
        self.http.post(&url).json(&serde_json::json!({ "rgb": [rgb[0], rgb[1], rgb[2]] }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_set_effect(&self, suffix: &str, effect: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/effect", self.base, suffix);
        self.http.post(&url).json(&serde_json::json!({ "effect": effect }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_strip_power(&self, suffix: &str, strip: u8, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/strip", self.base, suffix);
        self.http.post(&url)
            .json(&serde_json::json!({ "strip": strip, "power": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_strip_brightness(&self, suffix: &str, strip: u8, value: f64) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/strip", self.base, suffix);
        self.http.post(&url)
            .json(&serde_json::json!({ "strip": strip, "brightness": value.clamp(0.0, 1.0) }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_strip_color(&self, suffix: &str, strip: u8, rgb: [u8; 3]) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/strip", self.base, suffix);
        self.http.post(&url)
            .json(&serde_json::json!({
                "strip": strip,
                "rgb": [rgb[0], rgb[1], rgb[2]],
                "effect": "static",
            }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn lamp_strip_effect(&self, suffix: &str, strip: u8, effect: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/lamps/{}/strip", self.base, suffix);
        self.http.post(&url)
            .json(&serde_json::json!({ "strip": strip, "effect": effect }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    // ---- Xiaomi (米家, via /api/xiaomi/*) ------------------------------

    pub async fn list_xiaomi(&self) -> anyhow::Result<XiaomiDevicesEnvelope> {
        let url = format!("{}/api/xiaomi/devices", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<XiaomiDevicesEnvelope>().await?)
    }

    pub async fn xiaomi_toggle(&self, did: &str, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/xiaomi/{}/prop", self.base, did);
        self.http.post(&url)
            .json(&serde_json::json!({ "prop": "power", "value": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn xiaomi_set_value(&self, did: &str, value: f64) -> anyhow::Result<()> {
        let url = format!("{}/api/xiaomi/{}/prop", self.base, did);
        self.http.post(&url)
            .json(&serde_json::json!({ "prop": "value", "value": value }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn xiaomi_action(&self, did: &str, key: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/xiaomi/{}/action", self.base, did);
        self.http.post(&url)
            .json(&serde_json::json!({ "action": key }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    // ---- WiFi (via /api/wifi/*) ----------------------------------------

    pub async fn wifi_status(&self) -> anyhow::Result<WifiStatus> {
        let url = format!("{}/api/wifi/status", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<WifiStatus>().await?)
    }

    pub async fn wifi_scan(&self) -> anyhow::Result<WifiNetworksEnvelope> {
        let url = format!("{}/api/wifi/scan", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<WifiNetworksEnvelope>().await?)
    }

    pub async fn wifi_connect(&self, ssid: &str, password: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/wifi/connect", self.base);
        self.http.post(&url)
            .json(&serde_json::json!({ "ssid": ssid, "password": password }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn wifi_disconnect(&self) -> anyhow::Result<()> {
        let url = format!("{}/api/wifi/disconnect", self.base);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn wifi_set_radio(&self, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/wifi/radio", self.base);
        self.http.post(&url).json(&serde_json::json!({ "on": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    // ---- Bluetooth (via /api/bluetooth/*) ------------------------------

    pub async fn bt_status(&self) -> anyhow::Result<BluetoothStatus> {
        let url = format!("{}/api/bluetooth/status", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<BluetoothStatus>().await?)
    }

    pub async fn bt_scan(&self) -> anyhow::Result<BluetoothDevicesEnvelope> {
        let url = format!("{}/api/bluetooth/scan", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<BluetoothDevicesEnvelope>().await?)
    }

    pub async fn bt_paired(&self) -> anyhow::Result<BluetoothDevicesEnvelope> {
        let url = format!("{}/api/bluetooth/paired", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<BluetoothDevicesEnvelope>().await?)
    }

    pub async fn bt_set_power(&self, on: bool) -> anyhow::Result<()> {
        let url = format!("{}/api/bluetooth/power", self.base);
        self.http.post(&url).json(&serde_json::json!({ "on": on }))
            .send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn bt_pair(&self, mac: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/bluetooth/{}/pair", self.base, mac);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn bt_connect(&self, mac: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/bluetooth/{}/connect", self.base, mac);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    pub async fn bt_disconnect(&self, mac: &str) -> anyhow::Result<()> {
        let url = format!("{}/api/bluetooth/{}/disconnect", self.base, mac);
        self.http.post(&url).send().await?.error_for_status()?;
        Ok(())
    }

    // ---- DSLamp BLE provisioning (via /api/ble/*) ----------------------
    // The board is the BLE central (bleak). These calls block server-side
    // for the whole scan / connect / provision window, so each overrides
    // the shared client's 5 s timeout with a longer per-request one.

    pub async fn ble_scan(&self) -> anyhow::Result<BleScanEnvelope> {
        let url = format!("{}/api/ble/scan", self.base);
        Ok(self.http.get(&url)
            .timeout(std::time::Duration::from_secs(15))
            .send().await?.error_for_status()?
            .json::<BleScanEnvelope>().await?)
    }

    /// GATT-connect a lamp and read its current state (for the wifi/mqtt badges).
    pub async fn ble_connect(&self, addr: &str) -> anyhow::Result<BleLampState> {
        let url = format!("{}/api/ble/{}/connect", self.base, addr);
        let v: serde_json::Value = self.http.post(&url)
            .timeout(std::time::Duration::from_secs(20))
            .send().await?.error_for_status()?.json().await?;
        Ok(serde_json::from_value(v.get("state").cloned().unwrap_or_default())
            .unwrap_or_default())
    }

    /// Write Wi-Fi credentials to the lamp over BLE; blocks until the lamp
    /// reports `wifi:true` (then best-effort `mqtt:true`) or times out.
    pub async fn ble_provision(&self, addr: &str, ssid: &str, password: &str)
        -> anyhow::Result<BleLampState>
    {
        let url = format!("{}/api/ble/{}/provision", self.base, addr);
        let v: serde_json::Value = self.http.post(&url)
            .timeout(std::time::Duration::from_secs(45))
            .json(&serde_json::json!({ "ssid": ssid, "password": password }))
            .send().await?.error_for_status()?.json().await?;
        // provision returns top-level {ok, wifi, mqtt}
        Ok(serde_json::from_value(v).unwrap_or_default())
    }

    // ---- EC200U cloud sensor (via /api/sensor/ec200u) ------------------

    pub async fn sensor_ec200u(&self) -> anyhow::Result<Ec200uReading> {
        let url = format!("{}/api/sensor/ec200u", self.base);
        Ok(self.http.get(&url).send().await?
            .error_for_status()?.json::<Ec200uReading>().await?)
    }

    /// Long-lived WebSocket listener.  Signals `tx` with a tagged
    /// `WsEvent` every time the backend pushes a frame, so receivers
    /// can refresh only the affected slice of the UI.  Auto-reconnects
    /// with exponential backoff.
    pub async fn ws_loop(&self, tx: mpsc::Sender<WsEvent>) {
        let mut backoff_ms: u64 = 500;
        loop {
            tracing::info!("ws: connecting to {}", self.ws);
            match connect_async(self.ws.as_ref()).await {
                Ok((mut stream, _resp)) => {
                    tracing::info!("ws: connected");
                    backoff_ms = 500;
                    // Initial fetch hydrates the full snapshot; also
                    // refresh every Phase 8 slice so the UI has a
                    // complete starting state.
                    let _ = tx.send(WsEvent::Generic).await;
                    let _ = tx.send(WsEvent::LampsChanged).await;
                    let _ = tx.send(WsEvent::XiaomiChanged).await;
                    let _ = tx.send(WsEvent::WifiChanged).await;
                    let _ = tx.send(WsEvent::BluetoothChanged).await;
                    let _ = tx.send(WsEvent::EcMetricsChanged).await;
                    while let Some(msg) = stream.next().await {
                        match msg {
                            Ok(Message::Text(t)) => {
                                let _ = tx.send(classify_ws_text(&t)).await;
                            }
                            Ok(Message::Binary(_)) => {
                                let _ = tx.send(WsEvent::Generic).await;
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

/// Tag a WS frame by inspecting its `type` (Phase 8 driver frames) or
/// `kind` (existing state frames) field.
///
/// Burn-in finding (2026-05-28): the backend's telemetry simulator
/// emits `kind: "telemetry_update"` every 5 s (plus `time_series_point`,
/// `music_update`, `cost_update`, `device_usage_update` on slower
/// schedules).  These used to fall through the unknown-frame branch
/// to `WsEvent::Generic`, which triggered a full `/api/state` refetch
/// + ~15 ModelRc swaps on the UI thread every 5 s — visible as
/// periodic stutter on the home page.  Map them to `TelemetryOnly`
/// so the dispatch loop can skip the expensive rehydrate path.
fn classify_ws_text(t: &str) -> WsEvent {
    let Ok(v) = serde_json::from_str::<Value>(t) else {
        return WsEvent::Generic;
    };
    // Phase 8 driver frames carry "type".
    if let Some(ty) = v.get("type").and_then(|x| x.as_str()) {
        return match ty {
            "lamps_update" => WsEvent::LampsChanged,
            "xiaomi_update" => WsEvent::XiaomiChanged,
            "wifi_status_update" => WsEvent::WifiChanged,
            "bluetooth_status_update" => WsEvent::BluetoothChanged,
            "ec_metrics_update" => WsEvent::EcMetricsChanged,
            "asr_update" => WsEvent::AsrChanged,
            "presence_update" => {
                let sensors = v.get("sensors")
                    .and_then(|t| serde_json::from_value(t.clone()).ok())
                    .unwrap_or_default();
                WsEvent::Presence(sensors)
            }
            "mmwave_update" => {
                let targets = v.get("targets")
                    .and_then(|t| serde_json::from_value(t.clone()).ok())
                    .unwrap_or_default();
                WsEvent::Mmwave(targets)
            }
            _ => WsEvent::Generic,
        };
    }
    // Pre-existing FastAPI state frames carry "kind".  Only the user-
    // visible mutations need a full /api/state hydrate; the periodic
    // tickers are downgraded to TelemetryOnly.
    if let Some(kind) = v.get("kind").and_then(|x| x.as_str()) {
        return match kind {
            // Cheap pushes that don't move the rooms / scenes / family
            // / favorites / automations list — safe to skip the full
            // /api/state refetch.  Receivers may still pull a small
            // targeted endpoint if they really want fresh data.
            "telemetry_update"
            | "time_series_point"
            | "music_update"
            | "cost_update"
            | "device_usage_update"
            | "activity_append"
            | "timer_update" => WsEvent::TelemetryOnly,
            // Everything else (device_update, scene_activated,
            // automation_update, security_mode_changed, hello, …)
            // does change rendered list rows, so a /api/state hydrate
            // is still appropriate.
            _ => WsEvent::Generic,
        };
    }
    WsEvent::Generic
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
