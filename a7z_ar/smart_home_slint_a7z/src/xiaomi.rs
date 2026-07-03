//! Xiaomi cloud bridge client.
//!
//! Talks to the local FastAPI bridge (`/opt/xiaomi-bridge/app.py`) at
//! `127.0.0.1:8088`, which in turn proxies to Xiaomi's cloud API
//! (`api.io.mi.com`). This means devices across any subnet work
//! transparently — the cloud handles the NAT traversal.
//!
//! The bridge side owns the login/session/RC4 crypto; we just issue
//! JSON RPCs. On startup we fetch the full device list, then poll a
//! small curated subset (see [`CURATED`]) for on/off state every
//! [`POLL_INTERVAL`]. Results are folded into the main `models::State`
//! as a synthetic `米家` room so the existing UI paints them without
//! any Slint-side changes.
//!
//! Power control has two flavors driven by MIoT spec quirks:
//!
//! - **BoolProp** — plug & speaker: the power property is a boolean
//!   you can read AND write, so toggle = read + write inverted.
//! - **IntAction** — TV & monitor: `piid=1` is an *int* enum (0=off,
//!   1=on) that's **read-only**; to flip state you invoke a separate
//!   `turn-off` / `turn-on` action (aiid=1 / aiid=2 on the same siid).
//!   Verified against `xiaomi.tv.mih1` where prop/set returned
//!   `-704220043` but the action succeeded and the TV physically
//!   powered off.

use anyhow::{anyhow, Context};
use reqwest::Client;
use serde_json::{json, Value};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Mutex;

use crate::models::{Device, Room};

pub const DEFAULT_BRIDGE: &str = "http://127.0.0.1:8088";
pub const POLL_INTERVAL: Duration = Duration::from_secs(10);

/// How a device's on/off toggle maps onto MIoT — two patterns in the
/// wild; see module-level docs for the "TV quirk" story.
#[derive(Clone, Copy)]
enum Power {
    /// Readable & writable boolean property (plug, speaker).
    BoolProp { siid: u32, piid: u32 },
    /// Readable int property (0/1) + actions to write. `on_aiid` is
    /// optional because many Xiaomi TVs/monitors only expose a
    /// `turn-off` action — when the display is off the whole SoC
    /// powers down, so no network listener remains for cloud wake.
    /// Verified against `xiaomi.tv.mih1`: aiid=2/3/4 all returned
    /// `-704040005` ("action not found").
    IntAction {
        read_siid: u32,
        read_piid: u32,
        action_siid: u32,
        off_aiid: u32,
        on_aiid: Option<u32>,
    },
}

struct Curated {
    did: &'static str,
    name: &'static str,
    ty: &'static str,
    /// Optional power control (read + optional write).
    power: Option<Power>,
    /// Optional (siid, piid) of an integer value to display on the card
    /// (volume for TVs/speakers, etc). Also the write target for
    /// `key_vol_up` / `key_vol_down` and for soft-mute (see below).
    value: Option<(u32, u32)>,
    /// Clamp range for value writes: (min, max). Ignored if value is None.
    value_range: (i64, i64),
    unit: &'static str,
    /// `key_mute` is implemented as *soft mute*: volume is toggled
    /// between its saved pre-mute level and 0. Probing siid=4 piid=2
    /// on xiaomi.tv.mih1 showed the write went through but the TV
    /// never went silent, and nearby bool props (siid=8 piid=1) are
    /// actually the display-on toggle — setting them false blacks
    /// the screen and confuses the user. Soft-mute avoids the whole
    /// minefield and works 100% of the time because volume writes
    /// are verified reliable.
    supports_soft_mute: bool,
    /// Optional LAN IP for devices that expose a direct HTTP control
    /// plane (Xiaomi TVs on port 6095). When set, D-pad / home / back
    /// keys route here instead of MIoT cloud; far lower latency and
    /// supports commands the cloud rejects (`send_key` over MIoT
    /// returns `INVALID OPERATION` on xiaomi.tv.mih1, but this
    /// undocumented HTTP endpoint accepts `home`/`back`/`up`/`down`/
    /// `left`/`right`/`enter`/`menu`/`volumeup`/`volumedown`/`power`).
    lan_ip: Option<&'static str>,
}

