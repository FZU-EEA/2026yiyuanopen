//! GPS simulator — walks a fixed Jinjing (厦门金井) polyline at 1 m/s.
//!
//! Used only in `--demo` mode. Produces a stream of (lat, lon, heading,
//! speed_kmh) tuples that drive both the HUD's GPS-derived fields and
//! the MVT tile-map viewport. Wraps back to the start when the route
//! finishes.

use crate::projection::{bearing, distance_m, move_along};

/// One GPS sample.
#[derive(Debug, Clone, Copy)]
pub struct GpsSample {
    pub lat: f64,
    pub lon: f64,
    pub heading_deg: f32,
    pub speed_kmh: f32,
}

/// Demo route — a real ~770 m trunk-class road segment inside the
/// Jinjing/Weitou bay AOI (Android XRHUD bbox: N24.56 S24.44 W118.58 E118.70).
/// Auto-picked by `tools/pick_jinjing_route.py` from the planetiler-generated
/// `jinjing.mbtiles` transportation layer (z=14, scored by length × centrality).
/// Walking this loop keeps the rider on real OSM roads so the mbtiles vector
/// renderer always has dense surroundings.
pub const WAYPOINTS: &[(f64, f64)] = &[
    (24.54266, 118.60823),
    (24.54272, 118.60836),
    (24.54330, 118.60919),
    (24.54404, 118.61017),
    (24.54646, 118.61255),
    (24.54728, 118.61332),
    (24.54266, 118.60823),
];

/// Demo speed (m/s). 1 m/s ≈ 3.6 km/h — slow on purpose so the viewport
/// pan is clearly visible.
const SPEED_MPS: f64 = 1.0;

/// Stateful walker. Call `tick(dt_seconds)` to advance.
pub struct GpsWalker {
    seg_idx: usize,
    /// Metres walked along the current segment.
    seg_progress_m: f64,
    /// Cached segment length in metres.
    seg_len_m: f64,
}

impl Default for GpsWalker {
    fn default() -> Self {
        let (a, b) = (WAYPOINTS[0], WAYPOINTS[1]);
        let seg_len_m = distance_m(a.0, a.1, b.0, b.1);
        Self {
            seg_idx: 0,
            seg_progress_m: 0.0,
            seg_len_m,
        }
    }
}

impl GpsWalker {
    /// Advance the simulated rider by `dt_s` seconds.
    pub fn tick(&mut self, dt_s: f64) -> GpsSample {
        self.seg_progress_m += SPEED_MPS * dt_s;

        // Wrap to next segment(s) if we overshot.
        while self.seg_progress_m >= self.seg_len_m {
            self.seg_progress_m -= self.seg_len_m;
            self.seg_idx = (self.seg_idx + 1) % WAYPOINTS.len();
            let next = (self.seg_idx + 1) % WAYPOINTS.len();
            let (a, b) = (WAYPOINTS[self.seg_idx], WAYPOINTS[next]);
            self.seg_len_m = distance_m(a.0, a.1, b.0, b.1).max(0.001);
        }

        let next = (self.seg_idx + 1) % WAYPOINTS.len();
        let (a, b) = (WAYPOINTS[self.seg_idx], WAYPOINTS[next]);
        let heading = bearing(a.0, a.1, b.0, b.1);
        let (lat, lon) = move_along(a.0, a.1, heading, self.seg_progress_m);

        GpsSample {
            lat,
            lon,
            heading_deg: heading,
            speed_kmh: (SPEED_MPS * 3.6) as f32,
        }
    }

    /// Initial position — useful so the very first frame already has a
    /// plausible GPS fix instead of (0,0).
    pub fn initial() -> GpsSample {
        let (a, b) = (WAYPOINTS[0], WAYPOINTS[1]);
        let heading = bearing(a.0, a.1, b.0, b.1);
        GpsSample {
            lat: a.0,
            lon: a.1,
            heading_deg: heading,
            speed_kmh: (SPEED_MPS * 3.6) as f32,
        }
    }
}
