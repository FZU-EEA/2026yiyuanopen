//! Per-user glove calibration record (shared format with ar-ble-hub's calib.rs):
//! per-finger raw flex at the OPEN (→0) and FIST (→1000) poses, plus the
//! level-rest accel vector used as the wrist-roll zero. This app captures it;
//! ar-ble-hub loads it and hot-reloads on change.

use std::path::Path;

use serde::{Deserialize, Serialize};

/// Default on-disk location (written here, read by ar-ble-hub).
pub const DEFAULT_PATH: &str = "/etc/ar-glove/calib.json";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Calib {
    /// Per-finger raw flex at the OPEN pose (maps to 0). thumb..pinky.
    pub open: [i32; 5],
    /// Per-finger raw flex at the FIST pose (maps to 1000). thumb..pinky.
    pub fist: [i32; 5],
    /// Accelerometer x,y,z (mg) with the hand level at rest — wrist-roll zero.
    pub imu_level: [i16; 3],
}

impl Default for Calib {
    fn default() -> Self {
        Self {
            open: [0; 5],
            fist: [1000; 5],
            imu_level: [0, 0, 1000],
        }
    }
}

impl Calib {
    /// Persist as pretty JSON, creating the parent directory if needed.
    pub fn save(&self, path: impl AsRef<Path>) -> std::io::Result<()> {
        let path = path.as_ref();
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let json = serde_json::to_string_pretty(self).expect("Calib serialises");
        std::fs::write(path, json)
    }
}
