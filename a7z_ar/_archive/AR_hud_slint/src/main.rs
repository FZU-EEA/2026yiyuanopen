//! AR HUD — entry point.
//!
//! Initialises the Slint window, spawns the demo replay thread, and runs
//! the Slint event loop.  All UI state is driven via `set_*` calls issued
//! from the demo thread through `slint::invoke_from_event_loop`.
//!
//! # linuxkms backend (on-board)
//! Set `SLINT_BACKEND=linuxkms` before running, or rely on the systemd unit
//! which does this automatically.  The binary must run as root (or a user
//! with DRM master rights) so it can open /dev/dri/card0 directly.
//!
//! # Desktop development (x86/Windows)
//! Build without the linuxkms feature or with `backend-winit` added to
//! Cargo.toml features.  The window will open in a normal desktop window.

#![allow(dead_code)]

mod data;
mod demo;

// Pull in all Slint-generated types (HudWindow, etc.)
slint::include_modules!();

use slint::ComponentHandle;
use std::time::Duration;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // On Linux, hint to the Slint runtime that we want the linuxkms backend
    // (DRM/KMS direct rendering, no display server).  The systemd unit sets
    // this env-var too; setting it here as well makes `cargo run` on the
    // board work without extra shell wrapping.
    #[cfg(target_os = "linux")]
    {
        // Only set if not already overridden by the environment.
        if std::env::var("SLINT_BACKEND").is_err() {
            // SAFETY: no other threads exist yet at this point in main().
            unsafe {
                std::env::set_var("SLINT_BACKEND", "linuxkms");
            }
        }
    }

    // Create the main HUD window (1920×1080, defined in ui/hud.slint).
    let window = HudWindow::new()?;

    // Seed the clock immediately so there is no blank "00:00" flash.
    update_clock(&window);

    // Spawn the demo data thread.  It holds a Weak reference and pushes
    // updates every ~3 s via slint::invoke_from_event_loop.
    let weak = window.as_weak();
    demo::run(weak.clone(), 3.0);

    // Clock updater: refresh HH:MM every 10 seconds using a background thread.
    // (A Slint Timer would also work, but would require an in-.slint callback
    // to call back into Rust — simpler to just push from a thread.)
    {
        let weak_clock = weak.clone();
        std::thread::Builder::new()
            .name("clock-updater".into())
            .spawn(move || loop {
                std::thread::sleep(Duration::from_secs(10));
                let w = weak_clock.clone();
                slint::invoke_from_event_loop(move || {
                    if let Some(win) = w.upgrade() {
                        update_clock(&win);
                    }
                })
                .ok();
            })
            .expect("failed to spawn clock-updater thread");
    }

    // Run the Slint event loop — blocks until the window is closed.
    window.run()?;
    Ok(())
}

/// Write the current local time as "HH:MM" into the window property.
fn update_clock(window: &HudWindow) {
    use chrono::Local;
    let now = Local::now();
    let text = now.format("%H:%M").to_string();
    window.set_clock_text(text.into());
}
