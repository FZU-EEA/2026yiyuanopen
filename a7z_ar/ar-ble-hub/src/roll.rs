//! On-A7Z wrist-roll 解算: the glove ships an identity quaternion, so we derive
//! roll from the raw accelerometer (gravity direction) ourselves and quantise a
//! *relative* roll into Left/Right detents — one crisp ring step per detent,
//! with the accumulator debouncing small jitter.

use std::f32::consts::PI;

use crate::keymap::Action;

/// Radians of wrist roll per ring step (~11°). Smaller = more sensitive (less
/// wrist motion per step). Was 0.35 (~20°) — too coarse per user feedback.
const STEP_RAD: f32 = 0.20;

pub struct RollSolver {
    last: f32,
    accum: f32,
    have_last: bool,
}

impl Default for RollSolver {
    fn default() -> Self {
        Self::new()
    }
}

impl RollSolver {
    pub fn new() -> Self {
        Self {
            last: 0.0,
            accum: 0.0,
            have_last: false,
        }
    }

    /// Feed one raw accel sample (mg, x/y/z); returns 0..N detent steps. Roll is
    /// `atan2(ay, az)` (rotation about the forearm axis). The first sample only
    /// primes the reference, emitting nothing.
    pub fn feed(&mut self, accel: [i16; 3]) -> Vec<Action> {
        let roll = (accel[1] as f32).atan2(accel[2] as f32);
        if !self.have_last {
            self.last = roll;
            self.have_last = true;
            return Vec::new();
        }
        // shortest-arc delta, wrapped to [-pi, pi]
        let mut d = roll - self.last;
        while d > PI {
            d -= 2.0 * PI;
        }
        while d < -PI {
            d += 2.0 * PI;
        }
        self.accum += d;
        self.last = roll;

        let mut out = Vec::new();
        while self.accum >= STEP_RAD {
            self.accum -= STEP_RAD;
            out.push(Action::Right);
        }
        while self.accum <= -STEP_RAD {
            self.accum += STEP_RAD;
            out.push(Action::Left);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_sample_primes_only() {
        let mut s = RollSolver::new();
        assert!(s.feed([0, 0, 1000]).is_empty());
    }

    #[test]
    fn roll_right_emits_right_steps() {
        let mut s = RollSolver::new();
        s.feed([0, 0, 1000]); // prime at 0 rad
        let out = s.feed([0, 1000, 1000]); // ~+45° (0.785 rad) → >=2 detents
        assert!(!out.is_empty());
        assert!(out.iter().all(|a| *a == Action::Right));
        assert!(out.len() >= 2);
    }

    #[test]
    fn roll_left_emits_left_steps() {
        let mut s = RollSolver::new();
        s.feed([0, 0, 1000]);
        let out = s.feed([0, -1000, 1000]); // ~-45°
        assert!(!out.is_empty());
        assert!(out.iter().all(|a| *a == Action::Left));
    }

    #[test]
    fn small_tilt_is_debounced() {
        let mut s = RollSolver::new();
        s.feed([0, 0, 1000]);
        // atan2(90, 1000) ≈ 0.0897 rad < STEP_RAD → no detent
        assert!(s.feed([0, 90, 1000]).is_empty());
    }
}
