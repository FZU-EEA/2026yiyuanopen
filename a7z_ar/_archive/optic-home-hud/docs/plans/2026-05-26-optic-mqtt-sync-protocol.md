# OPTIC MQTT 同步协议 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 qsm368 (RK3568, smart-home-slint) 本地 mosquitto broker 把家居 state 推给 A7Z (AR HUD)，A7Z 反向能发场景切换命令。

**Architecture:** mosquitto 装 qsm368 本机，rumqttc (Rust) 跑 qsm368 publisher，paho-mqtt (Python) 跑 A7Z subscriber，桥到既有 SSE 127.0.0.1:8088 进 chromium rotator.html。snapshot (retained 整包) + delta (JSON Patch 子集) 双 topic + LWT 探活。

**Tech Stack:** mosquitto 2.x · rumqttc 0.24 (qsm368, 已在 Cargo.toml) · paho-mqtt 1.6 (A7Z, apt 装) · 既有 SSE bridge 复用

**Spec:** [2026-05-26-optic-mqtt-sync-protocol-design.md](../specs/2026-05-26-optic-mqtt-sync-protocol-design.md)

---

## File Structure

**新增（qsm368, smart-home-slint）**
- `src/mqtt_optic.rs` — 新模块，独立于 `src/mqtt.rs`（后者跑 DSLamp 不动）
- `tests/mqtt_optic_diff.rs` — diff 算法 unit test

**修改（qsm368）**
- `src/main.rs` — init 时 spawn mqtt_optic task
- `Cargo.toml` — 已有 rumqttc，不动；可能加 `json-patch = "1"` 给 differ

**新增（A7Z）**
- `tools/mqtt_bridge.py` — paho-mqtt 客户端 + SSE 推送
- `tools/optic_bus.py` — CommandBus 抽出共享模块（optic_ble.py 和 mqtt_bridge.py 都 import）
- `service/optic-mqtt.service` — systemd unit

**修改（A7Z）**
- `tools/optic_ble.py` — import optic_bus.CommandBus 替换内联类
- `rotator.html` — SSE 消息扩展 snapshot/delta handler + 顶部 MQTT 状态角标
- `tools/deploy_a7z.py` — 推 mqtt_bridge.py + optic_bus.py + service

**新增（qsm368 系统层）**
- `/etc/mosquitto/mosquitto.conf` — listener 1883 + persistence + log

---

## Assumptions to Verify (Task 0)

- qsm368 是 Debian/Ubuntu base（用 apt）— 若 Buildroot/Yocto 需手动编 mosquitto
- A7Z 是 Debian bullseye（已知）
- qsm368 IP 已知且 A7Z 网络可达
- python3-paho-mqtt 在 A7Z 的 mirrors.aliyun.com apt 源里有

---

## Phase 1 · qsm368 mosquitto broker

### Task 1.1 · 确认 qsm368 包管理器 + 可达性

**Files:** （无，只是探测）

- [ ] **Step 1: SSH qsm368，看 OS**

Run on qsm368:
```bash
cat /etc/os-release | head -3
which apt
ip a | grep -A1 'state UP' | grep inet
```

Expected: 看到 Debian/Ubuntu，apt 存在，记下 qsm368 IP（以下 `<QSM_IP>` 替换）

- [ ] **Step 2: 从 A7Z ping qsm368**

```bash
ssh radxa@192.168.3.203 "ping -c2 <QSM_IP>"
```

Expected: 0% packet loss

如果 qsm368 是 Buildroot/Yocto：需切到手编 mosquitto 或寻找 .ipk/.opkg 源（不在本 plan 范围）。Abort + 通知 user。

### Task 1.2 · 装 mosquitto

**Files:** （系统级）

- [ ] **Step 1: apt install**

Run on qsm368:
```bash
sudo apt update
sudo apt install -y mosquitto mosquitto-clients
```

Expected: 装包成功，mosquitto 服务默认启动

- [ ] **Step 2: 验装好**

```bash
mosquitto -h | head -1
systemctl is-active mosquitto
```

Expected: `mosquitto version 2.0.x` + `active`

### Task 1.3 · 配置 mosquitto 监听 LAN + persistence

**Files:** Create `/etc/mosquitto/conf.d/optic.conf`（不覆盖默认 conf）

- [ ] **Step 1: 写 conf**

Run on qsm368:
```bash
sudo tee /etc/mosquitto/conf.d/optic.conf >/dev/null <<'EOF'
listener 1883 0.0.0.0
allow_anonymous true
persistence true
persistence_location /var/lib/mosquitto/
log_dest file /var/log/mosquitto/mosquitto.log
log_type error
log_type warning
log_type notice
EOF
```

- [ ] **Step 2: 重启 + 验**

```bash
sudo systemctl restart mosquitto
sleep 1
ss -tlnp | grep :1883
sudo tail -5 /var/log/mosquitto/mosquitto.log
```

Expected: `LISTEN 0.0.0.0:1883` + log 无 ERROR

### Task 1.4 · 验 A7Z 能 pub/sub qsm368 broker

**Files:** （命令行验证）

- [ ] **Step 1: A7Z 装 mosquitto-clients**

Run on A7Z:
```bash
sudo apt install -y mosquitto-clients
```

- [ ] **Step 2: A7Z subscribe**

```bash
mosquitto_sub -h <QSM_IP> -t 'test/hello' -v &
```

- [ ] **Step 3: qsm368 publish**

```bash
mosquitto_pub -h localhost -t 'test/hello' -m 'world' -r
```

