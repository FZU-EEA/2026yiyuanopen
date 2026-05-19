//! MQTT client for the "MQTT" tab — DSLamp (Death Stranding Lamp) control.
//!
//! Talks to an MQTT broker — by default `192.168.3.193:1883`,
//! overridable via the `MQTT_BROKER` env var (`host:port`), anonymous
//! auth. The broker bridges the DSLamp devices, which speak the JSON
//! command/state protocol documented in
//! `Death Stranding Table Lamp/PROTOCOL.md`:
//!
//! * Command topic `lamp/{SUFFIX}/cmd` — device subscribes; we publish
//!   JSON commands here.
//! * State topic   `lamp/{SUFFIX}/state` — device publishes (retained);
//!   we subscribe `lamp/+/state` to discover every lamp at once.
//!
//! Structure intentionally mirrors `src/api.rs` and `src/xiaomi.rs`
//! (tokio + tracing, a `Clone` handle holding `Arc` shared state).
//!
//! NOTE FOR FUTURE MODIFIERS: this module owns the *network* side of
//! the MQTT feature only. It never touches the bottom-nav model — the
//! MQTT tab is a fixed entry registered exactly once in
//! `main::init_bottom_nav`. Do NOT push a nav tab from the listener
//! loop; that mirrors the original 米家 duplicate-tab fix.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use rumqttc::{AsyncClient, Event, Incoming, MqttOptions, QoS};
use serde::Deserialize;
use tokio::sync::mpsc;

/// Default broker when `MQTT_BROKER` is unset (`host:port`).
///
/// NOTE: this is a *development* default pointing at a LAN broker on
/// the integration bench. Production / on-board deployments MUST set
/// `MQTT_BROKER` explicitly (e.g. to a localhost mosquitto or the real
/// broker address) — do not rely on this literal. It is kept only so a
/// desktop dev build connects to something without extra env setup; if
/// the host is unreachable the listener simply retries with backoff and
/// the MQTT tab shows "offline", which is harmless.
pub const DEFAULT_BROKER: &str = "192.168.3.193:1883";

/// Wildcard subscription that discovers every DSLamp's retained state.
const STATE_WILDCARD: &str = "lamp/+/state";

/// One DSLamp's parsed state, decoded from a retained `lamp/{SUFFIX}/state`
/// JSON message. Only the fields the UI consumes are decoded; unknown
/// fields are ignored so the protocol can evolve.
///
/// Mirrors §5 of PROTOCOL.md.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct LampState {
    /// Device online flag (present while the lamp's MQTT link is up).
    #[serde(default = "default_true")]
    pub online: bool,
    /// Device name, e.g. `DSLamp-FFFE14`.
    #[serde(default)]
    pub name: String,
    /// On/off power state.
    #[serde(default)]
    pub power: bool,
    /// Current RGB colour, each channel 0..=255.
    #[serde(default)]
    pub color: [u8; 3],
    /// Global brightness, 0.0..=1.0.
    #[serde(default)]
    pub brightness: f64,
    /// Active light effect: `static` / `rainbow_cycle` / `rainbow_chase`
    /// / `breath` / `off`.
    #[serde(default)]
    pub effect: String,
    /// Wi-Fi connected.
    // Decoded for protocol completeness; the UI does not surface it yet.
    #[allow(dead_code)]
    #[serde(default)]
    pub wifi: bool,
    /// MQTT broker connected (device side).
    // Decoded for protocol completeness; the UI does not surface it yet.
    #[allow(dead_code)]
    #[serde(default)]
    pub mqtt: bool,
    /// Per-strip state — exactly 5 objects, index 0 = leftmost. Older
    /// firmware that predates the per-strip protocol omits this field;
    /// `#[serde(default)]` then yields an empty vec and the UI falls
    /// back to whole-lamp control only.
    #[serde(default)]
    pub strips: Vec<StripState>,
}

fn default_true() -> bool {
    true
}

