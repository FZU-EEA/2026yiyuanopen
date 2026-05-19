# DSLamp 通信协议

双通道控制：**BLE GATT**（配网 + 控制）与 **MQTT**（远程控制），共用同一套 JSON 命令/状态 payload。

---

## 1. 设备身份

- **BLE 名**: `DSLamp-{SUFFIX}`，其中 `SUFFIX` = MCU 唯一 ID 后 6 位十六进制大写
- **MQTT clientId**: 与 BLE 名相同
- 示例 MAC 后 6 位 `FFFE14`：
  - 名: `DSLamp-FFFE14`
  - 命令 topic: `lamp/FFFE14/cmd`
  - 状态 topic: `lamp/FFFE14/state`

---

## 2. BLE GATT（常驻广播）

| 属性 | 值 |
|---|---|
| Service UUID | `4f4f4d43-4c41-4d50-0001-000000000000` |
| Char CMD | `…-0001`（write / write-no-response） |
| Char STATE | `…-0002`（read + notify） |

**写入 CMD**：UTF-8 JSON，与 §4 命令协议完全一致。  
**读取 STATE**：立即返回当前状态 JSON。  
**Notify STATE**：状态变更时主动推送（由任意通道触发）。  

> BLE 始终广播，Wi-Fi 连接过程不中断 BLE。配网可通过 BLE 完成。

---

## 3. MQTT

| 项 | 值 |
|---|---|
| Broker | `broker.hivemq.com:1883`（公测；生产建议换 HiveMQ Cloud 认账 broker） |
| 命令 topic | `lamp/{SUFFIX}/cmd` — 设备 subscribe |
| 状态 topic | `lamp/{SUFFIX}/state` — 设备 publish（retain, qos 0） |
| Last Will | `{"online": false, "name": "DSLamp-{SUFFIX}"}` — 连接意外断开时自动 retain 到 state topic |
| Keep-alive | 60 s |
| 命令格式 | UTF-8 JSON（与 §4 一致） |
| 状态格式 | UTF-8 JSON（§5） |

---

## 4. 命令 Command

> 以下字段可任意组合一次发送；未出现的字段保持原值不变。

### 4.1 开关 & 灯效

```jsonc
{
  "strip":       0,                            // 可选，灯带索引 0–4；省略时作用于全部 5 条
  "power":       true,                         // 开/关（bool）
  "color":       [255, 100, 100],              // RGB 数组 [R, G, B]，每通道 0–255
  "brightness":  0.5,                          // 亮度 0.0–1.0（float）
  "effect":      "static"                      // 灯效，见 §6
}
```

**逐条灯带控制**：本灯有 5 条灯带（索引 0–4，0 = 最左 / D0）。

- 命令含可选整数字段 `"strip"`（0–4）时，本次的 `power` / `color` / `brightness` / `effect` 仅作用于该条灯带。
- `"strip"` 省略时，上述字段同时作用于全部 5 条灯带（向后兼容旧协议）。
- 维护字段 `wifi` / `clear_wifi` / `reboot` 始终为全局操作，忽略 `strip`。
- `"strip"` 越界（不在 0–4）时整条命令的控制字段被忽略。

**effect 可选值**：

| 值 | 含义 |
|---|---|
| `"static"` | 纯色常亮（使用 `color`） |
| `"rainbow_cycle"` | 灯带彩虹滚动（色相循环） |
| `"rainbow_chase"` | 彩虹流动（沿灯珠偏移着色） |
| `"breath"` | 呼吸（以 `color` 为基色明暗渐变） |
| `"off"` | 熄灭（等价于 `"power": false`） |

> 设置 `"effect"` 为非 `"off"` 时如果目标灯带 `power` 为 `false`，设备自动将该灯带开灯。

### 4.2 配网

```jsonc
{
  "wifi": {
    "ssid":     "MyWiFi_2.4G",                // 必填
    "password": "mypassword"                   // 可选；留空视为开放网络
  }
}
```

> 收到配网命令后立即写入 Flash（`wifi.json`），**断开当前 MQTT**，丢弃 Wi-Fi，触发非阻塞重连。Wi-Fi 连接过程中 BLE 不受影响。

### 4.3 维护

