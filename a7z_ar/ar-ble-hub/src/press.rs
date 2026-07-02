//! Press-pattern 解算 for the RIGHT pressure glove (riding mode).
//!
//! The flex-pose vocabulary in `gesture.rs` assumes a hand free to strike
//! poses; a hand wrapped around a handlebar can't. Worse, its classifier
//! misreads pressure booleans catastrophically (ring+pinky pressed == Victory
//! == mode toggle mid-ride). Right-glove frames (`hand_bit == 1`) therefore
//! route HERE and never touch the pose solvers — fail-closed.
//!
//! Input: the FCM360 pressure glove ships per-finger judged booleans
//! (`bend[i] ∈ {0,1000}`, on-glove calibration + Schmitt hysteresis) at ~28 Hz.
//! This module layers a *temporal* vocabulary on top:
//!
//!   * TAP-HOLD  = tap (80–350 ms) → gap ≤300 ms → re-press held ≥400 ms.
//!     The second-stage hold is the false-trigger armour: shifter paddles and
//!     bells produce bare taps/double-taps, never tap-then-hold. A bare
//!     double-tap deliberately does NOTHING.
//!   * thumb TAP-HOLD → toggle LEFT turn signal  (thumb = bar side)
//!   * ring TAP-HOLD  → toggle RIGHT turn signal (ring = bar-end side).
//!     The pinky is DON'T-CARE on this channel: it co-flexes with the ring on
//!     most hands (shared tendons) and its sensor has a weak-reading history,
//!     so it neither helps nor vetoes. A pinky-only press is inert.
//!
//! Guards (checked before any pattern logic, all state resets when tripped):
//!
//!   * BRAKE GATE — index or middle pressed = braking. All patterns freeze,
//!     plus a 400 ms tail after release. The brake "pattern" itself is never
//!     assigned a user gesture.
//!   * BUMP GUARD — ≥4 fingers momentarily (road shock / quick clench) →
//!     500 ms global silence once the clench releases.
//!   * GRIP GUARD — ≥4 fingers held >2 s (out-of-saddle grip, death grip) →
//!     solver disarms entirely until fewer than 2 fingers remain pressed.
//!
//! Turn-signal latch semantics (`SignalState`): toggle same side = cancel,
//! activating one side cancels the other (real blinker behaviour), and a
//! 90 s timeout auto-expires a forgotten signal — a stale turn signal is
//! worse than none. Output is `LS:`/`RS:` lines for /run/ar-helmet.sock;
//! ar-hud already parses both keys.

use std::time::{Duration, Instant};

/// Judged bend value above this = finger pressed (values are 0 or 1000).
const PRESS_THRESH: u16 = 500;

// Tuned 2026-07-02 from a live desk session: natural "short press" measured
// ~350 ms and the 300 ms re-press window proved too tight to hit reliably.
const TAP_MIN: Duration = Duration::from_millis(80);
const TAP_MAX: Duration = Duration::from_millis(500);
const GAP_MAX: Duration = Duration::from_millis(500);
const HOLD_MIN: Duration = Duration::from_millis(400);
const BRAKE_TAIL: Duration = Duration::from_millis(400);
const BUMP_SILENCE: Duration = Duration::from_millis(500);
const GRIP_DISARM_AFTER: Duration = Duration::from_secs(2);
/// Auto-expire a forgotten turn signal. Fixed wall-clock for v1; pausing the
/// timer while stationary (red lights) needs a speed source the hub doesn't
/// have yet.
const SIGNAL_TIMEOUT: Duration = Duration::from_secs(90);

/// A recognised press pattern (edge-triggered, fires once per completion).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PressEvent {
    LeftTurnToggle,
    RightTurnToggle,
}

/// Per-channel TAP-HOLD state machine.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Phase {
    Idle,
    /// First press in flight since `t`.
    Tap(Instant),
    /// First tap released at `t`; waiting for the re-press.
    Gap(Instant),
    /// Second press in flight since `t`; fires once held ≥ HOLD_MIN.
    Hold(Instant),
    /// Aborted / already fired — inert until the channel fully releases.
    WaitRelease,
}

