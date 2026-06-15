//! Per-user glove calibration: maps each finger's raw flex into a normalised
//! 0..1000 range (open → 0, fist → 1000) and holds the level-rest accel vector
//! used as the wrist-roll zero reference. Captured by the standalone `glove_calib`
//! app and persisted as JSON; `ar-ble-hub` loads it and hot-reloads on change.

use std::path::Path;

use serde::{Deserialize, Serialize};

/// Default on-disk location (written by glove_calib, read by ar-ble-hub).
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
    /// No calibration yet: open=0, fist=1000 so `norm` is an identity clamp,
    /// level = 1 g on Z (hand flat). The hub stays usable before first calib.
    fn default() -> Self {
        Self {
            open: [0; 5],
            fist: [1000; 5],
            imu_level: [0, 0, 1000],
        }
    }
}

impl Calib {
    /// Load from `path`; any error (missing / malformed) yields `Default`.
    pub fn load(path: impl AsRef<Path>) -> Self {
        std::fs::read_to_string(path)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default()
    }

    /// Persist as pretty JSON, creating the parent directory if needed.
    pub fn save(&self, path: impl AsRef<Path>) -> std::io::Result<()> {
        let path = path.as_ref();
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let json = serde_json::to_string_pretty(self).expect("Calib serialises");
        std::fs::write(path, json)
    }

    /// Map a raw flex reading for `finger` (0..4) into 0..1000, where the
    /// captured OPEN value → 0 and FIST value → 1000, clamped. Works whichever
    /// direction flex increases (open<fist or open>fist) via the signed span.
    pub fn norm(&self, finger: usize, raw: i32) -> i32 {
        let (o, f) = (self.open[finger], self.fist[finger]);
        if f == o {
            return 0;
        }
        let v = (raw - o) as i64 * 1000 / (f - o) as i64;
        v.clamp(0, 1000) as i32
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cal(open: [i32; 5], fist: [i32; 5]) -> Calib {
        Calib {
            open,
            fist,
            imu_level: [0, 0, 1000],
        }
    }

    #[test]
    fn norm_maps_open_to_0_fist_to_1000() {
        let c = cal([500; 5], [1500; 5]);
        assert_eq!(c.norm(0, 500), 0);
        assert_eq!(c.norm(0, 1500), 1000);
        assert_eq!(c.norm(0, 1000), 500);
    }

    #[test]
    fn norm_clamps_outside_range() {
        let c = cal([500; 5], [1500; 5]);
        assert_eq!(c.norm(0, 0), 0); // below open
        assert_eq!(c.norm(0, 3000), 1000); // above fist
    }

    #[test]
    fn norm_handles_reversed_direction() {
        // flex DECREASES when curling (fist < open): still open→0, fist→1000.
        let c = cal([1500; 5], [500; 5]);
        assert_eq!(c.norm(2, 1500), 0);
        assert_eq!(c.norm(2, 500), 1000);
        assert_eq!(c.norm(2, 1000), 500);
    }

    #[test]
    fn norm_degenerate_span_is_zero() {
        let c = cal([800; 5], [800; 5]);
        assert_eq!(c.norm(0, 800), 0);
        assert_eq!(c.norm(0, 5000), 0);
    }

    #[test]
    fn save_load_round_trip() {
        let c = Calib {
            open: [10, 20, 30, 40, 50],
            fist: [910, 920, 930, 940, 950],
            imu_level: [3, -4, 998],
        };
        let mut p = std::env::temp_dir();
        p.push("ar_glove_calib_test.json");
        c.save(&p).expect("save ok");
        let back = Calib::load(&p);
        assert_eq!(c, back);
        let _ = std::fs::remove_file(&p);
    }

    #[test]
    fn load_missing_is_default() {
        assert_eq!(Calib::load("/no/such/ar-glove/calib.json"), Calib::default());
    }
}
