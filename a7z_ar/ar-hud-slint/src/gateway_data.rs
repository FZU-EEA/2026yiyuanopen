//! Mirror of /opt/smart-home-backend/smart_home_backend/models.py Phase 9
//! `Ar*` slim schema. JSON field names match the camelCase aliases that
//! Pydantic emits via `Field(alias=...) + populate_by_name=True`.
//!
//! Kept deliberately small: only the fields the AR HUD renders. Anything
//! the backend sends that we don't deserialise is dropped silently.

// Some fields/variants here exist only to match the backend wire schema and are
// never read on our side (intentional partial mirror). Besides silencing those
// expected dead-code warnings, this also sidesteps a rustc 1.95.0 ICE (slice OOB
// in `check_mod_deathness` on this module) seen when cross-compiling for aarch64.
#![allow(dead_code)]

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
pub struct ArDevice {
    pub id: String,
    #[serde(rename = "roomId")]
    pub room_id: String,
    pub name: String,
    /// `type` is reserved in Rust — rename to `kind` on our side.
    #[serde(rename = "type")]
    pub kind: String,
    pub on: bool,
    #[serde(rename = "valueLabel", default)]
    pub value_label: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ArRoomTelemetry {
    #[serde(rename = "roomId")]
    pub room_id: String,
    pub name: String,
    pub temperature: f32,
    pub humidity: f32,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ArScene {
    pub id: String,
    pub name: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ArAlert {
    pub id: i64,
    pub timestamp: f64,
    pub severity: String,
    pub title: String,
    #[serde(default)]
    pub subtitle: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ArSnapshot {
    pub rooms: Vec<ArRoomTelemetry>,
    pub devices: Vec<ArDevice>,
    pub scenes: Vec<ArScene>,
    #[serde(rename = "securityMode")]
    pub security_mode: String,
    #[serde(rename = "recentAlerts", default)]
    pub recent_alerts: Vec<ArAlert>,
    #[serde(default)]
    pub asr: String,
    pub revision: u64,
}

/// Discriminated union mirroring the backend's `ArWs*` frames.
///
/// Wire shape: `{"kind": "device_update", "device": {...}}` etc.
/// snake_case rename matches the Literal values in `models.py`.
#[derive(Debug, Clone, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ArWsFrame {
    Hello { snapshot: ArSnapshot },
    DeviceUpdate { device: ArDevice },
    TelemetryBrief { rooms: Vec<ArRoomTelemetry> },
    Alert { alert: ArAlert },
    Asr { text: String },
    SecurityMode { mode: String },
    SceneActivated {
        #[serde(rename = "sceneId")]
        scene_id: String,
    },
}

/// Messages from the gateway-client thread → main UI thread.
///
/// `Snapshot` is the source-of-truth replace (sent on hello + on reconnect);
/// later variants are deltas the UI applies on top.
#[derive(Debug, Clone)]
pub enum GatewayMsg {
    Snapshot(ArSnapshot),
    Device(ArDevice),
    Telemetry(Vec<ArRoomTelemetry>),
    Alert(ArAlert),
    Asr(String),
    SecurityMode(String),
    SceneActivated(String),
    Link(LinkState),
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum LinkState {
    #[default]
    Down,
    Connecting,
    Up,
}

impl LinkState {
    /// UI-side numeric code so Slint can drive a colored pill without an enum.
    pub fn code(self) -> i32 {
        match self {
            Self::Down => 0,
            Self::Connecting => 1,
            Self::Up => 2,
        }
    }
}

/// Outbound control op from the AR glasses.
///
/// Serialised by `ctl_bridge.rs` into the JSON body of POST /api/ar/control
/// where it dispatches into the same StateStore methods the gateway's
/// per-domain REST endpoints already use. WS will echo back the resulting
/// change as `device_update` / `security_mode` / `scene_activated`.
#[derive(Debug, Clone)]
pub enum CtlCmd {
    /// Activate a scene by its id (e.g. "home", "movie").
    Scene(String),
    /// Toggle a device's on/off state.
    DeviceToggle(String),
    /// Set a device's numeric value (brightness/temperature/...).
    DeviceValue { id: String, value: f64 },
    /// Switch the security mode (one of disarm/home/away/sleep).
    SecurityMode(String),
    /// Acknowledge the currently shown alert (advisory — gateway has no
    /// dismissal state in Phase 9, the toast hides locally regardless).
    AlertAck,
}
