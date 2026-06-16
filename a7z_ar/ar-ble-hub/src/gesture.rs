//! On-A7Z gesture 解算: classify the five *calibrated* finger flex values
//! (0 = open, 1000 = fist) into a discrete gesture, then debounce so each
//! deliberate pose fires exactly once.
//!
//! The glove ships `gesture = 0` (host-side) — this is where the gesture is
//! actually decided. Thresholds are coarse starting points; the standalone
//! calibration app captures per-user open/fist so these operate in a normalised
//! space and rarely need tuning.

use crate::glove::Gesture;

/// Frames a pose must hold before it counts (debounces IMU/flex jitter).
/// 2 frames (~70ms @ 28Hz) is snappier than 3 without catching transients.
const STABLE_N: u8 = 2;

/// Classify one normalised bend vector (thumb, index, middle, ring, pinky).
/// Specific poses are checked before the all-open / all-fist catch-alls.
fn classify(b: &[i32; 5]) -> Gesture {
    let (thumb, index, middle, ring, pinky) = (b[0], b[1], b[2], b[3], b[4]);
    // PINCH: thumb + index curled toward each other while the MIDDLE finger
    // stays extended. Curl threshold is low (400) so a *gentle* pinch registers.
    // We gate ONLY on middle<350 (not ring/pinky): a fist curls the middle, a
    // pinch does not, so the middle alone separates pinch from fist / uniform
    // mid-curl. Ring/pinky are deliberately NOT required extended — many hands
    // involuntarily curl the pinky (and sometimes ring) when pinching; a live
    // glove capture showed a real pinch at t=1000 i=1000 m=0 r=80 p=626 that the
    // old `pinky<350` gate wrongly rejected.
    if thumb > 400 && index > 400 && middle < 350 {
        return Gesture::Pinch;
    }
    // VICTORY: index + middle extended, ring + pinky curled (thumb don't-care).
    if index < 300 && middle < 300 && ring > 600 && pinky > 600 {
        return Gesture::Victory;
    }
    // OPEN: every finger extended.
    if b.iter().all(|&v| v < 250) {
        return Gesture::Open;
    }
    // FIST: every finger curled.
    if b.iter().all(|&v| v > 700) {
        return Gesture::Fist;
    }
    Gesture::None
}

/// Edge-triggered gesture detector. Emits a gesture once when it first holds
/// stable, then stays silent until the hand relaxes back to `None` (re-arm),
/// so a held pose does not repeat.
pub struct GestureSolver {
    candidate: Gesture,
    count: u8,
    armed: bool,
}

impl Default for GestureSolver {
    fn default() -> Self {
        Self::new()
    }
}

impl GestureSolver {
    pub fn new() -> Self {
        Self {
            candidate: Gesture::None,
            count: 0,
            armed: true,
        }
    }

    /// Feed one calibrated bend vector; returns a gesture only on its rising edge.
    pub fn feed(&mut self, bend: &[i32; 5]) -> Option<Gesture> {
        let g = classify(bend);
        if g == self.candidate {
            self.count = self.count.saturating_add(1);
        } else {
            self.candidate = g;
            self.count = 1;
        }
        if self.count < STABLE_N {
            return None;
        }
        // Stable now.
        match self.candidate {
            Gesture::None => {
                self.armed = true; // relaxed → ready to fire the next pose
                None
            }
            g if self.armed => {
                self.armed = false; // one shot until we relax again
                Some(g)
            }
            _ => None, // still holding the already-fired pose
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn feed_n(s: &mut GestureSolver, b: [i32; 5], n: usize) -> Vec<Gesture> {
        (0..n).filter_map(|_| s.feed(&b)).collect()
    }

    const OPEN: [i32; 5] = [100, 100, 100, 100, 100];
    const FIST: [i32; 5] = [900, 900, 900, 900, 900];
    const PINCH: [i32; 5] = [600, 600, 100, 100, 100];
    const VICTORY: [i32; 5] = [500, 100, 100, 800, 800];
    const NEUTRAL: [i32; 5] = [400, 400, 400, 400, 400];
    // Real glove capture: a thumb+index pinch where the pinky involuntarily
    // curls (middle stays extended). Must still classify as Pinch.
    const PINCH_PINKY_CURL: [i32; 5] = [1000, 1000, 0, 80, 626];

    #[test]
    fn each_pose_fires_once_when_stable() {
        let mut s = GestureSolver::new();
        assert_eq!(feed_n(&mut s, OPEN, 5), vec![Gesture::Open]);
    }

    #[test]
    fn held_pose_does_not_repeat_until_relax() {
        let mut s = GestureSolver::new();
        assert_eq!(feed_n(&mut s, FIST, 10), vec![Gesture::Fist]); // once
        // relax to neutral, then fist again → fires again
        feed_n(&mut s, NEUTRAL, 4);
        assert_eq!(feed_n(&mut s, FIST, 4), vec![Gesture::Fist]);
    }

    #[test]
    fn pinch_and_victory_classify() {
        let mut s = GestureSolver::new();
        assert_eq!(feed_n(&mut s, PINCH, 4), vec![Gesture::Pinch]);
        feed_n(&mut s, NEUTRAL, 4);
        assert_eq!(feed_n(&mut s, VICTORY, 4), vec![Gesture::Victory]);
    }

    #[test]
    fn pinch_with_involuntary_pinky_curl_classifies() {
        // Pinky curls to 626 during the pinch; middle stays extended → Pinch.
        let mut s = GestureSolver::new();
        assert_eq!(feed_n(&mut s, PINCH_PINKY_CURL, 4), vec![Gesture::Pinch]);
    }

    #[test]
    fn sub_stability_jitter_emits_nothing() {
        let mut s = GestureSolver::new();
        // alternate poses faster than STABLE_N → never stabilises
        assert!(s.feed(&OPEN).is_none());
        assert!(s.feed(&FIST).is_none());
        assert!(s.feed(&OPEN).is_none());
    }
}