#[derive(Debug)]
struct Channel {
    phase: Phase,
}

impl Channel {
    fn new() -> Self {
        Channel { phase: Phase::Idle }
    }

    /// Abort any in-flight pattern. Lands in WaitRelease so a still-held
    /// finger can't restart a pattern mid-press; `step` drains it to Idle
    /// once the channel releases.
    fn reset(&mut self) {
        self.phase = Phase::WaitRelease;
    }

    /// Advance one frame. `active` = the channel's finger(s) pressed,
    /// `excluded` = any finger outside the channel pressed (pattern invalid).
    /// Returns true exactly when the TAP-HOLD completes.
    fn step(&mut self, active: bool, excluded: bool, now: Instant) -> bool {
        if excluded {
            self.reset();
            return false;
        }
        match self.phase {
            Phase::Idle => {
                if active {
                    self.phase = Phase::Tap(now);
                }
            }
            Phase::Tap(t0) => {
                if !active {
                    let held = now - t0;
                    self.phase = if held >= TAP_MIN && held <= TAP_MAX {
                        Phase::Gap(now)
                    } else {
                        Phase::Idle // sub-80ms blip = sensor noise
                    };
                } else if now - t0 > TAP_MAX {
                    self.phase = Phase::WaitRelease; // too long for a tap
                }
            }
            Phase::Gap(t1) => {
                if active {
                    self.phase = Phase::Hold(now);
                } else if now - t1 > GAP_MAX {
                    self.phase = Phase::Idle; // bare single tap — no action
                }
            }
            Phase::Hold(t2) => {
                if !active {
                    // Bare double-tap — deliberately NO action (shifter armour).
                    self.phase = Phase::Idle;
                } else if now - t2 >= HOLD_MIN {
                    self.phase = Phase::WaitRelease;
                    return true;
                }
            }
            Phase::WaitRelease => {
                if !active {
                    self.phase = Phase::Idle;
                }
            }
        }
        false
    }
}

/// Temporal press-pattern solver for one pressure glove.
pub struct PressPatternSolver {
    left: Channel,
    right: Channel,
    /// ≥4 fingers continuously pressed since.
    grip_since: Option<Instant>,
    /// Grip guard tripped — inert until <2 fingers pressed.
    disarmed: bool,
    /// Bump guard: eat everything until this instant.
    silence_until: Option<Instant>,
    /// Brake gate tail: eat everything until this instant (refreshed while
    /// index/middle stay pressed).
    brake_until: Option<Instant>,
}

impl Default for PressPatternSolver {
    fn default() -> Self {
        Self::new()
    }
}

impl PressPatternSolver {
    pub fn new() -> Self {
        PressPatternSolver {
            left: Channel::new(),
            right: Channel::new(),
            grip_since: None,
            disarmed: false,
            silence_until: None,
            brake_until: None,
        }
    }

