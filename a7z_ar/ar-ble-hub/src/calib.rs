//! Per-user glove calibration: maps each finger's raw flex into a normalised
//! 0..1000 range (open → 0, fist → 1000) and holds the level-rest accel vector
//! used as the wrist-roll zero reference. Captured by the standalone `glove_calib`
//! app and persisted as JSON; `ar-ble-hub` loads it and hot-reloads on change.

use std::path::Path;

use serde::{Deserialize, Serialize};

/// Per-hand calib files (finger order thumb..pinky, in each glove's RAW
/// units). Written from the PC calibration sessions; hot-reloaded on change.
pub const LEFT_PATH: &str = "/etc/ar-glove/calib_L.json";
pub const RIGHT_PATH: &str = "/etc/ar-glove/calib_R.json";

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

/// Warm-up frames per finger before the learned window is trusted for release.
/// Until then the window only ever WIDENS (seeds to the first sample, expands to
/// every extreme) so a channel that starts mid-flex still captures its true span.
const DYN_WARMUP: u16 = 8;
/// A sample must sit more than this far INSIDE a bound before that bound is
/// allowed to relax inward — keeps per-frame jitter at the edge from ratcheting
/// the window shut (the "deadband" that stops noise shrinking the range).
const DYN_DEADBAND: i32 = 12;
/// Per-frame inward relax step (slow release). Attack is instant (a new extreme
/// widens the window at once); release is gradual so the range tracks a genuine
/// reduction in motion over seconds, never a single noisy frame.
const DYN_RELEASE: i32 = 1;
/// Below this learned span a channel is treated as dead/stuck (e.g. the LEFT
/// glove's middle/ring when their flex line reads a constant): `norm_dyn`
/// returns 0 (extended) rather than dividing by a near-zero span.
const DYN_MIN_SPAN: i32 = 50;

/// Self-calibrating per-finger flex normaliser. Unlike [`Calib`] (fixed open/fist
/// captured by a PC session), `DynCalib` learns each finger's min/max live from
/// the raw stream — so a glove that ships proportional raw with a stale or absent
/// PC calibration still normalises correctly, and a channel whose range drifts
/// re-adapts on its own.
///
/// The mapping is INVERTED to match `gesture.rs` (HIGH = bent): raw at the
/// learned MAX → 0 (extended), raw at the learned MIN → 1000 (fist). Kept as a
/// separate type from `Calib` so the fixed-calib path (right pressure glove) is
/// untouched.
pub struct DynCalib {
    /// Learned minimum raw per finger (thumb..pinky), = norm 1000 (bent).
    min: [i32; 5],
    /// Learned maximum raw per finger (thumb..pinky), = norm 0 (extended).
    max: [i32; 5],
    /// Frames observed per finger; gates warm-up (see [`DYN_WARMUP`]).
    warm: [u16; 5],
}

impl Default for DynCalib {
    fn default() -> Self {
        Self::new()
    }
}

impl DynCalib {
    pub fn new() -> Self {
        Self {
            min: [0; 5],
            max: [0; 5],
            warm: [0; 5],
        }
    }

    /// Fold one raw sample for `finger` into its learned window (fast attack,
    /// slow deadbanded release, with a warm-up that only ever widens).
    fn observe(&mut self, finger: usize, raw: i32) {
        if self.warm[finger] < DYN_WARMUP {
            if self.warm[finger] == 0 {
                // First sample seeds a zero-width window at the current reading.
                self.min[finger] = raw;
                self.max[finger] = raw;
            } else {
                if raw < self.min[finger] {
                    self.min[finger] = raw;
                }
                if raw > self.max[finger] {
                    self.max[finger] = raw;
                }
            }
            self.warm[finger] += 1;
            return;
        }
        // Fast attack: a new extreme widens the window immediately.
        if raw > self.max[finger] {
            self.max[finger] = raw;
        }
        if raw < self.min[finger] {
            self.min[finger] = raw;
        }
        // Slow release: pull a bound inward only when the sample is well inside
        // it (beyond the deadband) and the window would stay non-degenerate.
        if self.max[finger] - raw > DYN_DEADBAND && self.max[finger] - DYN_RELEASE > self.min[finger] {
            self.max[finger] -= DYN_RELEASE;
        }
        if raw - self.min[finger] > DYN_DEADBAND && self.min[finger] + DYN_RELEASE < self.max[finger] {
            self.min[finger] += DYN_RELEASE;
        }
    }

