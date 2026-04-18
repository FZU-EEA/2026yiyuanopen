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
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct Telemetry {
    #[serde(default)]
    pub rooms: std::collections::HashMap<String, RoomTelemetry>,
}

#[derive(Debug, Clone, Default, Deserialize)]
pub struct RoomTelemetry {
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