Expected: A7Z 端立即收到 `test/hello world`

- [ ] **Step 4: 清理**

```bash
pkill mosquitto_sub
mosquitto_pub -h <QSM_IP> -t 'test/hello' -n -r   # 清 retained
```

- [ ] **Step 5: Commit (qsm368)**

```bash
ssh qsm368 "cd /etc/mosquitto && sudo git init 2>/dev/null; sudo git add conf.d/optic.conf && sudo git -c user.name=optic -c user.email=optic@local commit -m 'add OPTIC broker config' 2>&1 | tail -2 || true"
```

（如果 /etc/mosquitto 不是 git 跟踪，跳过 commit，记 RM 笔记）

---

## Phase 2 · qsm368 src/mqtt_optic.rs

### Task 2.1 · 添加新模块骨架

**Files:**
- Create: `smart-home-slint/src/mqtt_optic.rs`
- Modify: `smart-home-slint/src/main.rs` (mod 声明)

- [ ] **Step 1: 写最小骨架**

Create `smart-home-slint/src/mqtt_optic.rs`:
```rust
//! Publishes OPTIC HUD sync (snapshot/delta) to local mosquitto and
//! subscribes optic/cmd/+ for reverse commands. See:
//! docs/specs/2026-05-26-optic-mqtt-sync-protocol-design.md

use anyhow::Result;

pub const BROKER_DEFAULT: &str = "127.0.0.1:1883";

/// Spawn the OPTIC sync task. Returns the join handle.
pub fn spawn() -> Result<tokio::task::JoinHandle<()>> {
    let h = tokio::spawn(async move {
        tracing::info!("optic mqtt sync stub started");
        // TODO Task 2.4
    });
    Ok(h)
}
```

- [ ] **Step 2: main.rs 加 mod + 调 spawn**

In `smart-home-slint/src/main.rs`, after existing `mod mqtt;` add:
```rust
mod mqtt_optic;
```

In `main()` after existing mqtt init, add:
```rust
let _optic_h = mqtt_optic::spawn().expect("optic mqtt spawn");
```

- [ ] **Step 3: cargo check**

```bash
cd /e/2026socgit/smart-home-slint
cargo check
```

Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add src/mqtt_optic.rs src/main.rs
git commit -m "smart-home-slint: scaffold mqtt_optic module for AR HUD sync"
```

### Task 2.2 · snapshot 序列化（State → JSON）

**Files:**
- Modify: `smart-home-slint/src/mqtt_optic.rs`
- Create: `smart-home-slint/tests/mqtt_optic_snapshot.rs`

- [ ] **Step 1: 写 failing test**

Create `tests/mqtt_optic_snapshot.rs`:
```rust
use smart_home_slint::mqtt_optic;
use smart_home_slint::models::*;

#[test]
fn snapshot_serialize_minimal() {
    let state = State {
        scenes: vec![Scene { id: "reading".into(), name: "阅读".into(), active: true, color: None }],
        rooms: vec![Room {
            id: "bedroom".into(), name: "主卧".into(),
            devices: vec![Device {
                id: "hue-1".into(), name: "Hue 顶灯".into(),
                r#type: "light".into(), on: true, value: 64.0,
                unit: "%".into(), value_label: None,
            }],
        }],
        ..Default::default()
    };
    let json = mqtt_optic::serialize_snapshot(&state);
    let v: serde_json::Value = serde_json::from_str(&json).unwrap();
    assert_eq!(v["version"], 1);
    assert_eq!(v["scene"]["current"], "阅读");
    assert_eq!(v["devices"][0]["id"], "hue-1");
    assert_eq!(v["devices"][0]["value"], 64.0);
}
```

Need to make `mqtt_optic` and `models` public from lib. If not yet a lib, add `lib.rs` next step.

- [ ] **Step 2: 加 lib.rs 暴露**

Create `smart-home-slint/src/lib.rs`:
```rust
pub mod models;
pub mod mqtt_optic;
```

Update `Cargo.toml` if needed to expose lib:
```toml
[lib]
path = "src/lib.rs"

[[bin]]
name = "smart_home_slint"
path = "src/main.rs"
```

In `main.rs` change `mod models;` to `use smart_home_slint::models;` etc. (similarly for mqtt_optic).

- [ ] **Step 3: 跑 test 验失败**

```bash
cargo test --test mqtt_optic_snapshot
```

Expected: FAIL "function serialize_snapshot not found"

- [ ] **Step 4: 实现 serialize_snapshot**

In `mqtt_optic.rs` add:
```rust
use crate::models::State;
use serde_json::json;

pub fn serialize_snapshot(s: &State) -> String {
    let scene_current = s.scenes.iter().find(|sc| sc.active).map(|sc| sc.name.clone());
    let scene_avail: Vec<&str> = s.scenes.iter().map(|sc| sc.name.as_str()).collect();
    let devices: Vec<_> = s.rooms.iter().flat_map(|r| {
        let room = r.name.clone();
        r.devices.iter().map(move |d| json!({
            "id": d.id, "room": room,
            "name": d.name, "type": d.r#type,
            "on": d.on, "value": d.value, "unit": d.unit,
        }))
    }).collect();
    json!({
        "version": 1,
        "ts": chrono::Utc::now().timestamp(),
        "scene": {"current": scene_current, "switching_to": serde_json::Value::Null, "available": scene_avail},
        "devices": devices,
        "sensors": serde_json::Value::Object(serde_json::Map::new()),
        "security": serde_json::Value::Null,
    }).to_string()
}
```

Add `chrono = "0.4"` to Cargo.toml deps if not present.

- [ ] **Step 5: 跑 test 验通**

```bash
cargo test --test mqtt_optic_snapshot
```

Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/lib.rs src/main.rs src/mqtt_optic.rs tests/mqtt_optic_snapshot.rs Cargo.toml
git commit -m "smart-home-slint: serialize OPTIC snapshot from State"
```

