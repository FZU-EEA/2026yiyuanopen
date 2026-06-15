//! Glove → discrete ring-action mapping.
//!
//! Wrist roll (a quaternion component used as a *relative* roll proxy) is
//! quantised into Left/Right steps with a detent threshold + accumulator so a
//! continuous roll emits one crisp step per detent (debounced). Discrete
//! gestures map straight to execute keys per spec §9:
//!   * PINCH / TAP → Select   (FocusScope → Return)
//!   * OPEN        → Summon    (FocusScope → Space; UI disambiguates summon/back)
//!   * FIST        → Back      (FocusScope → Escape)
//!
//! Pure logic, no I/O — unit-tested below; the `KeySink` turns the actions into
//! uinput key events.

use crate::glove::{Frame, Gesture};

/// One discrete ring action. Mirrors the keys the smart_home FocusScope handles.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    Left,
    Right,
    Select,
    Summon,
    Back,
    None,
}

/// Quantises q15 roll into left/right detents and maps gestures to actions.
///
/// State machine holds the last roll sample and a signed accumulator; a step is
/// only emitted once the accumulated *relative* roll crosses ±`STEP`, which
/// both gives the "one detent = one move" feel and debounces IMU jitter.
pub struct KeyMap {
    last_roll_q15: i16,
    accum: i32,
}

/// q15 threshold for one wrist-roll detent (~one ring segment). Larger = more
/// roll required per step; also the debounce band for small jitter.
const STEP: i32 = 6000;

impl Default for KeyMap {
    fn default() -> Self {
        Self::new()
    }
}

impl KeyMap {
    pub fn new() -> Self {
        Self {
            last_roll_q15: 0,
            accum: 0,
        }
    }

    /// Feed one frame, returning 0..N discrete actions (gesture first, then any
    /// roll steps). A single large roll delta can yield multiple steps.
    pub fn feed(&mut self, f: &Frame) -> Vec<Action> {
        let mut out = Vec::new();

        // Discrete gestures → execute keys.
        match f.gesture {
            Gesture::Pinch | Gesture::Tap => out.push(Action::Select),
            Gesture::Open => out.push(Action::Summon),
            Gesture::Fist => out.push(Action::Back),
            _ => {}
        }

        // Wrist roll: use quat x (index 1) as a relative roll proxy. Accumulate
        // the delta from the last sample and emit one step per crossed detent.
        let roll = f.quat.get(1).copied().unwrap_or(0) as i32;
        self.accum += roll - self.last_roll_q15 as i32;
        self.last_roll_q15 = f.quat.get(1).copied().unwrap_or(0);
        while self.accum >= STEP {
            self.accum -= STEP;
            out.push(Action::Right);
        }
        while self.accum <= -STEP {
            self.accum += STEP;
            out.push(Action::Left);
        }

        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Minimal `Frame` for tests — only `gesture` and `quat[1]` (roll) matter to
    /// `KeyMap`. All `Frame` fields are `pub`, so we construct it directly.
    fn frame(g: Gesture, qx: i16) -> Frame {
        Frame {
            version: 1,
            hand_bit: 0,
            seq: 0,
            gesture: g,
            flags: 0,
            bend: [0; 5],
            quat: [0, qx, 0, 0],
            aux: 0,
            accel: [0; 3],
            gyro: [0; 3],
        }
    }

    #[test]
    fn pinch_selects() {
        let mut k = KeyMap::new();
        assert_eq!(k.feed(&frame(Gesture::Pinch, 0)), vec![Action::Select]);
        // TAP is the same execute action.
        assert_eq!(k.feed(&frame(Gesture::Tap, 0)), vec![Action::Select]);
    }

    #[test]
    fn open_summons_and_fist_backs() {
        let mut k = KeyMap::new();
        assert_eq!(k.feed(&frame(Gesture::Open, 0)), vec![Action::Summon]);
        assert_eq!(k.feed(&frame(Gesture::Fist, 0)), vec![Action::Back]);
    }

    #[test]
    fn roll_right_steps() {
        let mut k = KeyMap::new();
        // Crossing +STEP once → one Right.
        assert!(k.feed(&frame(Gesture::None, STEP as i16)).contains(&Action::Right));
        // Continuing past 2*STEP → another Right.
        assert!(k
            .feed(&frame(Gesture::None, (2 * STEP) as i16))
            .contains(&Action::Right));
    }

    #[test]
    fn roll_left_steps() {
        let mut k = KeyMap::new();
        assert!(k
            .feed(&frame(Gesture::None, -(STEP as i16)))
            .contains(&Action::Left));
    }

    #[test]
    fn small_roll_is_debounced() {
        let mut k = KeyMap::new();
        // Sub-detent wiggle emits nothing.
        assert!(k.feed(&frame(Gesture::None, (STEP / 2) as i16)).is_empty());
        assert!(k.feed(&frame(Gesture::None, 0)).is_empty());
    }

    #[test]
    fn gesture_and_roll_in_one_frame() {
        let mut k = KeyMap::new();
        // Pinch while also rolling right one detent → both actions, gesture first.
        let out = k.feed(&frame(Gesture::Pinch, STEP as i16));
        assert_eq!(out, vec![Action::Select, Action::Right]);
    }
}
