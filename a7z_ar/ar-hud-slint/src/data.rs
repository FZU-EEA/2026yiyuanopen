//! HUD data model — V2 (tactical / Cycling AR HUD V2 spec).
//!
//! Strategy:
//!   * Legacy fields (heart_rate, speed, destination, …) stay so the existing
//!     BLE `ParseState` continues to populate them straight out of the
//!     `KEY:value;…` protocol.
//!   * New V2 fields (speed_kmh, heading_deg, radar_threats, …) are appended.
//!     When the BLE wire doesn't carry them (firmware still on the old
//!     protocol) the demo source produces plausible animated values so the
//!     UI can be validated end-to-end against the spec.

/// Turn direction enum — wire values match the Python BLE protocol.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum TurnDirection {
    #[default]
    None,
    Left,
    Right,
    Straight,
    UTurn,
    SlightLeft,
    SlightRight,
}

impl TurnDirection {
    pub fn parse(raw: &str) -> Self {
        match raw.trim().to_uppercase().as_str() {
            "L"  => Self::Left,
            "R"  => Self::Right,
            "S"  => Self::Straight,
            "U"  => Self::UTurn,
            "SL" => Self::SlightLeft,
            "SR" => Self::SlightRight,
            _    => Self::None,
        }
    }

    /// Numeric code for Slint UI (Slint can't see Rust enums directly).
    /// Mapping must mirror the Slint side:
    ///   0=None, 1=Left, 2=Right, 3=Straight, 4=UTurn, 5=SlightLeft, 6=SlightRight
    pub fn code(self) -> i32 {
        match self {
            Self::None        => 0,
            Self::Left        => 1,
            Self::Right       => 2,
            Self::Straight    => 3,
            Self::UTurn       => 4,
            Self::SlightLeft  => 5,
            Self::SlightRight => 6,
        }
    }
}

/// Omnidirectional radar threat — one detected vehicle/return.
///
/// `bearing_deg`: heading-relative bearing in degrees, range `[0,360)`:
///   `0` = dead ahead, clockwise — `90` = right, `180` = rear, `270` = left
///   (see ar-network-spec/40-radar-threat-frame.md §2). The consumer bins this
///   into the `OmniThreatRingV2` sectors (default 12 × 30°, sector 0 centred on
///   bearing 0 = top of the ring).
/// `dist_m`: nearest return in that bearing, metres. Drives state class:
///     >= 90 → TRACKED, 40..89 → CLOSING, < 40 → CRITICAL.
/// `closing_kmh`: positive when the vehicle approaches faster than the rider.
///   Optional / `0` if unknown (LiDAR has no Doppler); the ring does not render
///   it today, but the threat banner shows it as the alert closing speed.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RadarThreat {
    pub bearing_deg: f32,
    pub dist_m: f32,
    pub closing_kmh: f32,
}

/// Complete snapshot of one HUD frame, sent from the data source to the UI thread.
#[derive(Debug, Clone)]
pub struct HudData {
    // ----- Legacy BLE-wire fields (kept for protocol compatibility) -----
    pub heart_rate: i32,
    pub speed: i32,
    pub destination: String,
    pub remaining_time: String,
    pub remaining_distance: String,
    pub current_location: String,
    pub next_turn_direction: TurnDirection,
    pub next_turn_distance: String,
    pub left_signal: bool,
    pub right_signal: bool,
    /// GPS latitude — drives tile-map viewport in v2.
    pub lat: f64,
    /// GPS longitude.
    pub lon: f64,

    // ----- V2 spec fields (Behavior.md §8 Telemetry) -----
    /// Speed in km/h with 1 decimal precision (spec: 28.4).
    pub speed_kmh: f32,
    /// Compass heading 0–360°, drives north-indicator counter-rotation.
    pub heading_deg: f32,
    /// GPS satellite lock count (≥ 4 = ride-ready per Behavior.md §1.1).
    pub satellites: u8,
    /// Battery percentage 0–100 (amber < 10%, dim non-safety < 5%).
    /// 255 = UNKNOWN — no telemetry source feeds battery yet in real riding
    /// mode; the top strip renders "--" instead of a fake 100 %.
    pub battery_pct: u8,
    /// Seconds since ride started — drives "T+ 01:24:33".
    pub ride_duration_s: u32,
    /// Active omnidirectional radar threats (≤ 12, nearest-per-bearing).
    pub radar_threats: Vec<RadarThreat>,
    /// BT (rider phone / sensors) link state — for top status pill.
    pub bt_connected: bool,
    /// ANT+ link state (HR strap / power meter).
    pub ant_connected: bool,
    /// GPS lock state (true when satellites >= 4).
    pub gps_ok: bool,
    /// Radar online — when false the whole OmniThreatRingV2 fail-renders.
    pub radar_ok: bool,
}

impl Default for HudData {
    fn default() -> Self {
        Self {
            heart_rate: 0,
            speed: 0,
            destination: "--".into(),
            remaining_time: "--:--".into(),
            remaining_distance: "--".into(),
            current_location: "--".into(),
            next_turn_direction: TurnDirection::None,
            next_turn_distance: "--".into(),
            left_signal: false,
            right_signal: false,
            lat: 24.5005,
            lon: 118.6400,

            speed_kmh: 0.0,
            heading_deg: 0.0,
            satellites: 0,
            battery_pct: 255, // unknown — nothing real feeds battery yet
            ride_duration_s: 0,
            radar_threats: Vec::new(),
            bt_connected: false,
            ant_connected: false,
            gps_ok: false,
            radar_ok: true,
        }
    }
}