    /// Feed one judged frame (`bend` = thumb, index, middle, ring, pinky).
    /// Returns the patterns that completed on this frame.
    pub fn feed(&mut self, bend: &[u16; 5], now: Instant) -> Vec<PressEvent> {
        let p: [bool; 5] = std::array::from_fn(|i| bend[i] > PRESS_THRESH);
        let (thumb, index, middle, ring, pinky) = (p[0], p[1], p[2], p[3], p[4]);
        let count = p.iter().filter(|&&x| x).count();

        // ── grip / bump guard ────────────────────────────────────────────
        if count >= 4 {
            self.left.reset();
            self.right.reset();
            match self.grip_since {
                None => self.grip_since = Some(now),
                Some(t0) if now - t0 >= GRIP_DISARM_AFTER => self.disarmed = true,
                Some(_) => {}
            }
            return Vec::new();
        }
        if self.grip_since.take().is_some() && !self.disarmed {
            // Short clench (road shock) just ended — global silence window.
            self.silence_until = Some(now + BUMP_SILENCE);
        }
        if self.disarmed {
            if count < 2 {
                self.disarmed = false; // re-armed; channels are already reset
            }
            return Vec::new();
        }
        if let Some(t) = self.silence_until {
            if now < t {
                self.left.reset();
                self.right.reset();
                return Vec::new();
            }
            self.silence_until = None;
        }

        // ── brake gate (index/middle = brake pull, never a gesture) ─────
        if index || middle {
            self.brake_until = Some(now + BRAKE_TAIL);
            self.left.reset();
            self.right.reset();
            return Vec::new();
        }
        if let Some(t) = self.brake_until {
            if now < t {
                self.left.reset();
                self.right.reset();
                return Vec::new();
            }
            self.brake_until = None;
        }

        // ── channels ─────────────────────────────────────────────────────
        // Left = thumb alone (ring/pinky veto); right = ring alone with the
        // pinky as DON'T-CARE (it co-flexes with the ring — requiring OR
        // vetoing it would break the gesture) and thumb as veto. Index/middle
        // exclusion is already the brake gate.
        let mut out = Vec::new();
        if self.left.step(thumb, ring || pinky, now) {
            out.push(PressEvent::LeftTurnToggle);
        }
        if self.right.step(ring, thumb, now) {
            out.push(PressEvent::RightTurnToggle);
        }
        out
    }
}

/// Latched turn-signal state → `LS:`/`RS:` socket lines on every change.
pub struct SignalState {
    left_since: Option<Instant>,
    right_since: Option<Instant>,
}

impl Default for SignalState {
    fn default() -> Self {
        Self::new()
    }
}

impl SignalState {
    pub fn new() -> Self {
        SignalState {
            left_since: None,
            right_since: None,
        }
    }

    /// Apply one completed pattern; returns the socket lines to emit.
    pub fn apply(&mut self, ev: PressEvent, now: Instant) -> Vec<Vec<u8>> {
        let mut out = Vec::new();
        match ev {
            PressEvent::LeftTurnToggle => {
                if self.left_since.take().is_some() {
                    out.push(b"LS:0\n".to_vec()); // same side again = cancel
                } else {
                    if self.right_since.take().is_some() {
                        out.push(b"RS:0\n".to_vec()); // real-blinker exclusivity
                    }
                    self.left_since = Some(now);
                    out.push(b"LS:1\n".to_vec());
                }
            }
            PressEvent::RightTurnToggle => {
                if self.right_since.take().is_some() {
                    out.push(b"RS:0\n".to_vec());
                } else {
                    if self.left_since.take().is_some() {
                        out.push(b"LS:0\n".to_vec());
                    }
                    self.right_since = Some(now);
                    out.push(b"RS:1\n".to_vec());
                }
            }
        }
        out
    }

    /// Current latched state (left, right) — mirrored to downstream sinks
    /// (the 200helmet 0xFFE2 light char) whenever it changes.
    pub fn state(&self) -> (bool, bool) {
        (self.left_since.is_some(), self.right_since.is_some())
    }

