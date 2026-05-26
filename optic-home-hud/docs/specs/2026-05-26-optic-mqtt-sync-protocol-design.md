# Spec · OPTIC MQTT 同步协议（qsm368 ↔ A7Z）

**Date:** 2026-05-26 · **Status:** design · **Owner:** Neko

## 1. Purpose

让 A7Z 上的 OPTIC HUD（AR 眼镜端）作为 qsm368 (RK3568, smart-home-slint) 的**下级显示终端**：
- qsm368 推送实时家居状态（场景、设备、传感器、安防告警）→ A7Z HUD 屏镜像展示
- A7Z 上手势/语音/手机遥控触发的场景切换命令 → 反向流回 qsm368 → Pi5 后端执行

整套通过 MQTT 实现，qsm368 本机跑 mosquitto broker。

## 2. Scope

**In scope（本 spec）**
- MQTT topic 命名约定
- snapshot / delta payload JSON schema
- qsm368 端发布逻辑（新模块 `src/mqtt_optic.rs`）
- A7Z 端订阅 + bridge 到 rotator.html（新模块 `tools/mqtt_bridge.py`）
- Last Will & Testament 在线/离线探测
- broker 配置（auth、port、persistence）

**Out of scope（future work）**
- 云中心节点 + MQTT bridge 双向同步（保留为未来扩展）
- 设备级双向控制（A7Z 只能切场景，不能直控灯/AC）
- TLS / username/password auth（家庭 LAN 阶段开放）
- A7Z 上 voice 唤醒触发 cmd（手势/语音输入是另一独立 spec）

## 3. Architecture

```
┌──────────────────────────────────┐         ┌───────────────────────────────┐
│  qsm368 (RK3568)                 │         │  A7Z (Allwinner A733)         │
│  smart-home-slint                │         │  optic-home-hud               │
│  ┌────────────────────────────┐  │         │                               │
│  │ Existing: src/mqtt.rs      │  │         │  ┌─────────────────────────┐  │
│  │   (DSLamp on .193 broker)  │  │         │  │ optic-ble.service       │  │
│  │   — UNCHANGED              │  │         │  │  BLE GATT + 127.0.0.1   │  │
│  └────────────────────────────┘  │         │  │  SSE bridge to rotator  │  │
│  ┌────────────────────────────┐  │         │  └─────────────────────────┘  │
│  │ NEW: src/mqtt_optic.rs     │  │  MQTT   │  ┌─────────────────────────┐  │
│  │   subscribe Pi5 WS state   │  │ ─pub─→  │  │ NEW: mqtt_bridge.py     │  │
│  │   publish optic/snapshot   │──┼─────────┼─→│   subscribe optic/+     │  │
│  │   publish optic/delta      │  │         │  │   forward to rotator    │  │
│  │   subscribe optic/cmd/+    │←─┼─pub─────┼──│   via SSE on :8088      │  │
│  └────────────────────────────┘  │         │  └─────────────────────────┘  │
│  ┌────────────────────────────┐  │         │           ↓                   │
│  │ mosquitto broker :1883     │  │         │  chromium kiosk               │
│  │   (NEW, qsm368 local)      │  │         │   rotator.html (EventSource)  │
│  └────────────────────────────┘  │         │                               │
└──────────────────────────────────┘         └───────────────────────────────┘
       192.168.x.x:1883                              (no exposed ports)
```

## 4. Topic Schema

| Topic | Direction | QoS | Retained | Purpose |
|---|---|---|---|---|
| `optic/snapshot` | qsm368 → A7Z | 1 | ✓ | 整 State JSON snapshot；A7Z 上线立即拿到 |
| `optic/delta` | qsm368 → A7Z | 0 | ✗ | 增量更新（JSON Patch 简化版） |
| `optic/cmd/scene` | A7Z → qsm368 | 1 | ✗ | 场景切换请求 |
| `optic/cmd/refresh` | A7Z → qsm368 | 0 | ✗ | 请求重发 snapshot（A7Z delta 丢包后自救） |
| `optic/status/a7z` | A7Z → broker LWT | 1 | ✓ | A7Z 在线/离线状态；qsm368 订阅显示 HUD 在线灯 |
| `optic/status/qsm368` | qsm368 → broker LWT | 1 | ✓ | qsm368 在线/离线；A7Z 离线时 HUD 显 OFFLINE |