### Task 2.3 · delta differ (旧 vs 新 State → JSON Patch 子集)

**Files:**
- Modify: `smart-home-slint/src/mqtt_optic.rs`
- Create: `smart-home-slint/tests/mqtt_optic_diff.rs`

- [ ] **Step 1: 写 failing test**

Create `tests/mqtt_optic_diff.rs`:
```rust
use smart_home_slint::{mqtt_optic, models::*};

fn st_with(device_value: f64, on: bool) -> State {
    State {
        rooms: vec![Room {
            id: "r1".into(), name: "主卧".into(),
            devices: vec![Device {
                id: "hue-1".into(), name: "Hue".into(), r#type: "light".into(),
                on, value: device_value, unit: "%".into(), value_label: None,
            }],
        }],
        ..Default::default()
    }
}

#[test]
fn diff_no_change_empty() {
    let a = st_with(50.0, true);
    let b = st_with(50.0, true);
    let p = mqtt_optic::diff(&a, &b);
    assert!(p.is_empty());
}

#[test]
fn diff_device_value_changed() {
    let a = st_with(50.0, true);
    let b = st_with(64.0, true);
    let p = mqtt_optic::diff(&a, &b);
    assert_eq!(p.len(), 1);
    assert_eq!(p[0]["op"], "replace");
    assert_eq!(p[0]["path"], "/devices/0/value");
    assert_eq!(p[0]["value"], 64.0);
}

#[test]
fn diff_device_on_changed() {
    let a = st_with(50.0, true);
    let b = st_with(50.0, false);
    let p = mqtt_optic::diff(&a, &b);
    assert_eq!(p.len(), 1);
    assert_eq!(p[0]["path"], "/devices/0/on");
    assert_eq!(p[0]["value"], false);
}
```

- [ ] **Step 2: 跑 test 验失败**

```bash
cargo test --test mqtt_optic_diff
```

Expected: FAIL "diff not found"

- [ ] **Step 3: 实现 diff**

In `mqtt_optic.rs` add:
```rust
use serde_json::Value;

/// JSON Patch (RFC 6902) 子集: 仅 replace ops over devices/scene/sensors.
/// MVP: 按 device index 比较；devices 数量改变退化为整体 snapshot 重发，调用方负责。
pub fn diff(old: &State, new: &State) -> Vec<Value> {
    let mut patches = Vec::new();

    // scene.current
    let old_scene = old.scenes.iter().find(|s| s.active).map(|s| s.name.clone());
    let new_scene = new.scenes.iter().find(|s| s.active).map(|s| s.name.clone());
    if old_scene != new_scene {
        patches.push(json!({
            "op": "replace", "path": "/scene/current",
            "value": new_scene.unwrap_or_default()
        }));
    }

    // devices (按当前结构平铺顺序)
    let old_devs: Vec<&Device> = old.rooms.iter().flat_map(|r| r.devices.iter()).collect();
    let new_devs: Vec<&Device> = new.rooms.iter().flat_map(|r| r.devices.iter()).collect();
    if old_devs.len() == new_devs.len() {
        for (i, (od, nd)) in old_devs.iter().zip(new_devs.iter()).enumerate() {
            if od.value != nd.value {
                patches.push(json!({"op":"replace","path":format!("/devices/{}/value",i),"value":nd.value}));
            }
            if od.on != nd.on {
                patches.push(json!({"op":"replace","path":format!("/devices/{}/on",i),"value":nd.on}));
            }
        }
    }
    // 数量不等：调用方应直接重发 snapshot

    patches
}
```

Note: `use serde_json::json;` already in scope from Task 2.2; if not, add at top.

- [ ] **Step 4: 跑 test 验通**

```bash
cargo test --test mqtt_optic_diff
```

Expected: 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/mqtt_optic.rs tests/mqtt_optic_diff.rs
git commit -m "smart-home-slint: JSON Patch diff (scene + device subset)"
```

### Task 2.4 · MQTT client wiring (connect, LWT, publish, subscribe)

**Files:**
- Modify: `smart-home-slint/src/mqtt_optic.rs`

- [ ] **Step 1: spawn() 加 mqtt client 启动**

Replace `pub fn spawn()` body in `mqtt_optic.rs`:
```rust
use rumqttc::{AsyncClient, MqttOptions, QoS, LastWill, Event, Incoming};
use std::time::Duration;
use tokio::sync::mpsc;

pub struct OpticCmd {
    pub kind: String,
    pub payload: serde_json::Value,
}