/// One LED strip's parsed state, decoded from an element of the
/// `strips` array in a retained `lamp/{SUFFIX}/state` message.
///
/// The DSLamp has exactly 5 strips; index 0 = leftmost. Strip 3 has
/// 14 LEDs while the others differ, but that count never reaches the
/// UI — only power / colour / brightness / effect do.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct StripState {
    /// On/off power state for this strip.
    #[serde(default)]
    pub power: bool,
    /// This strip's RGB colour, each channel 0..=255.
    #[serde(default)]
    pub color: [u8; 3],
    /// This strip's brightness, 0.0..=1.0.
    #[serde(default)]
    pub brightness: f64,
    /// This strip's active light effect: `static` / `rainbow_cycle`
    /// / `rainbow_chase` / `breath` / `off`.
    #[serde(default)]
    pub effect: String,
}

/// A discovered DSLamp: its topic suffix plus the latest decoded state.
#[derive(Debug, Clone)]
pub struct Lamp {
    /// Topic suffix, e.g. `FFFE14` (extracted from `lamp/{SUFFIX}/state`).
    pub suffix: String,
    /// Latest state for this lamp.
    pub state: LampState,
}

/// One outbound DSLamp command (§4 of PROTOCOL.md). Fields are
/// optional — only the set ones are serialised, and the device keeps
/// every unspecified field at its current value.
#[derive(Debug, Clone, serde::Serialize, Default)]
pub struct LampCommand {
    /// Optional strip index 0..=4. When set, `power`/`color`/
    /// `brightness`/`effect` apply ONLY to that strip; when absent,
    /// they apply to all strips (whole-lamp command).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub strip: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub power: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub color: Option<[u8; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub brightness: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub effect: Option<String>,
}

/// Broker-level connection status, surfaced to the UI.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum ConnStatus {
    /// Never connected yet, or actively retrying.
    #[default]
    Connecting,
    /// Broker link is up (received a `ConnAck`).
    Online,
    /// Link dropped; the listener loop is backing off before a retry.
    Offline,
}

/// Shared inner state behind the `Clone` handle.
struct Inner {
    /// Discovered lamps keyed by topic suffix.
    lamps: Mutex<HashMap<String, LampState>>,
    /// Latest broker connection status.
    status: Mutex<ConnStatus>,
}

/// Cloneable handle to the MQTT client.
///
/// The actual network I/O runs in `run_listener`, spawned once on the
/// tokio runtime. All clones share the same discovered-lamp map, status
/// flag, and (once connected) the underlying `AsyncClient` used to
/// publish commands.
#[derive(Clone)]
pub struct Mqtt {
    /// `host:port` of the broker.
    broker: Arc<str>,
    inner: Arc<Inner>,
    /// Set once the listener has an `AsyncClient`; used by `publish_*`.
    /// Behind a mutex because it is populated by the listener task
    /// after the handle has already been cloned into UI callbacks.
    client: Arc<Mutex<Option<AsyncClient>>>,
}

impl Mqtt {
    /// Build a client from an explicit `host:port` broker address.
    pub fn new(broker: &str) -> Self {
        Self {
            broker: Arc::from(broker.trim()),
            inner: Arc::new(Inner {
                lamps: Mutex::new(HashMap::new()),
                status: Mutex::new(ConnStatus::Connecting),
            }),
            client: Arc::new(Mutex::new(None)),
        }
    }

    /// Build a client using `MQTT_BROKER` (default `192.168.3.193:1883`).
    pub fn from_env() -> Self {
        let broker =
            std::env::var("MQTT_BROKER").unwrap_or_else(|_| DEFAULT_BROKER.to_string());
        tracing::info!("MQTT broker: {}", broker);
        Self::new(&broker)
    }

    /// Current broker connection status.
    pub fn status(&self) -> ConnStatus {
        *self.inner.status.lock().unwrap()
    }

    /// The broker `host:port` this client targets — for UI display.
    pub fn broker(&self) -> &str {
        &self.broker
    }

    /// Snapshot of every discovered lamp, sorted by suffix for a stable
    /// UI ordering across refreshes.
    pub fn lamps(&self) -> Vec<Lamp> {
        let map = self.inner.lamps.lock().unwrap();
        let mut out: Vec<Lamp> = map
            .iter()
            .map(|(suffix, state)| Lamp {
                suffix: suffix.clone(),
                state: state.clone(),
            })
            .collect();
        out.sort_by(|a, b| a.suffix.cmp(&b.suffix));
        out
    }