/// Devices lifted from the Mi Home account for this household.
/// DIDs captured from `/opt/xiaomi-bridge` GET /devices on the board.
const CURATED: &[Curated] = &[
    // 米家智能插座3 — plain boolean switch.
    Curated {
        did: "781037707",
        name: "米家插座",
        ty: "plug",
        power: Some(Power::BoolProp { siid: 2, piid: 1 }),
        value: None,
        value_range: (0, 100),
        unit: "",
        supports_soft_mute: false,
        lan_ip: None,
    },
    // 小爱音箱 Play 增强版 — piid=2 is on/off bool, piid=1 is volume 0-100.
    Curated {
        did: "543514677",
        name: "小爱音箱",
        ty: "speaker",
        power: Some(Power::BoolProp { siid: 2, piid: 2 }),
        value: Some((2, 1)),
        value_range: (0, 100),
        unit: "",
        supports_soft_mute: true,
        lan_ip: None,
    },
    // 小米电视 S55 Mini LED.
    Curated {
        did: "803471708",
        name: "小米电视",
        ty: "tv",
        power: Some(Power::IntAction {
            read_siid: 2,
            read_piid: 1,
            action_siid: 2,
            off_aiid: 1,
            on_aiid: None, // aiid 2/3/4 probed -> -704040005; no power-on API
        }),
        value: Some((4, 1)),
        value_range: (0, 100),
        unit: "",
        supports_soft_mute: true,
        lan_ip: Some("192.168.6.245"), // xiaomi.tv.mih1 HTTP control plane
    },
    // REDMI G Pro 27U — `ty: "tv"` so the card uses the TV icon and the
    // detail dialog exposes the 遥控器 button; spec family identical.
    Curated {
        did: "903459707",
        name: "REDMI 显示器",
        ty: "tv",
        power: Some(Power::IntAction {
            read_siid: 2,
            read_piid: 1,
            action_siid: 2,
            off_aiid: 1,
            on_aiid: None,
        }),
        value: Some((4, 1)),
        value_range: (0, 100),
        unit: "",
        supports_soft_mute: true,
        // TODO: fill in once the monitor's LAN IP is probed while on.
        lan_ip: None,
    },
];

#[derive(Debug, Clone, Default)]
pub struct LiveState {
    pub on: Option<bool>,
    pub value: Option<f64>,
    pub online: bool,
    /// Last non-zero volume — set when user soft-mutes, restored on unmute.
    pub saved_volume: Option<i64>,
}

#[derive(Clone)]
pub struct XiaomiBridge {
    base: Arc<str>,
    http: Client,
    live: Arc<Mutex<Vec<LiveState>>>,
}

impl XiaomiBridge {
    pub fn new(base: &str) -> Self {
        Self {
            base: Arc::from(base),
            http: Client::builder()
                .timeout(Duration::from_secs(8))
                .build()
                .expect("reqwest client"),
            live: Arc::new(Mutex::new(vec![LiveState::default(); CURATED.len()])),
        }
    }

    /// True if `did` is a "display" device (TV/monitor) — these use
    /// `Power::IntAction` and the tap-card UX opens the remote dialog
    /// rather than attempting a power toggle (which for IntAction on
    /// Xiaomi TVs only does off-direction and is easy to trigger by
    /// accident).
    pub fn is_display(did: &str) -> bool {
        CURATED
            .iter()
            .any(|c| c.did == did && matches!(c.power, Some(Power::IntAction { .. })))
    }

