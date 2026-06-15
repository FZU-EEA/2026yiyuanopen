//! Input plane output — the abstract events gloves produce and the sink that
//! delivers them to the active UI.
//!
//! Skeleton ships a `LogSink` only. The production `UinputSink` (open
//! /dev/uinput, map PointerHint→REL_X/REL_Y, Click→BTN_LEFT, DragStart/End→
//! BTN_LEFT hold) is the obvious next step so both `ar-hud` and `smart-home`
//! consume standard HID with zero UI changes — see ar-network-spec/10-ble-connection-scheme.md §5.
//!
//! Superseded for the home-ring bridge by `keymap`/`keysink` (discrete keys),
//! but retained for the pointer-style path and `glove::to_input` tests.
#![allow(dead_code)]

use crate::registry::Hand;

/// One control event derived from a glove frame.
#[derive(Debug, Clone, Copy)]
pub enum InputEvent {
    /// Relative pointer hint from IMU orientation (raw quaternion x/y for now;
    /// a real sink converts to euler rates → REL_X/REL_Y).
    PointerHint { hand: Hand, qx: i16, qy: i16 },
    /// Discrete select (from PINCH / TAP).
    Click { hand: Hand },
    /// Begin drag (from GRAB edge).
    DragStart { hand: Hand },
    /// End drag (from RELEASE edge).
    DragEnd { hand: Hand },
}

/// Where input events go. One impl per delivery mechanism.
pub trait InputSink {
    fn emit(&mut self, ev: InputEvent);
}

/// Default sink: log only. Useful for bring-up before /dev/uinput is wired.
#[derive(Default)]
pub struct LogSink;

impl InputSink for LogSink {
    fn emit(&mut self, ev: InputEvent) {
        tracing::info!(?ev, "glove input (uinput delivery TODO)");
    }
}
