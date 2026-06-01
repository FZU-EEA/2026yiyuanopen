//! Gesture source for the Big Picture v2 UI.
//!
//! Two transports converge on the same `Gesture` enum:
//!   - Keyboard via Slint FocusScope → AppScaffold on-gesture-* callbacks
//!     (handled in main.rs by wiring each callback to the dispatcher).
//!   - Mock auto-demo loop in this module, gated by env GESTURE_AUTO_DEMO=1,
//!     pushes a scripted sequence to exercise the UI without keyboard.
//!
//! The mock sender is a `std::sync::mpsc::Sender` that the Rust caller
//! drains on the UI thread (typically by polling in a slint::Timer
//! tick) and dispatches each Gesture through the same state machine
//! used by the keyboard path.

use std::sync::mpsc::Sender;
use std::thread;
use std::time::Duration;

/// Unified gesture vocabulary. Mirrors §7.1 of
/// docs/a7z-ui-redesign-steam-bigpic.md.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Gesture {
    Up,
    Down,
    Left,
    Right,
    Select,
    Back,
    PageNext,
    PagePrev,
}

/// Spawn a background thread that emits a demo sequence of gestures.
///
/// The sequence cycles indefinitely with ~3 s spacing between events.
/// Designed for headless verification during early bring-up — the
/// resulting nav-context / focused-index transitions exercise both
/// the TileGrid and Detail code paths.
///
/// The caller is responsible for draining the receiver on the UI
/// thread and dispatching each event through the focus-state machine.
/// `spawn_mock` does NOT take a UI handle; that decouples it from
/// slint::Weak (which is not Send across threads).
pub fn spawn_mock(tx: Sender<Gesture>) {
    let sequence: Vec<Gesture> = vec![
        Gesture::Right,
        Gesture::Right,
        Gesture::Select,    // enter device detail
        Gesture::Down,      // move to slider control
        Gesture::Right,     // increment value
        Gesture::Right,
        Gesture::Back,      // return to grid
        Gesture::Right,
        Gesture::Select,    // enter scene tile (or whatever lands here)
        Gesture::Back,
        Gesture::PageNext,
        Gesture::Down,
        Gesture::Right,
        Gesture::Right,
        Gesture::Select,
        Gesture::Back,
        Gesture::PagePrev,
        Gesture::Up,
        Gesture::Left,
    ];

    thread::Builder::new()
        .name("gesture-mock".into())
        .spawn(move || {
            tracing::info!("gesture_source: mock auto-demo started");
            let mut idx: usize = 0;
            loop {
                let g = sequence[idx % sequence.len()];
                idx = idx.wrapping_add(1);
                if tx.send(g).is_err() {
                    tracing::info!(
                        "gesture_source: receiver dropped, stopping mock loop"
                    );
                    return;
                }
                thread::sleep(Duration::from_millis(3000));
            }
        })
        .expect("spawn gesture mock thread");
}