    pub async fn poll_loop(self) {
        // Interleave prop polls (fast, every POLL_INTERVAL) with
        // online-status refreshes (slower, every ONLINE_REFRESH).
        // Bridge's /devices cache is 5 minutes; we want a faster
        // client-side read so offline→online transitions reflect
        // within ~30s.
        let mut ticks_since_online_refresh = u32::MAX;
        // Bridge-down damping: the bridge (127.0.0.1:8088) simply isn't
        // deployed on every board — without this the loop wrote a WARN every
        // 10 s forever (thousands of log lines a day). Warn once on the
        // down-edge, poll at 1/6 speed while down, recover silently.
        let mut consecutive_fail: u32 = 0;
        loop {
            match self.tick().await {
                Ok(()) => {
                    if consecutive_fail > 0 {
                        tracing::info!("xiaomi bridge back online");
                    }
                    consecutive_fail = 0;
                }
                Err(e) => {
                    if consecutive_fail == 0 {
                        tracing::warn!("xiaomi poll: {} (bridge down? backing off to 60s, muting)", e);
                    }
                    consecutive_fail = consecutive_fail.saturating_add(1);
                }
            }
            if ticks_since_online_refresh >= 3 {
                if let Err(e) = self.refresh_online_status().await {
                    if consecutive_fail <= 1 {
                        tracing::warn!("xiaomi /devices refresh: {}", e);
                    }
                }
                ticks_since_online_refresh = 0;
            } else {
                ticks_since_online_refresh += 1;
            }
            let interval = if consecutive_fail > 0 {
                Duration::from_secs(60)
            } else {
                POLL_INTERVAL
            };
            tokio::time::sleep(interval).await;
        }
    }

    async fn refresh_online_status(&self) -> anyhow::Result<()> {
        let resp = self
            .http
            .get(format!("{}/devices", self.base))
            .send()
            .await?
            .error_for_status()?
            .json::<Value>()
            .await?;
        let devs = resp
            .get("devices")
            .and_then(|v| v.as_array())
            .ok_or_else(|| anyhow!("no devices array"))?;
        let mut live = self.live.lock().await;
        for (idx, c) in CURATED.iter().enumerate() {
            if let Some(d) = devs
                .iter()
                .find(|d| d.get("did").and_then(|v| v.as_str()) == Some(c.did))
            {
                let online = d
                    .get("isOnline")
                    .and_then(|v| v.as_bool())
                    .unwrap_or(false);
                live[idx].online = online;
            }
        }
        Ok(())
    }

    async fn tick(&self) -> anyhow::Result<()> {
        let mut params: Vec<Value> = Vec::new();
        for c in CURATED {
            if let Some(power) = c.power {
                let (s, p) = match power {
                    Power::BoolProp { siid, piid } => (siid, piid),
                    Power::IntAction {
                        read_siid,
                        read_piid,
                        ..
                    } => (read_siid, read_piid),
                };
                params.push(json!({"did": c.did, "siid": s, "piid": p}));
            }
            if let Some((s, p)) = c.value {
                params.push(json!({"did": c.did, "siid": s, "piid": p}));
            }
        }
        if params.is_empty() {
            return Ok(());
        }

        let resp = self
            .http
            .post(format!("{}/prop/get", self.base))
            .json(&json!({"params": params}))
            .send()
            .await
            .context("POST /prop/get")?
            .error_for_status()?
            .json::<Value>()
            .await?;

        let result = resp
            .get("result")
            .and_then(|v| v.as_array())
            .ok_or_else(|| anyhow!("/prop/get no result: {}", resp))?;

        let mut live = self.live.lock().await;
        for (idx, c) in CURATED.iter().enumerate() {
            let st = &mut live[idx];
            st.online = false;
            if let Some(power) = c.power {
                let (s, p) = match power {
                    Power::BoolProp { siid, piid } => (siid, piid),
                    Power::IntAction {
                        read_siid,
                        read_piid,
                        ..
                    } => (read_siid, read_piid),
                };
                if let Some(v) = lookup(result, c.did, s, p) {
                    st.on = v
                        .as_bool()
                        .or_else(|| v.as_i64().map(|i| i != 0))
                        .or_else(|| v.as_u64().map(|i| i != 0));
                    st.online = true;
                }
            }
            if let Some((s, p)) = c.value {
                if let Some(v) = lookup(result, c.did, s, p) {
                    st.value = v.as_f64();
                    st.online = true;
                }
            }
        }
        Ok(())
    }

