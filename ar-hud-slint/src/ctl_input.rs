//! Phase 9 control-input stub.
//!
//! The A7Z eyewear has no native keyboard or touch. Stage 3 ships an
//! environment-gated demo loop (`CTL_AUTO_DEMO=1`) that injects a
//! repeating sequence of control ops every few seconds so the
//! closed-loop control path can be validated end-to-end on the device:
//!
//!     glasses → ctl_bridge → POST /api/ar/control → StateStore
//!         → WS broadcast → AR /api/ar/ws → gateway_client → UI
//!
//! A subsequent stage will replace this with the real wakeword / UART
//! button driver and a Slint FocusScope key-event handler.

use std::sync::mpsc::Sender;
use std::time::Duration;

use tracing::info;

use crate::gateway_data::CtlCmd;

/// Toggle this list of device IDs in round-robin. The IDs are the ones
/// the gateway seeds in /opt/smart-home-backend/smart_home_backend/seed.py
/// — change here if the seed changes.
const DEMO_DEVICES: &[&str] = &[
    "living.main_light",
    "living.ambient",
    "bedroom.bedlamp",
    "kitchen.exhaust",
];

const DEMO_SCENES: &[&str] = &["home", "movie", "sleep"];

/// Period between demo ops. Slow enough that screenshots can catch each
/// state transition; fast enough to be visibly alive.
const TICK: Duration = Duration::from_secs(6);

pub fn spawn_demo(ctl_tx: Sender<CtlCmd>) {
    std::thread::Builder::new()
        .name("ctl-input-demo".into())
        .spawn(move || {
            info!(
                interval_s = TICK.as_secs(),
                devices = DEMO_DEVICES.len(),
                scenes = DEMO_SCENES.len(),
                "ctl_input demo loop started",
            );
            let mut step: u32 = 0;
            loop {
                std::thread::sleep(TICK);
                // 3 device toggles : 1 scene activate, repeating. Lets
                // the panel show both DeviceUpdate and SceneActivated
                // echoes flowing back over the WS.
                let cmd = if step % 4 == 3 {
                    let s = DEMO_SCENES[(step as usize / 4) % DEMO_SCENES.len()];
                    CtlCmd::Scene(s.into())
                } else {
                    let d = DEMO_DEVICES[(step as usize) % DEMO_DEVICES.len()];
                    CtlCmd::DeviceToggle(d.into())
                };
                info!(?cmd, step, "ctl_input demo tick");
                if ctl_tx.send(cmd).is_err() {
                    break; // bridge gone; bail
                }
                step = step.wrapping_add(1);
            }
        })
        .expect("spawn ctl-input-demo thread");
}
