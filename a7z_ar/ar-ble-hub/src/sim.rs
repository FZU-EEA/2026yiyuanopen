//! Scripted synthetic glove frames for `AR_GLOVE_SIM=1`.
//!
//! Drives the radial ring end-to-end with no physical glove and *without*
//! starting the BLE engine (so hci0 stays free and there is no
//! ar-mode-switcher conflict). main.rs runs one cycle, looping:
//!
//!   OPEN (summon) → roll right two detents → PINCH (select) → FIST (back)
//!
//! Each step carries the delay to wait *before* sending it. Roll is expressed as
//! a rising `quat x` (q15) value; `KeyMap` turns the relative delta into Right
//! steps, so the values must increase by ~one `STEP` per intended detent.

use std::time::Duration;

use crate::glove::{Frame, Gesture};

/// One scripted frame plus the delay to wait before emitting it.
pub struct Step {
    pub delay: Duration,
    pub frame: Frame,
    pub note: &'static str,
}

/// Build a minimal synthetic frame: only gesture + roll (quat x) are meaningful
/// to `KeyMap`. `flags` bit 1 marks calibration valid for realism.
fn frame(gesture: Gesture, roll_qx: i16) -> Frame {
    Frame {
        version: 1,
        hand_bit: 0,
        seq: 0,
        gesture,
        flags: 0b0000_0010,
        bend: [0; 5],
        quat: [0, roll_qx, 0, 0],
        aux: 0,
        accel: [0; 3],
        gyro: [0; 3],
    }
}

/// One demo cycle. main.rs resets a fresh `KeyMap` per cycle, so the roll values
/// start from a clean baseline each loop (no spurious step on wrap-around).
pub fn script() -> Vec<Step> {
    vec![
        Step {
            delay: Duration::from_millis(1500),
            frame: frame(Gesture::Open, 0),
            note: "OPEN → Summon (Space)",
        },
        Step {
            delay: Duration::from_millis(1300),
            frame: frame(Gesture::None, 6000),
            note: "wrist roll +1 detent → Right",
        },
        Step {
            delay: Duration::from_millis(1000),
            frame: frame(Gesture::None, 12000),
            note: "wrist roll +1 detent → Right",
        },
        Step {
            delay: Duration::from_millis(1300),
            frame: frame(Gesture::Pinch, 12000),
            note: "PINCH → Select (Enter)",
        },
        Step {
            delay: Duration::from_millis(1800),
            frame: frame(Gesture::Fist, 12000),
            note: "FIST → Back (Escape)",
        },
    ]
}