    /// Learn from `raw` and return the INVERTED normalisation for `finger`:
    /// `(max - raw) * 1000 / (max - min)`, clamped 0..1000. A degenerate span
    /// (dead/stuck channel) yields 0 (treated as extended), matching `Calib::norm`.
    pub fn norm_dyn(&mut self, finger: usize, raw: i32) -> i32 {
        self.observe(finger, raw);
        let (mn, mx) = (self.min[finger], self.max[finger]);
        let span = mx - mn;
        if span < DYN_MIN_SPAN {
            return 0;
        }
        let v = (mx - raw) as i64 * 1000 / span as i64;
        v.clamp(0, 1000) as i32
    }
}

/// A calib file plus its hot-reload bookkeeping (mtime polling — the file is
/// rewritten atomically-enough by the calibration tooling / manual scp).
pub struct HotCalib {
    pub calib: Calib,
    path: &'static str,
    mtime: Option<std::time::SystemTime>,
}

impl HotCalib {
    pub fn new(path: &'static str) -> Self {
        Self {
            calib: Calib::load(path),
            path,
            mtime: mtime_of(path),
        }
    }

    /// Reload when the file's mtime changed; returns true if reloaded.
    pub fn reload_if_changed(&mut self) -> bool {
        let m = mtime_of(self.path);
        if m == self.mtime {
            return false;
        }
        self.mtime = m;
        self.calib = Calib::load(self.path);
        true
    }
}

fn mtime_of(p: &str) -> Option<std::time::SystemTime> {
    std::fs::metadata(p).and_then(|m| m.modified()).ok()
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

    #[test]
    fn dyn_warmup_and_degenerate_return_zero() {
        let mut d = DynCalib::new();
        // A flat channel never spreads a span → always extended (0).
        for _ in 0..40 {
            assert_eq!(d.norm_dyn(0, 800), 0);
        }
    }

    #[test]
    fn dyn_inverted_maps_max_to_0_min_to_1000() {
        let mut d = DynCalib::new();
        // Drive the window open across warm-up + release settle.
        for _ in 0..DYN_WARMUP + 2 {
            d.norm_dyn(1, 200); // establishes min
            d.norm_dyn(1, 1200); // establishes max
        }
        // At the learned MAX → 0 (extended); at the MIN → 1000 (bent).
        assert_eq!(d.norm_dyn(1, 1200), 0);
        assert_eq!(d.norm_dyn(1, 200), 1000);
        // Mid-range lands mid-scale (allow slack for slow release drift).
        let mid = d.norm_dyn(1, 700);
        assert!((400..=600).contains(&mid), "mid={mid}");
    }

    #[test]
    fn dyn_window_expands_on_new_extreme() {
        let mut d = DynCalib::new();
        for _ in 0..DYN_WARMUP + 2 {
            d.norm_dyn(2, 300);
            d.norm_dyn(2, 900);
        }
        // A new high beyond the window is immediately the new extended end (0).
        assert_eq!(d.norm_dyn(2, 2000), 0);
        // …and now reads as extended thereafter until eclipsed.
        assert_eq!(d.norm_dyn(2, 2000), 0);
    }

    #[test]
    fn dyn_clamps_outside_learned_window() {
        let mut d = DynCalib::new();
        // Seed a fixed window without letting the extremes drift via warm-up.
        for _ in 0..DYN_WARMUP + 2 {
            d.norm_dyn(3, 400);
            d.norm_dyn(3, 1400);
        }
        // Below the learned min stays pinned at 1000 (fully bent), not >1000.
        assert_eq!(d.norm_dyn(3, 400), 1000);
    }
}