**LWT 设置**
- A7Z connect 时声明：will topic `optic/status/a7z` payload `{"online":false}` retained
- 正常上线后立即 publish `{"online":true,"version":"0.3","host":"radxa-cubie-a7z"}`
- qsm368 同理

## 5. Payload Schemas

### 5.1 `optic/snapshot`

```jsonc
{
  "version": 1,                    // schema version；breaking change 时 +1
  "ts": 1748233200,                // server-side unix epoch seconds
  "scene": {
    "current": "夜灯模式",
    "switching_to": null,          // 非 null 表示场景过渡中
    "available": ["起床", "烹饪", "影院", "阅读", "夜灯"]
  },
  "devices": [
    {
      "id": "hue-philips-1",
      "room": "主卧",
      "name": "Philips Hue 顶灯",
      "type": "light",             // light | ac | purifier | humidifier | speaker | curtain | ...
      "on": true,
      "value": 18,                 // 主指标数值（亮度/温度/PM2.5/...）
      "unit": "%",                 // value 单位
      "extra": {                   // 设备型态特定字段（任选）
        "color_temp_k": 2700,
        "power_w": 4.2
      }
    }
    // ... 更多设备
  ],
  "sensors": {
    "主卧.pm25": {"value": 12, "unit": "μg/m³", "ts": 1748233195},
    "主卧.rh":   {"value": 52, "unit": "%RH",   "ts": 1748233195},
    "主卧.temp": {"value": 24.3, "unit": "°C",  "ts": 1748233195}
  },
  "security": {
    "mode": "home",                // home | away | sleep
    "alerts": [
      {
        "device": "厨房烟感",
        "level": "warn",           // info | warn | danger
        "msg": "CO 48 ppm · 已通风",
        "ts": 1748233190
      }
    ]
  }
}
```

### 5.2 `optic/delta`

```jsonc
{
  "version": 1,
  "ts": 1748233205,
  "patches": [
    {"op": "replace", "path": "/scene/current", "value": "影院"},
    {"op": "replace", "path": "/devices/0/value", "value": 80},
    {"op": "replace", "path": "/devices/0/on", "value": true},
    {"op": "add",     "path": "/security/alerts/0", "value": {"device":"...","level":"danger","msg":"...","ts":...}}
  ]
}
```

格式：JSON Patch (RFC 6902) 子集。只支持 `replace`/`add`/`remove` 三种 op。`path` 用 JSON Pointer (`/devices/0/value`)。

### 5.3 `optic/cmd/scene`

```jsonc
{
  "set": "影院",
  "req_id": "uuid-..."             // 可选，用于追踪请求/响应
}
```

qsm368 收到后：
1. 验证 `set` 在 `scene.available` 内
2. 调 Pi5 后端 `POST /api/scene/{name}`
3. 收到 ack 后重发 snapshot（带新 scene.current）
4. （未来）pub `optic/ack/scene` 回 A7Z 确认

### 5.4 `optic/status/{node}`

```jsonc
{
  "online": true,
  "version": "0.3",
  "host": "radxa-cubie-a7z",
  "ip": "192.168.3.203",
  "uptime_s": 1234
}
```

## 6. Connection Lifecycle

### A7Z 端

1. `mqtt_bridge.py` 启动 → `paho-mqtt` connect to broker（host 从 `/etc/optic-mqtt.conf` 读，由 BLE 配网写入）
2. 设 LWT `optic/status/a7z` retained `{"online":false}`
3. 订阅 `optic/snapshot`, `optic/delta`
4. publish `optic/status/a7z` retained `{"online":true,...}`
5. 第一条收到的 snapshot → 写 `/run/optic-state.json` + 通过本地 SSE :8088 推 `{action:"snapshot", state:...}` 给 rotator
6. 每条 delta → 应用 patches 到内存 state → 推 `{action:"delta", patches:[...]}` 给 rotator
7. 断线：paho 自动重连，重新订阅，broker 重发 retained snapshot

### qsm368 端

1. `mqtt_optic` 模块在 main.rs 启动时拉起
2. 连接 Pi5 WS（已有 api.rs）拿 State stream
3. 启动时 publish snapshot retained
4. Pi5 推 State 变化 → diff → publish delta（如果改动小）或 snapshot（如果改动大，阈值 5 个 op）
5. 订阅 `optic/cmd/+` → match scene/refresh → 对应 action
6. LWT 同 A7Z

## 7. Component Plan

### 7.1 qsm368 端：`smart-home-slint/src/mqtt_optic.rs`（新文件）

