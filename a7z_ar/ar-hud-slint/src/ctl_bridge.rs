//! Phase 9 control bridge — POST glasses-side ops to /api/ar/control.
//!
//! Mirrors gateway_client.rs's architecture: its own std::thread with a
//! current-thread tokio runtime, std mpsc inbound. A small ring buffer
//! holds commands when the gateway is briefly unreachable so a flurry
//! of toggles during a Wi-Fi blip isn't silently dropped.
//!
//! No back-channel to the UI is needed — the WS subscription already
//! delivers the resulting state change as a `device_update` /
//! `security_mode` / `scene_activated` frame.

use std::collections::VecDeque;
use std::sync::mpsc::Receiver;
use std::time::Duration;

use anyhow::{Context, Result};
use serde_json::json;
use tracing::{debug, info, warn};

use crate::gateway_client::GatewayConfig;
use crate::gateway_data::CtlCmd;

/// Bounded retry buffer — older items are discarded if the gateway has
/// been down long enough for this many ops to queue. Large enough for a
/// typical user-interaction burst, small enough to bound memory.
const RETRY_BUFFER_CAP: usize = 32;

pub fn spawn(cfg: GatewayConfig, rx: Receiver<CtlCmd>) {
    std::thread::Builder::new()
        .name("ctl-bridge".into())
        .spawn(move || {
            let rt = match tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                Ok(r) => r,
                Err(e) => {
                    warn!(error = ?e, "ctl_bridge runtime build failed");
                    return;
                }
            };
            rt.block_on(run_loop(cfg, rx));
        })
        .expect("spawn ctl-bridge thread");
}

async fn run_loop(cfg: GatewayConfig, rx: Receiver<CtlCmd>) {
    let client = match reqwest::Client::builder()
        .timeout(Duration::from_secs(4))
        .build()
    {
        Ok(c) => c,
        Err(e) => {
            warn!(error = ?e, "ctl_bridge reqwest client build failed");
            return;
        }
    };
    let url = format!("{}/api/ar/control", cfg.base_url.trim_end_matches('/'));
    info!(%url, "ctl_bridge ready");

    let mut pending: VecDeque<CtlCmd> = VecDeque::with_capacity(RETRY_BUFFER_CAP);

    loop {
        // 1. Pull every command waiting on the channel.
        while let Ok(cmd) = rx.try_recv() {
            if pending.len() >= RETRY_BUFFER_CAP {
                let dropped = pending.pop_front();
                warn!(?dropped, "ctl retry buffer full; dropping oldest");
            }
            pending.push_back(cmd);
        }

        // 2. Drain pending while sends succeed.
        while let Some(front) = pending.front().cloned() {
            match send_one(&client, &url, &cfg.token, &front).await {
                Ok(()) => {
                    pending.pop_front();
                }
                Err(e) => {
                    debug!("ctl send failed, will retry: {e}");
                    break;
                }
            }
        }

        // 3. Idle wait. 200 ms is short enough that user toggles feel
        //    instant but long enough to avoid burning CPU.
        tokio::time::sleep(Duration::from_millis(200)).await;
    }
}

async fn send_one(
    client: &reqwest::Client,
    url: &str,
    token: &str,
    cmd: &CtlCmd,
) -> Result<()> {
    let body = match cmd {
        CtlCmd::Scene(id) => json!({"op": "scene", "id": id}),
        CtlCmd::DeviceToggle(id) => json!({"op": "device_toggle", "id": id}),
        CtlCmd::DeviceValue { id, value } => {
            json!({"op": "device_value", "id": id, "value": value})
        }
        CtlCmd::SecurityMode(mode) => json!({"op": "security_mode", "mode": mode}),
        CtlCmd::AlertAck => json!({"op": "alert_ack"}),
    };
    let mut req = client.post(url).json(&body);
    if !token.is_empty() {
        req = req.bearer_auth(token);
    }
    let r = req.send().await.context("ctl POST")?;
    if !r.status().is_success() {
        anyhow::bail!("ctl http {}", r.status());
    }
    info!(?cmd, "ctl ok");
    Ok(())
}