```jsonc
{ "clear_wifi": true }   // 擦除已存 Wi-Fi 凭证，断开网络，退回纯 BLE 模式
{ "reboot":     true }   // 软复位 MCU
```

---

## 5. 状态 State

设备在以下任一事件发生时向 **BLE STATE characteristic**（read/notify）和 **MQTT state topic**（retained publish）同时推送状态：

- 开/关机
- 灯效 / 颜色 / 亮度变更
- Wi-Fi 连接 / 断开
- MQTT 上线 / 下线
- BLE 中央连接
- 收到命令后

```jsonc
{
  "online":     true,                          // 设备在线（MQTT 连接时出现）
  "name":       "DSLamp-FFFE14",               // 设备名
  // ---- 顶层汇总字段（向后兼容；非逐条信息）----
  "power":      true,                          // 5 条灯带 power 的逻辑或
  "color":      [135, 206, 235],               // 灯带 0 的 RGB
  "brightness": 0.3,                           // 灯带 0 的亮度 0–1
  "effect":     "static",                      // 灯带 0 的灯效
  "wifi":       true,                          // Wi-Fi 已连接
  "mqtt":       true,                          // MQTT broker 已连接
  // ---- 逐条灯带状态：固定 5 个对象，索引 0 = 最左灯带 ----
  "strips": [
    { "power": true,  "color": [255, 0, 0], "brightness": 0.3, "effect": "static" },
    { "power": false, "color": [135, 206, 235], "brightness": 0.3, "effect": "static" },
    { "power": true,  "color": [0, 255, 0], "brightness": 0.3, "effect": "static" },
    { "power": false, "color": [135, 206, 235], "brightness": 0.3, "effect": "static" },
    { "power": false, "color": [135, 206, 235], "brightness": 0.3, "effect": "static" }
  ]
}
```

> **顶层 vs `strips`**：顶层 `power` / `color` / `brightness` / `effect` 仅为旧客户端保留的汇总值；逐条精确状态请读取 `strips` 数组（长度恒为 5）。

> **LWT（Last Will）**：设备 MQTT 连接意外断开时 broker 自动发布 `{"online":false, "name":"DSLamp-FFFE14"}` 到 state topic，外部系统可据此检测离线。

---

## 6. 灯效一览

| effect | 行为 | 使用字段 |
|---|---|---|
| `static` | 全灯填充 `color` | `color`, `brightness` |
| `rainbow_cycle` | 80 灯同步彩虹滚动，约 1.5s 一圈 | `brightness` |
| `rainbow_chase` | 每条灯带独立着色，色相沿灯珠偏移流动 | `brightness` |
| `breath` | 以 `color` 为基色正弦呼吸，周期约 3s | `color`, `brightness` |
| `off` | 全部熄灭 | — |

---

## 7. 典型交互流程

```
┌──────────────┐                         ┌──────────────┐
│  手机/网页    │                         │  DSLamp MCU  │
└──────┬───────┘                         └──────┬───────┘
       │  BLE.adv: "DSLamp-FFFE14"             │
       │<───────────────────────────────────── │
       │  BLE.connect, discover                │
       ├──────────────────────────────────────>│
       │  BLE read STATE → {"power":false,...}  │
       │<───────────────────────────────────── │
       │  BLE write CMD: {wifi:{ssid,pwd}}     │
       ├──────────────────────────────────────>│  ── 存 Flash，连 Wi-Fi ──
       │  BLE notify STATE: {wifi:true}         │
       │<───────────────────────────────────── │  ── 连 MQTT ──
       │  BLE notify STATE: {mqtt:true}         │
       │<───────────────────────────────────── │
       │                                MQTT publish state (retain) → broker
       │                                                              │
       │  MQTT publish cmd ←────────── broker <──── {color:[255,0,0]} │
       │                                       ┌───────────────────────
       │  MQTT subscribe state ───→ broker      │
       │<── broker ── {color:[255,0,0],...}     │
       │                              (确认回声) │
```

---

## 8. 桌面测试（Python）

```bash
# 订阅状态（包括 retained），持续监听
python mqtt_test.py watch

# 完整测试：先 sub 检查在线，再逐个发命令，等状态回声
python mqtt_test.py
```

前提：`pip install paho-mqtt`，板子已上电并连上 MQTT。