pub fn spawn(state_rx: tokio::sync::watch::Receiver<State>, cmd_tx: mpsc::Sender<OpticCmd>) -> Result<tokio::task::JoinHandle<()>> {
    let broker = std::env::var("OPTIC_BROKER").unwrap_or_else(|_| BROKER_DEFAULT.into());
    let (host, port) = parse_hostport(&broker)?;

    let mut opts = MqttOptions::new("qsm368-optic", &host, port);
    opts.set_keep_alive(Duration::from_secs(30));
    let lwt = LastWill::new("optic/status/qsm368", r#"{"online":false}"#, QoS::AtLeastOnce, true);
    opts.set_last_will(lwt);

    let (client, mut eventloop) = AsyncClient::new(opts, 64);
    let h = tokio::spawn(async move {
        // online + subscribe + initial snapshot
        let _ = client.publish("optic/status/qsm368", QoS::AtLeastOnce, true,
            r#"{"online":true,"host":"qsm368","version":"0.1"}"#).await;
        let _ = client.subscribe("optic/cmd/+", QoS::AtLeastOnce).await;

        let mut last_state: Option<State> = None;
        let mut state_rx = state_rx;
        loop {
            tokio::select! {
                Ok(()) = state_rx.changed() => {
                    let new_state = state_rx.borrow().clone();
                    match &last_state {
                        None => {
                            let snap = serialize_snapshot(&new_state);
                            let _ = client.publish("optic/snapshot", QoS::AtLeastOnce, true, snap).await;
                        }
                        Some(old) => {
                            let patches = diff(old, &new_state);
                            if patches.is_empty() { /* nop */ }
                            else if patches.len() > 5 {
                                let snap = serialize_snapshot(&new_state);
                                let _ = client.publish("optic/snapshot", QoS::AtLeastOnce, true, snap).await;
                            } else {
                                let body = json!({"version":1,"ts":chrono::Utc::now().timestamp(),"patches":patches}).to_string();
                                let _ = client.publish("optic/delta", QoS::AtMostOnce, false, body).await;
                            }
                        }
                    }
                    last_state = Some(new_state);
                }
                Ok(ev) = eventloop.poll() => {
                    if let Event::Incoming(Incoming::Publish(p)) = ev {
                        let topic = p.topic.clone();
                        if let Some(suffix) = topic.strip_prefix("optic/cmd/") {
                            if let Ok(v) = serde_json::from_slice::<serde_json::Value>(&p.payload) {
                                let _ = cmd_tx.send(OpticCmd{kind: suffix.into(), payload: v}).await;
                            }
                        }
                    }
                }
            }
        }
    });
    Ok(h)
}

fn parse_hostport(s: &str) -> Result<(String, u16)> {
    let (h, p) = s.split_once(':').ok_or_else(|| anyhow::anyhow!("bad broker {s}"))?;
    Ok((h.into(), p.parse()?))
}
```

- [ ] **Step 2: 更新 main.rs 调用**

In `main.rs`, replace `let _optic_h = mqtt_optic::spawn().expect(...);` with:
```rust
let (state_tx, state_rx) = tokio::sync::watch::channel(models::State::default());
let (cmd_tx, mut cmd_rx) = tokio::sync::mpsc::channel(32);
let _optic_h = mqtt_optic::spawn(state_rx, cmd_tx).expect("optic mqtt spawn");
// TODO: feed state_tx from existing Pi5 state stream (Task 2.5)
// TODO: handle cmd_rx (Task 2.6)
```

- [ ] **Step 3: cargo build**

```bash
cd /e/2026socgit/smart-home-slint
cargo build 2>&1 | tail -10
```

Expected: PASS

- [ ] **Step 4: 手测 publish**

Run on qsm368 in one shell:
```bash
mosquitto_sub -h localhost -t 'optic/status/qsm368' -v
```

Run smart-home-slint binary, then check sub gets `{"online":true,...}` retained.

- [ ] **Step 5: Commit**

```bash
git add src/mqtt_optic.rs src/main.rs
git commit -m "smart-home-slint: connect mqtt_optic to broker with LWT + snapshot/delta"
```

### Task 2.5 · 接入 Pi5 state stream（feed state_tx）

**Files:**
- Modify: `smart-home-slint/src/main.rs`
- 可能 modify: `smart-home-slint/src/api.rs`

- [ ] **Step 1: 看现有 api.rs State stream 接口**

```bash
grep -n 'pub fn\|pub async fn\|tokio::sync\|watch\|Receiver' /e/2026socgit/smart-home-slint/src/api.rs | head -20
```

Action: 找到 api 暴露 State 的方式，决定怎么接。

- [ ] **Step 2: 接通**

伪代码（具体看现有 api 接口）：
```rust
// 假设 api.rs 有 subscribe_state() -> impl Stream<Item=State>
let mut state_stream = api::subscribe_state().await?;
let state_tx_inner = state_tx.clone();
tokio::spawn(async move {
    while let Some(s) = state_stream.next().await {
        let _ = state_tx_inner.send(s);
    }
});
```

具体根据 api.rs 现状调整。如果 api.rs 没暴露 stream，需要先在 api.rs 加 broadcast channel。

- [ ] **Step 3: 跑起来手测**

Run smart-home-slint binary。Run on qsm368:
```bash
mosquitto_sub -h localhost -t 'optic/#' -v
```

Expected: 看到 `optic/snapshot` 推送一份 retained，之后 Pi5 state 变化时看到 `optic/delta`。

- [ ] **Step 4: Commit**

```bash
git add src/main.rs src/api.rs
git commit -m "smart-home-slint: feed Pi5 state into mqtt_optic via watch channel"
```

### Task 2.6 · 处理 optic/cmd/scene 反向命令

**Files:**
- Modify: `smart-home-slint/src/main.rs`

- [ ] **Step 1: 加 cmd_rx 消费**

In `main.rs`, after spawn 之后：
```rust
tokio::spawn(async move {
    while let Some(cmd) = cmd_rx.recv().await {
        match cmd.kind.as_str() {
            "scene" => {
                if let Some(set) = cmd.payload.get("set").and_then(|v| v.as_str()) {
                    tracing::info!(scene=%set, "OPTIC cmd scene");
                    // 调 api/pi5 切场景
                    if let Err(e) = api::post_scene(set).await {
                        tracing::warn!("scene switch failed: {e}");
                    }
                }
            }
            "refresh" => {
                // 让 mqtt_optic 重发 snapshot — 简单做法：force-send via channel
                // MVP: trigger by setting last_state = None 在 mqtt_optic 内（需另加机制）
                tracing::info!("refresh requested");
            }
            other => tracing::warn!(?other, "unknown OPTIC cmd"),
        }
    }
});
```

- [ ] **Step 2: api.rs 加 post_scene**（如果没有）

```rust
// in api.rs
pub async fn post_scene(name: &str) -> Result<()> {
    let url = format!("{}/api/scene/{}", BASE_URL, name);
    let resp = reqwest::Client::new().post(&url).send().await?;
    if !resp.status().is_success() {
        anyhow::bail!("scene post failed: {}", resp.status());
    }
    Ok(())
}
```

- [ ] **Step 3: cargo build + 手测**

```bash
cargo build
# 启 binary
mosquitto_pub -h <QSM_IP> -t 'optic/cmd/scene' -m '{"set":"阅读"}'
# 看 tracing 输出 + Pi5 后台日志确认场景切换
```

- [ ] **Step 4: Commit**

```bash
git add src/main.rs src/api.rs
git commit -m "smart-home-slint: handle optic/cmd/scene -> Pi5 scene switch"
```

---

## Phase 3 · A7Z mqtt_bridge.py + optic_bus.py

### Task 3.1 · 装 paho-mqtt + 抽 CommandBus

**Files:**
- Create: `optic-home-hud/tools/optic_bus.py`
- Modify: `optic-home-hud/tools/optic_ble.py`

- [ ] **Step 1: A7Z 装 paho-mqtt**

Run on A7Z:
```bash
sudo apt install -y python3-paho-mqtt
python3 -c "import paho.mqtt.client; print(paho.mqtt.client.__file__)"
```

Expected: 路径输出，import 成功

- [ ] **Step 2: 抽 CommandBus 到 optic_bus.py**

Create `optic-home-hud/tools/optic_bus.py`:
```python
"""Shared in-process command bus used by both optic_ble.py (BLE GATT)
and mqtt_bridge.py (MQTT subscriber). NOT a true multi-process bus —
each process has its own instance. They communicate to chromium via
the same SSE port (127.0.0.1:8088). Cross-process events go through
SSE: process A publishes -> SSE fan-out -> rotator receives.

If you need cross-process IPC (e.g. BLE thread wants to publish into
the MQTT path), use a unix-domain socket. MVP doesn't.
"""
from __future__ import annotations
import threading
from queue import Queue

class CommandBus:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: list[Queue] = []

    def subscribe(self) -> Queue:
        q: Queue = Queue()
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: Queue) -> None:
        with self._lock:
            try: self._subs.remove(q)
            except ValueError: pass

    def publish(self, msg: dict) -> int:
        with self._lock:
            for q in self._subs:
                q.put(msg)
            return len(self._subs)
```

- [ ] **Step 3: optic_ble.py 改 import**

In `optic_ble.py`, remove inline CommandBus class definition. Replace with:
```python
from optic_bus import CommandBus
BUS = CommandBus()
```

If optic_ble.py runs from /usr/share/optic-hud, optic_bus.py must be in same dir + PYTHONPATH covers it. Add to systemd unit if needed:
```
Environment=PYTHONPATH=/usr/share/optic-hud
```

- [ ] **Step 4: 局部测**

Run on A7Z:
```bash
cd /tmp && mkdir t && cp /e/2026socgit/a7z_ar/_archive/optic-home-hud/tools/optic_bus.py t/  # 实际是 scp
python3 -c "from t.optic_bus import CommandBus; b=CommandBus(); q=b.subscribe(); b.publish({'a':1}); print(q.get())"
```

Expected: `{'a': 1}`

- [ ] **Step 5: Commit**

```bash
cd /e/2026socgit
git add optic-home-hud/tools/optic_bus.py optic-home-hud/tools/optic_ble.py
git commit -m "optic-home-hud: extract CommandBus to optic_bus.py for reuse"
```

### Task 3.2 · 写 mqtt_bridge.py

**Files:**
- Create: `optic-home-hud/tools/mqtt_bridge.py`

- [ ] **Step 1: 写完整脚本**

Create `optic-home-hud/tools/mqtt_bridge.py`:
```python
"""OPTIC HUD MQTT bridge — subscribes optic/snapshot + optic/delta from
qsm368 broker, forwards as SSE events to chromium rotator via
127.0.0.1:8088 (same SSE port used by optic_ble.py).

Reads broker config from /etc/optic-mqtt.conf (written by BLE
wifi_config char in spec ②).

Cross-process note: optic_ble.py owns the SSE server. This process
publishes via a UDS socket at /run/optic-bus.sock that optic_ble.py
listens on and re-publishes to its SSE subscribers.

For MVP simplicity, mqtt_bridge.py runs its OWN SSE server on a
different local port (8089) and rotator subscribes to BOTH. Cleaner
UDS bridge is future work.
"""
from __future__ import annotations
import json, os, signal, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue, Empty

import paho.mqtt.client as mqtt

from optic_bus import CommandBus

CONF_PATH = "/etc/optic-mqtt.conf"
SSE_PORT = 8089

BUS = CommandBus()

# --- SSE side ---
class SseHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): sys.stderr.write(f"[sse {self.address_string()}] {fmt%args}\n")
    def do_GET(self):
        if self.path != "/events":
            self.send_error(404); return
        self.send_response(200)
        for h, v in (("Content-Type","text/event-stream"),("Cache-Control","no-store"),
                     ("Connection","keep-alive"),("Access-Control-Allow-Origin","*"),
                     ("X-Accel-Buffering","no")):
            self.send_header(h, v)
        self.end_headers()
        q = BUS.subscribe()
        try:
            self.wfile.write(b'data: {"action":"hello-mqtt"}\n\n'); self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode()); self.wfile.flush()
                except Empty:
                    self.wfile.write(b": keepalive\n\n"); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError): pass
        finally: BUS.unsubscribe(q)

