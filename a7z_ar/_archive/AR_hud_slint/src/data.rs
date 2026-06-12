//! HUD data model — mirrors `ar_hud_linux/hud_data.py`.
//!
//! `TurnDirection` and `HudData` are the canonical types shared between the
//! demo replay engine and the Slint UI bridge in `main.rs`.

/// Navigation turn instruction — mirrors Python `TurnDirection` enum.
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
    /// Parse the single-char / two-char code used in the BLE protocol and
    /// demo steps (L / R / S / U / SL / SR / N).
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

    /// Chinese direction label shown in the turn-info panel (mid-left).
    pub fn label(self) -> &'static str {
        match self {
            Self::Left       => "左转",
            Self::Right      => "右转",
            Self::Straight   => "直行",
            Self::UTurn      => "掉头",
            Self::SlightLeft => "稍向左",
            Self::SlightRight => "稍向右",
            Self::None       => "",
        }
    }
}

/// Snapshot of all HUD fields.  Cloned on every UI update tick.
#[derive(Debug, Clone)]
pub struct HudData {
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
    /// WGS-84 latitude — used by the tile-map viewport (v2).
    pub lat: f64,
    /// WGS-84 longitude — used by the tile-map viewport (v2).
    pub lon: f64,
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
            // Default coordinates: Jinjiang area (same as download_tiles.py)
            lat: 24.5005,
            lon: 118.6400,
        }
    }
}