    pub async fn toggle(&self, did: &str) -> anyhow::Result<()> {
        let idx = CURATED
            .iter()
            .position(|c| c.did == did)
            .ok_or_else(|| anyhow!("unknown xiaomi did {}", did))?;
        let c = &CURATED[idx];
        let power = c
            .power
            .ok_or_else(|| anyhow!("xiaomi {} has no power control", did))?;
        let current = self.live.lock().await[idx].on.unwrap_or(false);
        let next = !current;

        match power {
            Power::BoolProp { siid, piid } => {
                let resp = self
                    .http
                    .post(format!("{}/prop/set", self.base))
                    .json(&json!({
                        "params": [{
                            "did": did, "siid": siid, "piid": piid, "value": next
                        }]
                    }))
                    .send()
                    .await?
                    .error_for_status()?
                    .json::<Value>()
                    .await?;
                tracing::info!("xiaomi prop/set {} -> {} resp={}", did, next, resp);
            }
            Power::IntAction {
                action_siid,
                off_aiid,
                on_aiid,
                ..
            } => {
                let aiid = match (next, on_aiid) {
                    (true, Some(a)) => a,
                    (true, None) => {
                        tracing::info!(
                            "xiaomi {} has no remote power-on — device must be powered on physically",
                            did
                        );
                        return Ok(());
                    }
                    (false, _) => off_aiid,
                };
                let resp = self
                    .http
                    .post(format!("{}/action", self.base))
                    .json(&json!({
                        "params": {
                            "did": did,
                            "siid": action_siid,
                            "aiid": aiid,
                            "in": []
                        }
                    }))
                    .send()
                    .await?
                    .error_for_status()?
                    .json::<Value>()
                    .await?;
                tracing::info!(
                    "xiaomi /action {} siid={} aiid={} -> resp={}",
                    did,
                    action_siid,
                    aiid,
                    resp
                );
            }
        }

        // Optimistic UI so user sees feedback before next 10s poll.
        self.live.lock().await[idx].on = Some(next);
        Ok(())
    }

    /// Dispatch a TV-remote key (as sent by `TvRemoteDialog`) to the
    /// cloud. Only keys with MIoT spec mappings are honored; the rest
    /// log an info line and no-op. For `key_power` we only honor the
    /// off direction since xiaomi.tv.mih1/rmonh1 don't expose an
    /// `turn-on` action.
    pub async fn remote_key(&self, did: &str, key: &str) -> anyhow::Result<()> {
        let idx = CURATED
            .iter()
            .position(|c| c.did == did)
            .ok_or_else(|| anyhow!("unknown xiaomi did {}", did))?;
        let c = &CURATED[idx];

        // LAN keys that route straight to the TV HTTP control plane
        // (port 6095). Needed because Xiaomi TV MIoT spec doesn't
        // expose D-pad / home / back / menu — only Mi Home's LAN API
        // does. Confirmed working on xiaomi.tv.mih1.
        let lan_map: &[(&str, &str)] = &[
            ("key_up", "up"),
            ("key_down", "down"),
            ("key_left", "left"),
            ("key_right", "right"),
            ("key_ok", "enter"),
            ("key_home", "home"),
            ("key_back", "back"),
            ("key_menu", "menu"),
        ];

        match key {
            "key_vol_up" => self.adjust_value(idx, 5).await?,
            "key_vol_down" => self.adjust_value(idx, -5).await?,
            "key_mute" => self.toggle_mute_idx(idx).await?,
            "key_power" => {
                // Prefer LAN `power` key — it's a toggle that works for
                // both on→off and (potentially) off→on (wakes LCD from
                // standby while Android remains alive). Cloud MIoT only
                // exposes an off action (on_aiid=None on xiaomi.tv.mih1).
                let lan_ok = if c.lan_ip.is_some() {
                    self.tv_lan_key(idx, "power").await.is_ok()
                } else {
                    false
                };
                if lan_ok {
                    let mut live = self.live.lock().await;
                    let cur = live[idx].on.unwrap_or(false);
                    live[idx].on = Some(!cur);
                } else if self.live.lock().await[idx].on.unwrap_or(false) {
                    // LAN unreachable but we still have a cloud-alive
                    // path to turn off while TV is on.
                    self.toggle(did).await?;
                } else {
                    tracing::info!("xiaomi {}: power key while off + LAN down", did);
                }
            }
            _ => {
                if let Some((_, lan_key)) =
                    lan_map.iter().find(|(k, _)| *k == key)
                {
                    self.tv_lan_key(idx, lan_key).await?;
                } else {
                    tracing::info!(
                        "xiaomi {} ({}): remote key {} not mapped",
                        did,
                        c.name,
                        key
                    );
                }
            }
        }
        Ok(())
    }