    /// Publish a JSON command to `lamp/{suffix}/cmd`.
    ///
    /// No-op (logs a warning) if the broker link is not yet up. The
    /// caller is expected to apply the change optimistically to the UI;
    /// the device's retained state echo will reconcile any drift.
    pub async fn publish_command(
        &self,
        suffix: &str,
        cmd: &LampCommand,
    ) -> anyhow::Result<()> {
        let client = {
            let guard = self.client.lock().unwrap();
            guard.clone()
        };
        let Some(client) = client else {
            tracing::warn!("mqtt publish skipped — broker not connected");
            return Ok(());
        };
        let topic = format!("lamp/{}/cmd", suffix);
        let payload = serde_json::to_vec(cmd)?;
        tracing::debug!("mqtt publish {} {:?}", topic, cmd);
        // QoS 0 — cmd topic is not retained; matches the protocol's
        // fire-and-forget command channel.
        client
            .publish(topic, QoS::AtMostOnce, false, payload)
            .await?;
        Ok(())
    }

    /// Convenience: turn a lamp on/off.
    pub async fn set_power(&self, suffix: &str, on: bool) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                power: Some(on),
                ..Default::default()
            },
        )
        .await
    }

    /// Convenience: set a lamp's brightness, 0.0..=1.0.
    pub async fn set_brightness(&self, suffix: &str, b: f64) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                brightness: Some(b.clamp(0.0, 1.0)),
                ..Default::default()
            },
        )
        .await
    }

    /// Convenience: set a lamp's static colour (also forces `static`
    /// effect so the colour is actually shown).
    pub async fn set_color(&self, suffix: &str, rgb: [u8; 3]) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                color: Some(rgb),
                effect: Some("static".to_string()),
                ..Default::default()
            },
        )
        .await
    }

    /// Convenience: set a lamp's light effect.
    pub async fn set_effect(&self, suffix: &str, effect: &str) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                effect: Some(effect.to_string()),
                ..Default::default()
            },
        )
        .await
    }

    // ---- Per-strip commands -------------------------------------------
    // Each adds the `"strip"` integer (0..=4) so the command targets a
    // single LED strip rather than the whole lamp. The device's retained
    // state echo (now carrying the `strips` array) reconciles the UI.

    /// Per-strip: turn one strip on/off (`strip` 0..=4).
    pub async fn set_strip_power(
        &self,
        suffix: &str,
        strip: u8,
        on: bool,
    ) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                strip: Some(strip),
                power: Some(on),
                ..Default::default()
            },
        )
        .await
    }

    /// Per-strip: set one strip's brightness, 0.0..=1.0.
    pub async fn set_strip_brightness(
        &self,
        suffix: &str,
        strip: u8,
        b: f64,
    ) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                strip: Some(strip),
                brightness: Some(b.clamp(0.0, 1.0)),
                ..Default::default()
            },
        )
        .await
    }

    /// Per-strip: set one strip's static colour (also forces the
    /// `static` effect so the colour is actually shown).
    pub async fn set_strip_color(
        &self,
        suffix: &str,
        strip: u8,
        rgb: [u8; 3],
    ) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                strip: Some(strip),
                color: Some(rgb),
                effect: Some("static".to_string()),
                ..Default::default()
            },
        )
        .await
    }

    /// Per-strip: set one strip's light effect.
    pub async fn set_strip_effect(
        &self,
        suffix: &str,
        strip: u8,
        effect: &str,
    ) -> anyhow::Result<()> {
        self.publish_command(
            suffix,
            &LampCommand {
                strip: Some(strip),
                effect: Some(effect.to_string()),
                ..Default::default()
            },
        )
        .await
    }

    /// Long-lived listener loop. Connects to the broker, subscribes to
    /// `lamp/+/state`, decodes every retained / live state message into
    /// the discovered-lamp map, and signals `tx` with `()` whenever the
    /// lamp set or broker status changes so the UI can re-render.
    ///
    /// Auto-reconnects with exponential backoff, mirroring
    /// `api::Api::ws_loop`. Never returns.
    ///
    /// Signal sends use `try_send`, NOT `send().await`: the signal is a
    /// pure "something changed" edge with no payload, so a dropped one
    /// (channel `Full` because the UI-refresh task is still busy) is
    /// harmless — the next signal, or the refresh already in flight,
    /// re-reads the latest state. Using `.await` here would let a
    /// lagging UI back-pressure and stall the broker event loop, which
    /// must keep polling to stay connected.
    pub async fn run_listener(&self, tx: mpsc::Sender<()>) {
        let mut backoff_ms: u64 = 500;
        let mut session: u64 = 0;
        loop {
            session += 1;
            // Unique client id per attempt so a stale broker-side
            // session from a previous crash does not collide.
            let client_id = format!("smart-home-slint-{}", session);
            let (host, port) = parse_broker(&self.broker);
            tracing::info!("mqtt: connecting to {}:{}", host, port);

            let mut opts = MqttOptions::new(client_id, host, port);
            opts.set_keep_alive(Duration::from_secs(60));
            opts.set_clean_session(true);
            // Anonymous auth — no credentials set.

            let (client, mut eventloop) = AsyncClient::new(opts, 32);
            // Publish the freshly-built client so UI callbacks can use it.
            {
                *self.client.lock().unwrap() = Some(client.clone());
            }

            // Subscribe to the lamp-discovery wildcard. Retained state
            // messages arrive immediately after SubAck.
            if let Err(e) = client.subscribe(STATE_WILDCARD, QoS::AtMostOnce).await {
                tracing::warn!("mqtt: subscribe failed: {}", e);
            }

            // Drain the event loop until a hard error breaks us out.
            loop {
                match eventloop.poll().await {
                    Ok(Event::Incoming(Incoming::ConnAck(_))) => {
                        tracing::info!("mqtt: connected to broker");
                        backoff_ms = 500;
                        self.set_status(ConnStatus::Online);
                        // Fire-and-forget — see method doc. A `Full`
                        // channel just means a refresh is already
                        // pending, which will pick up this change.
                        let _ = tx.try_send(());
                    }
                    Ok(Event::Incoming(Incoming::Publish(p))) => {
                        if self.ingest_state(&p.topic, &p.payload) {
                            let _ = tx.try_send(());
                        }
                    }
                    Ok(_) => {}
                    Err(e) => {
                        tracing::warn!("mqtt: connection lost: {}", e);
                        break;
                    }
                }
            }

            // Connection dropped — clear the publish handle, mark
            // offline, back off, then retry.
            {
                *self.client.lock().unwrap() = None;
            }
            self.set_status(ConnStatus::Offline);
            let _ = tx.try_send(());
            tokio::time::sleep(Duration::from_millis(backoff_ms)).await;
            backoff_ms = (backoff_ms * 2).min(10_000);
            self.set_status(ConnStatus::Connecting);
        }
    }

    fn set_status(&self, s: ConnStatus) {
        *self.inner.status.lock().unwrap() = s;
    }

    /// Decode one `lamp/{SUFFIX}/state` message into the lamp map.
    /// Returns `true` if the map changed (so the UI should refresh).
    fn ingest_state(&self, topic: &str, payload: &[u8]) -> bool {
        let Some(suffix) = suffix_from_state_topic(topic) else {
            return false;
        };
        // An empty retained payload is the broker clearing a retained
        // message — drop the lamp from the discovered set.
        if payload.is_empty() {
            let mut map = self.inner.lamps.lock().unwrap();
            return map.remove(suffix).is_some();
        }
        match serde_json::from_slice::<LampState>(payload) {
            Ok(state) => {
                tracing::debug!("mqtt state {} -> {:?}", suffix, state);
                let mut map = self.inner.lamps.lock().unwrap();
                map.insert(suffix.to_string(), state);
                true
            }
            Err(e) => {
                tracing::warn!("mqtt: bad state JSON on {}: {}", topic, e);
                false
            }
        }
    }
}

/// Split a `host:port` broker string into `(host, port)`. Falls back to
/// port 1883 if the port is missing or unparseable.
fn parse_broker(broker: &str) -> (String, u16) {
    match broker.rsplit_once(':') {
        Some((h, p)) => (h.to_string(), p.trim().parse().unwrap_or(1883)),
        None => (broker.to_string(), 1883),
    }
}

/// Extract `{SUFFIX}` from a `lamp/{SUFFIX}/state` topic. Returns
/// `None` for any topic that does not match that shape.
fn suffix_from_state_topic(topic: &str) -> Option<&str> {
    let mut parts = topic.split('/');
    match (parts.next(), parts.next(), parts.next(), parts.next()) {
        (Some("lamp"), Some(suffix), Some("state"), None) if !suffix.is_empty() => {
            Some(suffix)
        }
        _ => None,
    }
}