    /// Periodic expiry check (call from the hub tick). A forgotten signal
    /// auto-clears after SIGNAL_TIMEOUT.
    pub fn tick(&mut self, now: Instant) -> Vec<Vec<u8>> {
        let mut out = Vec::new();
        if let Some(t) = self.left_since {
            if now - t >= SIGNAL_TIMEOUT {
                self.left_since = None;
                out.push(b"LS:0\n".to_vec());
            }
        }
        if let Some(t) = self.right_since {
            if now - t >= SIGNAL_TIMEOUT {
                self.right_since = None;
                out.push(b"RS:0\n".to_vec());
            }
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const FRAME_MS: u64 = 36; // ~28 Hz

    const REST: [u16; 5] = [0, 0, 0, 0, 0];
    const THUMB: [u16; 5] = [1000, 0, 0, 0, 0];
    const RING_PINKY: [u16; 5] = [0, 0, 0, 1000, 1000];
    const RING_ONLY: [u16; 5] = [0, 0, 0, 1000, 0];
    const BRAKE: [u16; 5] = [0, 1000, 1000, 0, 0];
    const CLENCH: [u16; 5] = [1000, 1000, 1000, 1000, 1000];

    /// Frame-by-frame driver with a synthetic 28 Hz clock.
    struct Sim {
        solver: PressPatternSolver,
        t: Instant,
    }

    impl Sim {
        fn new() -> Self {
            Sim {
                solver: PressPatternSolver::new(),
                t: Instant::now(),
            }
        }

        /// Hold `bend` for `ms`, collecting events.
        fn hold(&mut self, bend: [u16; 5], ms: u64) -> Vec<PressEvent> {
            let mut out = Vec::new();
            let mut elapsed = 0;
            while elapsed < ms {
                self.t += Duration::from_millis(FRAME_MS);
                elapsed += FRAME_MS;
                out.extend(self.solver.feed(&bend, self.t));
            }
            out
        }

        /// The canonical TAP-HOLD: tap 150 ms, gap 150 ms, hold 500 ms.
        fn tap_hold(&mut self, bend: [u16; 5]) -> Vec<PressEvent> {
            let mut out = Vec::new();
            out.extend(self.hold(bend, 150));
            out.extend(self.hold(REST, 150));
            out.extend(self.hold(bend, 500));
            out.extend(self.hold(REST, 100));
            out
        }
    }

    #[test]
    fn thumb_tap_hold_fires_left_once() {
        let mut s = Sim::new();
        assert_eq!(s.tap_hold(THUMB), vec![PressEvent::LeftTurnToggle]);
    }

    #[test]
    fn ring_with_pinky_copress_fires_right_once() {
        // Pinky co-flexing with the ring must be tolerated (don't-care).
        let mut s = Sim::new();
        assert_eq!(s.tap_hold(RING_PINKY), vec![PressEvent::RightTurnToggle]);
    }

    #[test]
    fn ring_alone_fires_right() {
        let mut s = Sim::new();
        assert_eq!(s.tap_hold(RING_ONLY), vec![PressEvent::RightTurnToggle]);
    }

    #[test]
    fn pinky_alone_is_inert() {
        // Right channel is the RING; a pinky-only press drives nothing.
        let mut s = Sim::new();
        assert!(s.tap_hold([0, 0, 0, 0, 1000]).is_empty());
    }

    #[test]
    fn bare_double_tap_does_nothing() {
        // Shimano armour: tap-tap without the hold stage must be silent.
        let mut s = Sim::new();
        let mut ev = s.hold(THUMB, 150);
        ev.extend(s.hold(REST, 150));
        ev.extend(s.hold(THUMB, 150)); // released before HOLD_MIN
        ev.extend(s.hold(REST, 400));
        assert!(ev.is_empty());
    }

    #[test]
    fn bare_long_press_does_nothing() {
        let mut s = Sim::new();
        let mut ev = s.hold(THUMB, 1500);
        ev.extend(s.hold(REST, 200));
        assert!(ev.is_empty());
    }

    #[test]
    fn stale_gap_does_not_chain() {
        // Tap, wait past GAP_MAX, then a bare hold — must not fire.
        let mut s = Sim::new();
        let mut ev = s.hold(THUMB, 150);
        ev.extend(s.hold(REST, 700)); // > GAP_MAX (500) with frame-quantise slack
        ev.extend(s.hold(THUMB, 600));
        ev.extend(s.hold(REST, 100));
        assert!(ev.is_empty());
    }

    #[test]
    fn brake_suppresses_patterns() {
        // Braking mid-pattern kills it; nothing may fire.
        let mut s = Sim::new();
        let mut ev = s.hold(THUMB, 150);
        ev.extend(s.hold(BRAKE, 300));
        ev.extend(s.hold(THUMB, 600));
        ev.extend(s.hold(REST, 100));
        assert!(ev.is_empty());
    }

    #[test]
    fn brake_tail_blocks_immediate_start() {
        let mut s = Sim::new();
        let mut ev = s.hold(BRAKE, 300);
        ev.extend(s.hold(REST, 100)); // still inside the 400 ms tail
        ev.extend(s.hold(THUMB, 150)); // this "tap" lands in the tail → eaten
        ev.extend(s.hold(REST, 150));
        ev.extend(s.hold(THUMB, 500));
        ev.extend(s.hold(REST, 100));
        assert!(ev.is_empty());
    }

    #[test]
    fn pattern_works_after_brake_tail_expires() {
        let mut s = Sim::new();
        let mut ev = s.hold(BRAKE, 300);
        ev.extend(s.hold(REST, 600)); // tail fully expired
        ev.extend(s.tap_hold(THUMB));
        assert_eq!(ev, vec![PressEvent::LeftTurnToggle]);
    }

    #[test]
    fn bump_clench_silences_then_recovers() {
        let mut s = Sim::new();
        let mut ev = s.hold(CLENCH, 108); // 3 frames of road shock
        ev.extend(s.hold(REST, 108)); // inside 500 ms silence
        ev.extend(s.hold(THUMB, 150)); // eaten
        ev.extend(s.hold(REST, 600)); // silence expires
        assert!(ev.is_empty());
        // Clean pattern afterwards works.
        assert_eq!(s.tap_hold(THUMB), vec![PressEvent::LeftTurnToggle]);
    }

    #[test]
    fn sustained_grip_disarms_until_release() {
        let mut s = Sim::new();
        let mut ev = s.hold(CLENCH, 2500); // > 2 s → disarm
        // Drop to 3 fingers — still ≥2, stays disarmed.
        ev.extend(s.hold([1000, 0, 0, 1000, 1000], 300));
        ev.extend(s.hold(THUMB, 150)); // 1 finger → re-arms on this frame
        ev.extend(s.hold(REST, 150));
        assert!(ev.is_empty());
        // Fully released and re-armed: pattern works again.
        assert_eq!(s.tap_hold(THUMB), vec![PressEvent::LeftTurnToggle]);
    }

    #[test]
    fn cross_channel_exclusion() {
        // Thumb pattern with ring pressed mid-hold must abort.
        let mut s = Sim::new();
        let mut ev = s.hold(THUMB, 150);
        ev.extend(s.hold(REST, 150));
        ev.extend(s.hold([1000, 0, 0, 1000, 0], 600)); // thumb+ring
        ev.extend(s.hold(REST, 100));
        assert!(ev.is_empty());
    }

    // ── SignalState ──────────────────────────────────────────────────────

    fn lines(v: &[Vec<u8>]) -> Vec<String> {
        v.iter()
            .map(|b| String::from_utf8_lossy(b).into_owned())
            .collect()
    }

    #[test]
    fn signal_toggle_and_exclusivity() {
        let mut sig = SignalState::new();
        let t0 = Instant::now();
        assert_eq!(lines(&sig.apply(PressEvent::LeftTurnToggle, t0)), ["LS:1\n"]);
        // Opposite side cancels left first (real blinker semantics).
        assert_eq!(
            lines(&sig.apply(PressEvent::RightTurnToggle, t0)),
            ["LS:0\n", "RS:1\n"]
        );
        // Same side again = cancel.
        assert_eq!(lines(&sig.apply(PressEvent::RightTurnToggle, t0)), ["RS:0\n"]);
    }

    #[test]
    fn signal_expires_after_timeout() {
        let mut sig = SignalState::new();
        let t0 = Instant::now();
        sig.apply(PressEvent::LeftTurnToggle, t0);
        assert!(sig.tick(t0 + Duration::from_secs(89)).is_empty());
        assert_eq!(
            lines(&sig.tick(t0 + Duration::from_secs(91))),
            ["LS:0\n"]
        );
        // Idempotent after expiry.
        assert!(sig.tick(t0 + Duration::from_secs(92)).is_empty());
    }
}