    async fn tv_lan_key(&self, idx: usize, key: &str) -> anyhow::Result<()> {
        let c = &CURATED[idx];
        let ip = c
            .lan_ip
            .ok_or_else(|| anyhow!("{} has no lan_ip configured", c.name))?;
        // Xiaomi TV port 6095 accepts unauthenticated `keyevent` on the
        // same L2/L3 network. Ultra fast — typical response <5 ms.
        let url = format!(
            "http://{}:6095/controller?action=keyevent&keycode={}",
            ip, key
        );
        let t0 = std::time::Instant::now();
        let resp = self
            .http
            .get(&url)
            .timeout(Duration::from_secs(2))
            .send()
            .await?
            .error_for_status()?;
        tracing::info!(
            "xiaomi {} LAN key {} -> status={} in {:?}",
            c.did,
            key,
            resp.status(),
            t0.elapsed()
        );
        Ok(())
    }

    /// Absolute volume / brightness / etc. set — used by the slider in
    /// `DeviceDetailDialog` for devices that expose a 0..max value
    /// (speakers, tomorrow: lights). LAN path preferred when
    /// configured; otherwise MIoT cloud prop/set.
    pub async fn set_value(&self, did: &str, target: i64) -> anyhow::Result<()> {
        let idx = CURATED
            .iter()
            .position(|c| c.did == did)
            .ok_or_else(|| anyhow!("unknown xiaomi did {}", did))?;
        let current = self.live.lock().await[idx].value.unwrap_or(0.0) as i64;
        let delta = target - current;
        if delta == 0 {
            return Ok(());
        }
        self.adjust_value(idx, delta).await
    }

