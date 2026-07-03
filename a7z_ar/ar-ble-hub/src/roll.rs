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
    /// 腕滚平面的两根轴下标(默认 y/z = 前臂沿 X 安装)。
    axis_a: usize,
    axis_b: usize,
    /// 方向极性(戴法/镜像安装时翻转)。
    sign: f32,
}

impl Default for RollSolver {
    fn default() -> Self {
        Self::new()
    }
}

impl RollSolver {
    /// 轴向按 `AR_ROLL_AXES` 环境变量校准——IMU 在不同手套上的安装方向
    /// 不同(左手弯曲手套实测与右手假设不一致)。取值 "yz"(默认)/"xz"/
    /// "xy",前缀 '-' 反转旋向,例如 "-xz"。
    pub fn new() -> Self {
        let spec = std::env::var("AR_ROLL_AXES").unwrap_or_default();
        let (sign, axes) = match spec.strip_prefix('-') {
            Some(rest) => (-1.0, rest.to_string()),
            None => (1.0, spec),
        };
        let (axis_a, axis_b) = match axes.as_str() {
            "xz" => (0, 2),
            "xy" => (0, 1),
            _ => (1, 2), // "yz" / unset
        };
        Self {
            last: 0.0,
            accum: 0.0,
            have_last: false,
            axis_a,
            axis_b,
            sign,
        }
    }

    /// Feed one raw accel sample (mg, x/y/z); returns 0..N detent steps. Roll is
    /// `atan2` over the configured axis pair (rotation about the forearm axis).
    /// The first sample only primes the reference, emitting nothing.
    pub fn feed(&mut self, accel: [i16; 3]) -> Vec<Action> {
        let roll = self.sign * (accel[self.axis_a] as f32).atan2(accel[self.axis_b] as f32);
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