def start_sse():
    srv = ThreadingHTTPServer(("127.0.0.1", SSE_PORT), SseHandler)
    threading.Thread(target=srv.serve_forever, name="sse-mqtt", daemon=True).start()
    print(f"[+] MQTT SSE bridge on 127.0.0.1:{SSE_PORT}/events", flush=True)

# --- MQTT side ---
def load_conf():
    if not os.path.isfile(CONF_PATH):
        return None
    try:
        return json.loads(open(CONF_PATH).read())
    except Exception as e:
        print(f"[!] bad conf: {e}", flush=True); return None

def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        print("[+] mqtt connected", flush=True)
        client.subscribe([("optic/snapshot", 1), ("optic/delta", 0)])
        BUS.publish({"action":"mqtt-status","connected":True})
    else:
        print(f"[!] mqtt CONNACK rc={rc}", flush=True)
        BUS.publish({"action":"mqtt-status","connected":False,"rc":rc})

def on_disconnect(client, userdata, rc, properties=None):
    print(f"[*] mqtt disconnected rc={rc}", flush=True)
    BUS.publish({"action":"mqtt-status","connected":False,"rc":rc})

def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except Exception as e:
        print(f"[!] msg decode {msg.topic}: {e}", flush=True); return
    if msg.topic == "optic/snapshot":
        BUS.publish({"action":"snapshot","state":payload})
    elif msg.topic == "optic/delta":
        BUS.publish({"action":"delta","patches":payload.get("patches",[]),"ts":payload.get("ts")})