    async fn adjust_value(&self, idx: usize, delta: i64) -> anyhow::Result<()> {
        let c = &CURATED[idx];
        let (min, max) = c.value_range;
        let current = self.live.lock().await[idx].value.unwrap_or(0.0) as i64;
        let next = (current + delta).clamp(min, max);
        if next == current {
            return Ok(());
        }

        // Prefer LAN keyevent when available — Xiaomi TVs' miio cloud
        // channel often goes to sleep after the user navigates to
        // launcher (observed: cloud prop/set returns -704042011
        // "device unreachable" while LAN HTTP keeps responding). Each
        // `volumeup` / `volumedown` on the TV increments volume by 1,
        // so we press repeatedly to match `delta`.
        if c.lan_ip.is_some() {
            let key = if delta > 0 { "volumeup" } else { "volumedown" };
            // Each keyevent steps the TV by 1; cap at 50 to bound the
            // worst-case unmute restore (current→saved) to ~1 sec.
            let presses = (delta.abs() as usize).min(50);
            for i in 0..presses {
                if let Err(e) = self.tv_lan_key(idx, key).await {
                    tracing::warn!("LAN {} press failed: {}", key, e);
                    break;
                }
                if i + 1 < presses {
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
            }
            tracing::info!(
                "xiaomi {} vol LAN {}x{} -> {} (optimistic cache)",
                c.did,
                key,
                presses,
                next
            );
            self.live.lock().await[idx].value = Some(next as f64);
            return Ok(());
        }

        // LAN not configured (e.g. speaker): use MIoT cloud set.
        let (siid, piid) = c
            .value
            .ok_or_else(|| anyhow!("{} has no value property", c.name))?;
        let resp = self
            .http
            .post(format!("{}/prop/set", self.base))
            .json(&json!({
                "params": [{
                    "did": c.did, "siid": siid, "piid": piid, "value": next
                }]
            }))
            .send()
            .await?
            .error_for_status()?
            .json::<Value>()
            .await?;
        tracing::info!("xiaomi {} value {} -> {} resp={}", c.did, current, next, resp);
        self.live.lock().await[idx].value = Some(next as f64);
        Ok(())
    }

    /// Soft mute: toggle volume between 0 and the last non-zero value.
    /// Reuses `adjust_value` so devices with `lan_ip` get the LAN
    /// keyevent path (works even when the TV's miio cloud service is
    /// suspended; our only reliable route in that state).
    async fn toggle_mute_idx(&self, idx: usize) -> anyhow::Result<()> {
        let c = &CURATED[idx];
        if !c.supports_soft_mute {
            tracing::info!("{} has no soft-mute support", c.name);
            return Ok(());
        }
        let (current_vol, saved) = {
            let live = self.live.lock().await;
            (
                live[idx].value.unwrap_or(0.0) as i64,
                live[idx].saved_volume,
            )
        };
        let (target, save) = if current_vol > 0 {
            (0, Some(current_vol))
        } else {
            (saved.unwrap_or(15), None)
        };
        let delta = target - current_vol;
        self.adjust_value(idx, delta).await?;
        if save.is_some() {
            self.live.lock().await[idx].saved_volume = save;
        }
        tracing::info!(
            "xiaomi {} soft-mute: {} -> {} (saved={:?})",
            c.did,
            current_vol,
            target,
            save
        );
        Ok(())
    }

    pub async fn room_snapshot(&self) -> Option<Room> {
        let live = self.live.lock().await;
        let devices: Vec<Device> = CURATED
            .iter()
            .enumerate()
            .map(|(i, c)| {
                let st = &live[i];
                let is_on = st.on.unwrap_or(false);
                let value = st.value.unwrap_or(0.0);
                // Label priority: offline > TV-off > value number.
                // Offline overrides on-state since the device isn't
                // reachable by any path (Mi Home itself hides such
                // cards as "离线").
                let value_label = if !st.online {
                    Some("离线".to_string())
                } else if c.ty == "tv" && !is_on {
                    Some("已关机".to_string())
                } else {
                    st.value.map(|v| format!("{}{}", v as i64, c.unit))
                };
                Device {
                    id: format!("xiaomi:{}", c.did),
                    name: c.name.to_string(),
                    r#type: c.ty.to_string(),
                    on: is_on && st.online,
                    value,
                    unit: c.unit.to_string(),
                    value_label,
                }
            })
            .collect();
        if devices.is_empty() {
            return None;
        }
        Some(Room {
            id: "room_xiaomi".to_string(),
            name: "米家".to_string(),
            devices,
        })
    }
}

fn lookup(result: &[Value], did: &str, siid: u32, piid: u32) -> Option<Value> {
    for r in result {
        let d = r.get("did").and_then(|v| v.as_str())?;
        let s = r.get("siid").and_then(|v| v.as_u64())?;
        let p = r.get("piid").and_then(|v| v.as_u64())?;
        let code = r.get("code").and_then(|v| v.as_i64()).unwrap_or(-1);
        if d == did && s as u32 == siid && p as u32 == piid && code == 0 {
            return r.get("value").cloned();
        }
    }
    None
}
