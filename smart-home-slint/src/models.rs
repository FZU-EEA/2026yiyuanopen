//! Rust structs mirroring the Pi5 FastAPI `/api/state` JSON shape.
//!
//! Only the fields we currently consume are decoded.  Unknown
//! fields are ignored via serde’s default behaviour so the backend
//! can evolve without breaking the client.

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize, Default)]
pub struct State {
    #[serde(default)]
    pub rooms: Vec<Room>,
    #[serde(default)]
    pub scenes: Vec<Scene>,
    #[serde(default)]
    pub telemetry: Telemetry,
    #[serde(default)]
    pub favorites: Vec<Favorite>,
    #[serde(default)]
    pub family: Vec<FamilyMember>,
    #[serde(default, rename = "nowPlaying")]
    pub now_playing: Option<NowPlaying>,
    #[serde(default)]
    pub cost: Option<Cost>,
    #[serde(default, rename = "recentActivity")]
    pub recent_activity: Vec<Activity>,
    #[serde(default, rename = "securityMode")]
    pub security_mode: Option<String>,
    #[serde(default, rename = "timeSeries")]
    pub time_series: Vec<RoomTimeSeries>,
    #[serde(default, rename = "deviceUsage")]
    pub device_usage: Vec<DeviceUsage>,
    #[serde(default)]
    pub automations: Vec<Automation>,
    #[serde(default, rename = "recentMotion", alias = "recent_motion")]
    pub recent_motion: Vec<MotionEvent>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Room {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub devices: Vec<Device>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Device {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub r#type: String,
    #[serde(default)]
    pub on: bool,
    #[serde(default)]
    pub value: f64,
    #[serde(default)]
    pub unit: String,
    #[serde(default, rename = "valueLabel")]
    pub value_label: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Scene {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub active: bool,
    #[allow(dead_code)]
    #[serde(default)]
    pub color: Option<u64>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct Telemetry {
    #[serde(default)]
    pub rooms: Vec<RoomTelemetry>,
    #[serde(default)]
    pub weather: Option<Weather>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Weather {
    #[serde(default)]
    pub temperature: f64,
    #[serde(default)]
    pub humidity: f64,
    #[serde(default)]
    pub aqi: i64,
    #[serde(default, rename = "aqiLabel", alias = "aqi_label")]
    pub aqi_label: String,
    #[serde(default)]
    pub condition: String,
    #[serde(default)]
    pub forecast: Vec<WeatherDay>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct WeatherDay {
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub high: f64,
    #[serde(default)]
    pub low: f64,
    #[serde(default)]
    pub condition: String,
    #[serde(default)]
    pub pop: i64,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct RoomTelemetry {
    #[serde(default, rename = "roomId")]
    pub room_id: String,
    #[serde(default)]
    pub temperature: f64,
    #[serde(default)]
    pub humidity: f64,
    #[serde(default, rename = "powerW")]
    pub power_w: f64,
    #[serde(default, rename = "comfortScore")]
    pub comfort_score: f64,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(untagged)]
pub enum Favorite {
    Object { #[serde(rename = "deviceId")] device_id: String },
    Id(String),
}

impl Favorite {
    pub fn device_id(&self) -> &str {
        match self {
            Favorite::Object { device_id } => device_id,
            Favorite::Id(s) => s,
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct FamilyMember {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub present: bool,
    #[serde(default, rename = "avatarColor")]
    pub avatar_color: u64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct NowPlaying {
    pub title: Option<String>,
    pub artist: Option<String>,
    pub album: Option<String>,
    #[serde(default)]
    pub playing: bool,
    #[serde(default, rename = "positionS")]
    pub position_s: f64,
    #[serde(default, rename = "durationS")]
    pub duration_s: f64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Cost {
    #[serde(rename = "todayKwh")] pub today_kwh: f64,
    #[serde(rename = "todayYuan")] pub today_yuan: f64,
    #[serde(rename = "co2Kg")] pub co2_kg: f64,
    #[allow(dead_code)]
    #[serde(rename = "rateYuanPerKwh")] pub rate_yuan_per_kwh: f64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Activity {
    pub id: i64,
    pub timestamp: f64,
    #[serde(default)]
    pub category: String,
    pub title: String,
    #[serde(default)]
    pub subtitle: String,
    #[serde(default)]
    pub icon: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Automation {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub trigger: String,
    #[allow(dead_code)]
    #[serde(default, rename = "actionSceneId", alias = "action_scene_id")]
    pub action_scene_id: String,
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub icon: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct MotionEvent {
    pub id: i64,
    pub timestamp: f64,
    #[serde(default)]
    pub room: String,
    #[serde(default)]
    pub zone: String,
    #[serde(default)]
    pub kind: String,
    #[serde(default, rename = "previewSeed", alias = "preview_seed")]
    pub preview_seed: i64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RoomTimeSeries {
    #[serde(rename = "roomId")]
    pub room_id: String,
    #[serde(default, rename = "powerW")]
    pub power_w: Vec<TimePoint>,
    #[serde(default)]
    pub pm25: Vec<TimePoint>,
}

#[derive(Debug, Clone, Copy, Deserialize)]
pub struct TimePoint {
    pub t: f64,
    pub v: f64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct DeviceUsage {
    #[serde(rename = "deviceId")] pub device_id: String,
    #[serde(rename = "onSecondsToday")] pub on_seconds_today: f64,
}

// ---------------------------------------------------------------
// BLE bridge (runs at http://<host>:8091 locally on the board).
// Flutter calls GET /status and POST /send (raw body); responses:
//   status:  { connected, last_data, rx_count, tx_count, messages: [{data, ts}, ...] }
//   send:    { sent: true|false }
// ---------------------------------------------------------------

#[derive(Debug, Clone, Deserialize, Default)]
pub struct BleStatus {
    #[serde(default)]
    pub connected: bool,
    #[serde(default, rename = "last_data", alias = "lastData")]
    pub last_data: Option<String>,
    #[serde(default, rename = "rx_count", alias = "rxCount")]
    pub rx_count: i64,
    #[serde(default, rename = "tx_count", alias = "txCount")]
    pub tx_count: i64,
    #[serde(default)]
    pub messages: Vec<BleMessage>,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct BleMessage {
    #[serde(default)]
    pub data: String,
    #[serde(default)]
    pub ts: f64,
}

// ---------------------------------------------------------------------------
// Phase 8 — DTOs moved out of the deleted mqtt/xiaomi/wifi/bluetooth
// modules.  No protocol logic here; backend owns that now.  These structs
// mirror exactly what `/api/lamps`, `/api/xiaomi/devices`, `/api/wifi/*`,
// and `/api/bluetooth/*` return.
// ---------------------------------------------------------------------------

fn default_true() -> bool {
    true
}

/// One LED strip's state (5 per lamp, index 0 = leftmost).
#[derive(Debug, Clone, Deserialize, Default)]
pub struct StripState {
    #[serde(default)]
    pub power: bool,
    #[serde(default)]
    pub color: [u8; 3],
    #[serde(default)]
    pub brightness: f64,
    #[serde(default)]
    pub effect: String,
}

/// Latest decoded state of one DSLamp.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct LampState {
    #[serde(default = "default_true")]
    pub online: bool,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub power: bool,
    #[serde(default)]
    pub color: [u8; 3],
    #[serde(default)]
    pub brightness: f64,
    #[serde(default)]
    pub effect: String,
    #[serde(default)]
    pub strips: Vec<StripState>,
}

/// Discovered DSLamp (suffix + state).
#[derive(Debug, Clone, Deserialize, Default)]
pub struct Lamp {
    pub suffix: String,
    #[serde(default)]
    pub state: LampState,
}

/// `/api/lamps` envelope.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct LampsEnvelope {
    #[serde(default)]
    pub broker: String,
    #[serde(default)]
    pub status: String, // "connecting" | "online" | "offline"
    #[serde(default)]
    pub lamps: Vec<Lamp>,
}

/// One Xiaomi (米家) device.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct XiaomiDevice {
    pub did: String,
    #[serde(default)]
    pub name: String,
    #[serde(default, rename = "type")]
    pub kind: String,
    #[serde(default)]
    pub on: bool,
    #[serde(default)]
    pub value: f64,
    #[serde(default, rename = "valueLabel", alias = "value_label")]
    pub value_label: Option<String>,
    #[serde(default)]
    pub remote: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct XiaomiDevicesEnvelope {
    #[serde(default)]
    pub devices: Vec<XiaomiDevice>,
}

/// One WiFi network discovered by `/api/wifi/scan`.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct WifiNetwork {
    #[serde(default)]
    pub ssid: String,
    #[serde(default)]
    pub signal: u8,
    #[serde(default)]
    pub secured: bool,
    #[serde(default)]
    pub active: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct WifiNetworksEnvelope {
    #[serde(default)]
    pub networks: Vec<WifiNetwork>,
}

/// `/api/wifi/status` body.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct WifiStatus {
    #[serde(default)]
    pub radio_on: bool,
    #[serde(default)]
    pub ssid: String,
    #[serde(default)]
    pub ip: String,
}

/// One Bluetooth device (discovered or paired).
#[derive(Debug, Clone, Deserialize, Default)]
pub struct BluetoothDevice {
    #[serde(default)]
    pub mac: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub connected: bool,
    #[serde(default)]
    pub paired: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct BluetoothDevicesEnvelope {
    #[serde(default)]
    pub devices: Vec<BluetoothDevice>,
}

/// One DSLamp discovered over BLE (`/api/ble/scan`, board is the central).
#[derive(Debug, Clone, Deserialize, Default)]
pub struct BleProvDevice {
    #[serde(default)]
    pub addr: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub rssi: i32,
    #[serde(default)]
    pub suffix: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct BleScanEnvelope {
    #[serde(default)]
    pub devices: Vec<BleProvDevice>,
}

/// The lamp's current BLE state (returned by `/api/ble/{addr}/connect`
/// under `state`, and by provision under top-level flags).
#[derive(Debug, Clone, Deserialize, Default)]
pub struct BleLampState {
    #[serde(default)]
    pub wifi: bool,
    #[serde(default)]
    pub mqtt: bool,
    #[serde(default)]
    pub power: bool,
    #[serde(default)]
    pub name: String,
}

/// 毫米波雷达(E54-24LD12D)走廊人员目标(后端 mmwave_update WS 帧的 targets 项)。
/// x=沿走廊(±)、y=离墙(>0)、v=速度(靠近为负),米;id 由后端就近匹配给稳定值。
#[derive(Debug, Clone, Deserialize, Default)]
pub struct MmwaveTarget {
    #[serde(default)]
    pub id: i64,
    #[serde(default)]
    pub x: f64,
    #[serde(default)]
    pub y: f64,
    #[serde(default)]
    pub v: f64,
    #[serde(default)]
    pub inside: bool,
}

/// 人体存在传感器(E54-24LD12B,后端 presence_update WS 帧的 sensors 项)。
/// state: 0=无人 1=运动 2=静止 3=运动+静止;距离 cm,能量 0~100。
#[derive(Debug, Clone, Deserialize, Default)]
pub struct PresenceSensor {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub present: bool,
    #[serde(default)]
    pub state: i64,
    #[serde(default)]
    pub mv_cm: i64,
    #[serde(default)]
    pub mv_e: i64,
    #[serde(default)]
    pub st_cm: i64,
    #[serde(default)]
    pub st_e: i64,
}

/// `/api/bluetooth/status` body.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct BluetoothStatus {
    #[serde(default)]
    pub powered: bool,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub address: String,
}

/// `/api/sensor/ec200u` body.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct Ec200uReading {
    #[serde(default)]
    pub has_data: bool,
    #[serde(default)]
    pub latest: serde_json::Value,
    #[serde(default)]
    pub asr: String,
}