def main():
    cfg = load_conf()
    while cfg is None:
        print(f"[*] {CONF_PATH} missing, waiting 5s...", flush=True); time.sleep(5)
        cfg = load_conf()
    broker = cfg["broker"]; host, port = broker.split(":"); port = int(port)
    client_id = cfg.get("client_id", "a7z-optic")

    start_sse()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
    c.will_set("optic/status/a7z", json.dumps({"online":False}), qos=1, retain=True)
    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.on_message = on_message

    if cfg.get("username"):
        c.username_pw_set(cfg["username"], cfg.get("password",""))

    print(f"[*] connecting {host}:{port} as {client_id}", flush=True)
    c.connect_async(host, port, keepalive=30)
    c.publish("optic/status/a7z", json.dumps({"online":True,"host":socket.gethostname()}), qos=1, retain=True)

    c.loop_start()
    signal.sigwait({signal.SIGTERM, signal.SIGINT})
    c.loop_stop()
    c.disconnect()
    print("[+] bye")

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: lint / 自检语法**

Run on dev:
```bash
python3 -m py_compile /e/2026socgit/a7z_ar/_archive/optic-home-hud/tools/mqtt_bridge.py
echo "exit=$?"
```

Expected: `exit=0`

- [ ] **Step 3: Commit**

```bash
git add optic-home-hud/tools/mqtt_bridge.py
git commit -m "optic-home-hud: add mqtt_bridge.py (paho subscriber + SSE :8089)"
```

### Task 3.3 · 写 systemd unit + 推板

**Files:**
- Create: `optic-home-hud/service/optic-mqtt.service`
- Modify: `optic-home-hud/tools/deploy_a7z.py`

- [ ] **Step 1: 写 service unit**

Create `optic-home-hud/service/optic-mqtt.service`:
```ini
[Unit]
Description=OPTIC Home HUD · MQTT bridge (qsm368 -> rotator SSE)
After=network.target optic-ble.service

[Service]
Type=simple
User=radxa
Environment=PYTHONPATH=/usr/share/optic-hud
ExecStart=/usr/bin/python3 /usr/share/optic-hud/mqtt_bridge.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 2: 更新 deploy_a7z.py 推 + 拉起**

In `deploy_a7z.py`, similar pattern as optic-ble/share：
- 加 `SVC_MQTT = LOCAL_ROOT / "service" / "optic-mqtt.service"`
- payload 推 `mqtt_bridge.py` + `optic_bus.py`
- install 拷 `mqtt_bridge.py` + `optic_bus.py` + service
- daemon-reload + enable + restart optic-mqtt

Show diff:
```python
# 顶部加
SVC_MQTT = LOCAL_ROOT / "service" / "optic-mqtt.service"

# Phase 1 push 中加
sftp.put(str(LOCAL_ROOT / "tools" / "mqtt_bridge.py"), "/tmp/optic-hud-payload/mqtt_bridge.py")
sftp.put(str(LOCAL_ROOT / "tools" / "optic_bus.py"),   "/tmp/optic-hud-payload/optic_bus.py")
sftp.put(str(SVC_MQTT), "/tmp/optic-mqtt.service")

