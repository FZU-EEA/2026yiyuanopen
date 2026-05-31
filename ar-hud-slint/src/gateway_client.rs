//! Smart-home gateway client.
//!
//! Spawns its own OS thread with a current-thread tokio runtime so the
//! Slint main thread stays single-threaded and non-async. Each connection
//! attempt:
//!   1. GET /api/ar/snapshot once for the initial fill (cheap and ws-hello
//!      duplicates it, but this lets the UI render in <100 ms even when
//!      the WS handshake is slow).
//!   2. WS connect /api/ar/ws?token=... — every frame is decoded into an
//!      `ArWsFrame` and forwarded as a `GatewayMsg` over the channel.
//!   3. On error / clean close: emit `LinkState::Down`, exponential backoff
//!      to 10 s, retry.
//!
//! Auth: `GatewayConfig::token` empty means "no auth" — the backend will
//! accept loopback unconditionally, and LAN callers with `AR_TOKEN=""` set
//! on the backend.

use std::sync::mpsc::Sender;
use std::time::Duration;

use anyhow::{Context, Result};
use futures::{SinkExt, StreamExt};
use tokio_tungstenite::tungstenite::Message;
use tracing::{debug, info, warn};

use crate::gateway_data::{ArSnapshot, ArWsFrame, GatewayMsg, LinkState};

#[derive(Clone)]
pub struct GatewayConfig {
    /// e.g. "http://192.168.3.200:8765" (no trailing slash required).
    pub base_url: String,
    /// AR_TOKEN — empty for dev/no-auth.
    pub token: String,
}

/// Spawn the long-lived gateway-client thread. Returns immediately.
pub fn spawn(cfg: GatewayConfig, tx: Sender<GatewayMsg>) {
    std::thread::Builder::new()
        .name("gateway-client".into())
        .spawn(move || {
            let rt = match tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
            {
                Ok(r) => r,
                Err(e) => {
                    warn!(error = ?e, "tokio runtime build failed; gateway disabled");
                    return;
                }
            };
            rt.block_on(run_loop(cfg, tx));
        })
        .expect("spawn gateway-client thread");
}

async fn run_loop(cfg: GatewayConfig, tx: Sender<GatewayMsg>) {
    let mut backoff = Duration::from_millis(500);
    loop {
        let _ = tx.send(GatewayMsg::Link(LinkState::Connecting));
        match run_once(&cfg, &tx).await {
            Ok(()) => {
                debug!("gateway ws stream ended cleanly");
                backoff = Duration::from_millis(500);
            }
            Err(e) => warn!(error = %e, "gateway client error"),
        }
        let _ = tx.send(GatewayMsg::Link(LinkState::Down));
        tokio::time::sleep(backoff).await;
        backoff = (backoff * 2).min(Duration::from_secs(10));
    }
}

async fn run_once(cfg: &GatewayConfig, tx: &Sender<GatewayMsg>) -> Result<()> {
    // Best-effort snapshot pull. Failure here is non-fatal: the WS hello
    // covers the same data; we just lose the early-render head start.
    if let Ok(snap) = fetch_snapshot(cfg).await {
        let _ = tx.send(GatewayMsg::Snapshot(snap));
    }

    let ws_url = build_ws_url(&cfg.base_url, &cfg.token)?;
    info!("gateway ws connect {}", redact_token(&ws_url));
    let (ws, _resp) = tokio_tungstenite::connect_async(ws_url.as_str())
        .await
        .context("ws connect")?;

    let _ = tx.send(GatewayMsg::Link(LinkState::Up));

    let (_sink, mut stream) = ws.split();

    while let Some(msg) = stream.next().await {
        let msg = msg.context("ws recv")?;
        match msg {
            Message::Text(s) => match serde_json::from_str::<ArWsFrame>(&s) {
                Ok(frame) => dispatch(frame, tx),
                Err(e) => warn!(
                    "ws frame decode: {e}  body[..120]={}",
                    &s[..s.len().min(120)]
                ),
            },
            Message::Close(_) => break,
            Message::Ping(_) | Message::Pong(_) | Message::Binary(_) | Message::Frame(_) => {}
        }
    }
    Ok(())
}

fn dispatch(frame: ArWsFrame, tx: &Sender<GatewayMsg>) {
    let msg = match frame {
        ArWsFrame::Hello { snapshot } => GatewayMsg::Snapshot(snapshot),
        ArWsFrame::DeviceUpdate { device } => GatewayMsg::Device(device),
        ArWsFrame::TelemetryBrief { rooms } => GatewayMsg::Telemetry(rooms),
        ArWsFrame::Alert { alert } => GatewayMsg::Alert(alert),
        ArWsFrame::Asr { text } => GatewayMsg::Asr(text),
        ArWsFrame::SecurityMode { mode } => GatewayMsg::SecurityMode(mode),
        ArWsFrame::SceneActivated { scene_id } => GatewayMsg::SceneActivated(scene_id),
    };
    let _ = tx.send(msg);
}

async fn fetch_snapshot(cfg: &GatewayConfig) -> Result<ArSnapshot> {
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(4))
        .build()
        .context("reqwest client build")?;
    let url = format!("{}/api/ar/snapshot", cfg.base_url.trim_end_matches('/'));
    let mut req = client.get(&url);
    if !cfg.token.is_empty() {
        req = req.bearer_auth(&cfg.token);
    }
    let r = req.send().await.context("snapshot request")?;
    if !r.status().is_success() {
        anyhow::bail!("snapshot http {}", r.status());
    }
    let snap = r.json::<ArSnapshot>().await.context("snapshot decode")?;
    Ok(snap)
}

/// Translate http(s):// → ws(s):// and append /api/ar/ws + token query.
fn build_ws_url(base: &str, token: &str) -> Result<String> {
    let trimmed = base.trim_end_matches('/');
    let with_scheme = if let Some(rest) = trimmed.strip_prefix("http://") {
        format!("ws://{rest}")
    } else if let Some(rest) = trimmed.strip_prefix("https://") {
        format!("wss://{rest}")
    } else {
        anyhow::bail!("unsupported url scheme in {base}");
    };
    let q = if token.is_empty() {
        String::new()
    } else {
        format!("?token={}", urlencode(token))
    };
    Ok(format!("{with_scheme}/api/ar/ws{q}"))
}

fn redact_token(url: &str) -> String {
    if let Some(idx) = url.find("token=") {
        let mut s = url[..idx + 6].to_string();
        s.push_str("***");
        s
    } else {
        url.to_string()
    }
}

/// Minimal urlencoder for the token query param. Sufficient because
/// `secrets.token_urlsafe(24)` only emits `[A-Za-z0-9_-]`, but we keep
/// the safety net for the day someone wires a richer secret in.
fn urlencode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}
