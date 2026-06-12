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
/// a7z_ar/docs/a7z-ui-redesign-steam-bigpic.md, plus the Phase G
/// `Summon` event added for Option C (ambient ↔ conjured).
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
    /// Phase G — toggle the conjured grid (Option C). Mirrors a single
    /// gesture-button press, voice "展开", or the Space/H keyboard
    /// shortcut. Each Summon resets the idle countdown via
    /// `NavState::on_input` so repeated activations keep the grid up.
    Summon,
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
    // Phase G demo loop — Option C "Ambient Corners + Conjured Grid".
    // Designed for the smoke shot timeline (sleep 6 + 4 → grid-shot;
    // +6 → conjured-shot; +9 → after-shot). Cadence:
    //   t≈12s  Summon       → conjured grid visible
    //   t≈15s  Right/Right  → focus moves while grid up
    //   t≈18s  Select       → push detail
    //   t≈22s  Back         → pop to conjured
    //   t≈27s  (idle 5s)    → auto-dismisses to ambient
    //   loop
    let sequence: Vec<(Gesture, u64)> = vec![
        (Gesture::Summon,   12_000),
        (Gesture::Right,     3_000),
        (Gesture::Right,     3_000),
        (Gesture::Select,    3_000),
        (Gesture::Back,      4_000),
        (Gesture::Right,     3_000),
        (Gesture::PageNext,  6_000), // 5s idle elapsed; grid likely dismissed by now
    ];

    thread::Builder::new()
        .name("gesture-mock".into())
        .spawn(move || {
            tracing::info!("gesture_source: Option C mock auto-demo started");
            let mut idx: usize = 0;
            loop {
                let (g, sleep_ms) = sequence[idx % sequence.len()];
                idx = idx.wrapping_add(1);
                thread::sleep(Duration::from_millis(sleep_ms));
                if tx.send(g).is_err() {
                    tracing::info!(
                        "gesture_source: receiver dropped, stopping mock loop"
                    );
                    return;
                }
            }
        })
        .expect("spawn gesture mock thread");
}