- ~300 行 Rust
- 用 `rumqttc 0.24`（已有 dep）
- 启动接口：`pub fn spawn(broker: &str, state_rx: Receiver<State>, cmd_tx: Sender<OpticCmd>)`
- 内部：
  - `tokio::spawn` 一个 EventLoop poll
  - 监听 state_rx，diff 上一份 → 决定 snapshot/delta
  - 监听 broker `optic/cmd/+`，反向回 cmd_tx
- 在 `main.rs` init 时调用，broker addr 从环境变量 `OPTIC_BROKER` 读（默认 `127.0.0.1:1883`）

### 7.2 A7Z 端：`optic-home-hud/tools/mqtt_bridge.py`（新文件）

- ~250 行 Python，依赖 `paho-mqtt`（apt: `python3-paho-mqtt`）
- 单进程，async loop
- broker host 从 `/etc/optic-mqtt.conf`（JSON: `{"broker":"host:port","client_id":"..."}`)读
- 启动：
  - 复用 optic_ble.py 已有的 SSE bridge（127.0.0.1:8088）—— 引入冲突需要 refactor
  - **更新**：optic_ble.py 的 CommandBus 抽出来共享，mqtt_bridge 复用
- rotator.html 不变（仍 EventSource :8088），但消息类型扩展：
  - 已有：`{action: prev|next|pause|resume|jump, idx:...}` (BLE 远控)
  - 新增：`{action: snapshot, state: {...}}` 和 `{action: delta, patches:[...]}` (MQTT)

### 7.3 broker：mosquitto on qsm368

- `apt install mosquitto`
- 默认 `/etc/mosquitto/mosquitto.conf`：
  ```
  listener 1883 0.0.0.0
  allow_anonymous true
  persistence true
  persistence_location /var/lib/mosquitto/
  log_dest file /var/log/mosquitto/mosquitto.log
  ```
- `systemctl enable mosquitto`

## 8. Error Handling

| 场景 | 检测 | 行为 |
|---|---|---|
| A7Z broker 连不上 | paho on_disconnect | 指数退避重连（1s, 2s, 4s, 8s, 30s 上限）；rotator 显示 "BROKER OFFLINE" 角标 |
| A7Z 启动 5s 没收到 snapshot | 超时计时器 | rotator 走默认本地数据（hud-main.html 硬编码），角标 "NO SYNC" |
| delta apply 失败（path 不存在） | JSON Pointer 异常 | publish `optic/cmd/refresh` 请求重发 snapshot |
| qsm368 收到非法 cmd/scene set | scene.available 校验 | 忽略 + log warn |
| LWT 触发 A7Z 离线 | broker 自动 | qsm368 UI 显 HUD offline 灯 |

## 9. Versioning

- payload 顶层 `version: int`
- 兼容性：消费端遇到 `version` 不识别 → log error + 拒绝 apply
- breaking change → bump version，旧端口可继续，新端口加 fallback
- 当前 v1

## 10. Testing Strategy

**unit (qsm368)**
- snapshot/delta JSON 序列化反序列化 round-trip
- diff 算法：相同 state → 0 patches；改 1 字段 → 1 patch
- LWT 配置 in MqttOptions 验证

**unit (A7Z bridge)**
- 接收 snapshot → 内部 state 正确
- 接收 delta → apply patches 正确
- broker 断连 → 重连退避

**integration**
- mosquitto local + qsm368 + A7Z bridge 三者起来
- mock Pi5 state 推送 → 看 A7Z rotator 收到 SSE 事件
- A7Z 模拟 BLE 触发 scene jump → 看 qsm368 收到 cmd

**e2e（板子上）**
- qsm368 实际 publish → A7Z 实际 rotator 切屏
- A7Z 拔网线 5s → LWT 触发，qsm368 显示 HUD offline
- A7Z 重连 → 自动收 snapshot 恢复

## 11. Open Questions

- payload `extra` 字段是否需要 schema 约束？（暂自由 JSON object）
- delta 阈值 5 op 是否合理？（拍脑袋数字，可调）
- A7Z mqtt_bridge 是单线程 paho loop 还是 asyncio？（建议 paho loop_start，主线程跑 SSE server）

## 12. Future Work

- 云中心节点 + MQTT bridge to qsm368
- mTLS authentication（broker 端 cert）
- A7Z → qsm368 设备级直控（`optic/cmd/devices/{id}`）
- snapshot 压缩（gzip / cbor）当 device 数 > 50