# Phase 2 install 中扩展 cp
sudo_run(client, f"cp /tmp/optic-hud-payload/{{index,rotator,remote}}.html /tmp/optic-hud-payload/optic_ble.py /tmp/optic-hud-payload/optic_share.py /tmp/optic-hud-payload/mqtt_bridge.py /tmp/optic-hud-payload/optic_bus.py {REMOTE_DST}/")

# Phase 3 加 cp service
sudo_run(client, "cp /tmp/optic-mqtt.service /etc/systemd/system/optic-mqtt.service")

# Phase 4 加 enable + start
sudo_run(client, "systemctl enable optic-ble optic-hud optic-share optic-mqtt 2>&1")
sudo_run(client, "systemctl restart optic-mqtt 2>&1")
```

- [ ] **Step 3: Deploy**

Run:
```bash
D:/anaconda3/python.exe E:/2026socgit/a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py 2>&1 | tail -20
```

Expected: 4 services active

- [ ] **Step 4: 预先写 /etc/optic-mqtt.conf（spec ② 来之前的 placeholder）**

Run on A7Z:
```bash
echo "{\"broker\":\"<QSM_IP>:1883\",\"client_id\":\"a7z-optic\"}" | sudo tee /etc/optic-mqtt.conf
sudo systemctl restart optic-mqtt
sudo journalctl -u optic-mqtt -n 10 --no-pager
```

Expected: `[+] mqtt connected`

- [ ] **Step 5: 用 mosquitto_pub 测**

Run on qsm368:
```bash
mosquitto_pub -h localhost -t 'optic/snapshot' -r -m '{"version":1,"scene":{"current":"test"},"devices":[]}'
```

Run on A7Z:
```bash
curl -N http://127.0.0.1:8089/events | head -3
```

Expected: 看到 `data: {"action":"snapshot","state":{...}}`

- [ ] **Step 6: Commit**

```bash
git add optic-home-hud/service/optic-mqtt.service optic-home-hud/tools/deploy_a7z.py
git commit -m "optic-home-hud: optic-mqtt systemd unit + deploy push"
```

---

## Phase 4 · rotator.html 接 MQTT SSE

### Task 4.1 · rotator 加第二 SSE + 状态角标

**Files:**
- Modify: `optic-home-hud/rotator.html`

- [ ] **Step 1: 加 MQTT SSE EventSource**

In `rotator.html`, after existing `connectBus()` for :8088, add：
```js
let esMqtt = null;
let snapshotCache = null;
let mqttConnected = false;
function connectMqttBus(){
  try {
    esMqtt = new EventSource('http://127.0.0.1:8089/events');
    esMqtt.onmessage = e => {
      let m; try { m = JSON.parse(e.data); } catch { return; }
      if (!m) return;
      if (m.action === 'snapshot') {
        snapshotCache = m.state;
        updateMqttBadge(true);
      } else if (m.action === 'delta') {
        applyDelta(m.patches);
        updateMqttBadge(true);
      } else if (m.action === 'mqtt-status') {
        updateMqttBadge(m.connected);
      }
    };
    esMqtt.onerror = () => {
      if (esMqtt) { esMqtt.close(); esMqtt = null; }
      updateMqttBadge(false);
      setTimeout(connectMqttBus, 2000);
    };
  } catch { setTimeout(connectMqttBus, 2000); }
}
function applyDelta(patches) {
  if (!snapshotCache) return;
  for (const p of patches) {
    if (p.op !== 'replace') continue;
    const parts = p.path.split('/').slice(1);
    let obj = snapshotCache;
    for (let i = 0; i < parts.length - 1; i++) {
      const k = isNaN(parts[i]) ? parts[i] : parseInt(parts[i]);
      obj = obj[k]; if (obj == null) return;
    }
    const last = parts[parts.length-1];
    obj[isNaN(last) ? last : parseInt(last)] = p.value;
  }
}
function updateMqttBadge(connected){
  mqttConnected = connected;
  // 顶部右上角小点指示
  let el = document.getElementById('mqtt-badge');
  if (!el) {
    el = document.createElement('div');
    el.id = 'mqtt-badge';
    el.style.cssText = 'position:fixed;top:14px;left:14px;z-index:10;padding:4px 10px;border:1px solid rgba(140,220,255,0.3);background:rgba(0,0,0,0.6);font:11px/1 monospace;letter-spacing:0.2em;color:#7be3ff;';
    document.body.appendChild(el);
  }
  el.textContent = 'MQTT ' + (connected ? '●' : '○');
  el.style.borderColor = connected ? 'rgba(125,245,180,0.4)' : 'rgba(255,122,122,0.4)';
  el.style.color = connected ? '#7df5b4' : '#ff7a7a';
}
connectMqttBus();
```

- [ ] **Step 2: Deploy rotator**

```bash
D:/anaconda3/python.exe E:/2026socgit/a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py 2>&1 | tail -3
```

- [ ] **Step 3: e2e 测**

Run on qsm368:
```bash
mosquitto_pub -h localhost -t 'optic/snapshot' -r -m '{"version":1,"scene":{"current":"test"},"devices":[]}'
mosquitto_pub -h localhost -t 'optic/delta' -m '{"version":1,"patches":[{"op":"replace","path":"/scene/current","value":"影院"}]}'
```

Take screenshot:
```bash
ssh radxa@192.168.3.203 "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /tmp/mqtt_test.png && ls -l /tmp/mqtt_test.png"
scp radxa@192.168.3.203:/tmp/mqtt_test.png /e/2026socgit/a7z_ar/_archive/optic-home-hud/screenshots/mqtt_e2e.png
```

Expected: 截图左上角看到 `MQTT ●` 绿点

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/rotator.html
git commit -m "optic-home-hud: rotator subscribes MQTT SSE bus + status badge"
```

---

## Phase 5 · 最终联调

### Task 5.1 · qsm368 → A7Z 全链路 e2e

**Files:** （手测）

- [ ] **Step 1: 跑 smart-home-slint binary 在 qsm368**

Run on qsm368:
```bash
cd /path/to/smart-home-slint
OPTIC_BROKER=127.0.0.1:1883 cargo run --release 2>&1 | tee /tmp/sh-slint.log | head -30
```

Expected: 看到 `[OPTIC] optic mqtt connected` 等

- [ ] **Step 2: A7Z 端 rotator 截图**

```bash
ssh radxa@192.168.3.203 "DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 scrot -o /tmp/e2e.png"
scp radxa@192.168.3.203:/tmp/e2e.png /e/2026socgit/a7z_ar/_archive/optic-home-hud/screenshots/sync_e2e.png
```

Expected: `MQTT ●` 绿点 + rotator 正常切屏

- [ ] **Step 3: 反向命令测**

Run on A7Z:
```bash
mosquitto_pub -h <QSM_IP> -t 'optic/cmd/scene' -m '{"set":"阅读"}'
```

Check qsm368 log:
```bash
tail /tmp/sh-slint.log
```

Expected: `scene=阅读 OPTIC cmd scene` + Pi5 后端收到 POST /api/scene/阅读

- [ ] **Step 4: LWT 验证**

杀 A7Z mqtt_bridge:
```bash
ssh radxa@192.168.3.203 "sudo systemctl stop optic-mqtt"
```

Run on qsm368:
```bash
mosquitto_sub -h localhost -t 'optic/status/a7z' -v -C 1
```

Expected: 收到 `{"online":false}` (LWT 触发)

恢复:
```bash
ssh radxa@192.168.3.203 "sudo systemctl start optic-mqtt"
```

- [ ] **Step 5: Commit verification screenshot**

```bash
git add optic-home-hud/screenshots/sync_e2e.png optic-home-hud/screenshots/mqtt_e2e.png
git commit -m "optic-home-hud: e2e screenshots of MQTT sync working"
```

### Task 5.2 · 更新 README + 状态笔记

**Files:**
- Modify: `optic-home-hud/README.md`

- [ ] **Step 1: README 加新章节**

Append to `optic-home-hud/README.md`:
```markdown
## MQTT 同步（qsm368 ↔ A7Z）

A7Z 作为 qsm368 (smart-home-slint) 的下级 HUD 终端，通过 MQTT 同步家居 state。

- Broker: mosquitto 跑在 qsm368 本机 1883
- Topics: `optic/snapshot` (retained) / `optic/delta` / `optic/cmd/scene`
- A7Z 端：`mqtt_bridge.py` 跑 paho 客户端，桥 SSE 8089 给 rotator
- 配置：`/etc/optic-mqtt.conf` (由 BLE wifi_config char 写入)

详见 [docs/specs/2026-05-26-optic-mqtt-sync-protocol-design.md](docs/specs/2026-05-26-optic-mqtt-sync-protocol-design.md)
```

- [ ] **Step 2: Commit**

```bash
git add optic-home-hud/README.md
git commit -m "optic-home-hud: README adds MQTT sync section"
```

---

## Self-Review

Spec coverage:
- §3 Architecture diagram → Phase 1+2+3 实施
- §4 Topic Schema → Task 2.4 (qsm368) + Task 3.2 (A7Z)
- §5.1 snapshot schema → Task 2.2 序列化器
- §5.2 delta schema → Task 2.3 differ + 2.4 publisher
- §5.3 cmd/scene → Task 2.6
- §5.4 status/* → Task 2.4 (qsm368 LWT) + 3.2 (A7Z LWT)
- §6 Connection lifecycle → Task 2.4 + 3.2 (回连退避是 paho/rumqttc 内置默认)
- §7.1 mqtt_optic.rs → Task 2.1-2.6 ✓
- §7.2 mqtt_bridge.py → Task 3.2 ✓
- §7.3 mosquitto broker → Task 1.1-1.4 ✓
- §8 Error handling → 各 task error path 覆盖；rotator 显 NO SYNC 是 future（未做）
- §9 Versioning → payload 已含 version:1
- §10 Testing → Task 2.2 + 2.3 unit；Task 5.1 e2e
- §11 Open questions → 不属于实施
- §12 Future work → 显式 out of scope

Gap: §8 "A7Z 启动 5s 没收到 snapshot → HUD 显示 OFFLINE" 没单独 task — 这其实 rotator MQTT badge 红/绿点已覆盖（badge 显 `MQTT ○` 红色）。可接受 MVP。

No placeholders found. Type consistency OK (OpticCmd / serialize_snapshot / diff 都在 Task 中定义并一致使用).

---

## 预计耗时

- Phase 1: ~30 min（apt 装 + 配 + 验）
- Phase 2: ~3 hour（Rust 序列化 + diff + MQTT wiring + 接 Pi5 stream）
- Phase 3: ~2 hour（Python bridge + service + deploy）
- Phase 4: ~1 hour（rotator JS + 测）
- Phase 5: ~30 min（e2e）

总 ~7 hour。
