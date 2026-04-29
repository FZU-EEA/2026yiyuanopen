# WS2812 多灯条 MQTT 控制协议 v1.0

> 适用场景：5 根独立 WS2812 灯条，支持单条控制 / 联合控制 / 分段点亮 / 全局同步

---

## 一、Topic 结构

```
command_topic:    lamps/ws2815/command     →  面板发送
state_topic:      lamps/ws2815/state      ←  灯条上报
zone_command:     lamps/ws2815/zone/<id>  →  单条快捷控制 (id: 0-4)
```

---

## 二、Command Payload（面板 → 灯条）

### 2.1 全局控制（所有灯条同步）

```json
{
  "action": "global",
  "power": true,
  "brightness": 0-255,
  "color": {
    "r": 0-255,
    "g": 0-255,
    "b": 0-255
  },
  "color_mode": "solid",       // solid | breathe | rainbow | chase | strobe
  "speed": 1-10,               // 特效速度
  "transition": 0.5,           // 渐变秒数
  "range": [0, 149]           // 灯条范围 [start_led, end_led]
}
```

### 2.2 单条独立控制

```json
{
  "action": "zone",
  "zone": 0,                   // 灯条编号 0-4
  "power": true,
  "brightness": 0-255,
  "color": { "r": 255, "g": 200, "b": 100 },
  "color_mode": "solid",
  "speed": 5,
  "transition": 0.3,
  "range": [0, 149]           // 该条灯上的 LED 范围
}
```

### 2.3 批量多条控制（指定灯条组合）

```json
{
  "action": "zones",
  "zones": [
    { "id": 0, "power": true, "brightness": 200, "color": {"r":255,"g":180,"b":100}, "range": [0, 149] },
    { "id": 1, "power": true, "brightness": 150, "color": {"r":100,"g":150,"b":255}, "range": [0, 99] },
    { "id": 2, "power": false },
    { "id": 3, "power": true, "brightness": 80,  "color": {"r":0,"g":255,"b":100}, "range": [0, 149] },
    { "id": 4, "power": true, "brightness": 255, "color": {"r":255,"g":255,"b":255}, "range": [50, 149] }
  ],
  "sync": false                // false=各自独立效果, true=同步同一特效
}
```

### 2.4 特效模式

```json
{
  "action": "effect",
  "zone": 0,                   // 0=all, 1-5=单条
  "effect": "rainbow",         // 特效名称
  "speed": 8,
  "brightness": 200,
  "direction": "forward"       // forward | reverse
}
```

**特效类型**:

| effect | 说明 |
|--------|------|
| `solid` | 单色常亮 |
| `breathe` | 呼吸渐变（亮度） |
| `rainbow` | 全彩渐变流转 |
| `chase` | 追逐流水灯 |
| `strobe` | 频闪 |
| `color_wave` | 颜色波浪 |
| `meteor` | 流星拖尾 |
| `candle` | 蜡烛摇曳 |

### 2.5 亮度 / 色彩专用命令

```json
// 仅调整亮度（保留当前颜色）
{ "action": "brightness", "zone": "all", "value": 128 }

// 仅调整颜色（保留当前亮度）
{ "action": "color", "zone": 0, "color": {"r":255,"g":100,"b":50} }

// 仅开关
{ "action": "power", "zone": 0, "state": true }
```

---

## 三、State Payload（灯条 → 面板）

```json
{
  "online": true,
  "zone_count": 5,
  "zones": [
    {
      "id": 0,
      "power": true,
      "brightness": 200,
      "color": { "r": 255, "g": 180, "b": 100 },
      "color_mode": "solid",
      "range": [0, 149],
      "led_count": 150,
      "power_w": 9.0
    },
    { "id": 1, "power": true, "brightness": 150, "color": {...}, "range": [0, 149], "power_w": 6.8 },
    { "id": 2, "power": false, "brightness": 0,  "color": {...}, "range": [0, 149], "power_w": 0.0 },
    { "id": 3, "power": true, "brightness": 80,  "color": {...}, "range": [0, 149], "power_w": 3.6 },
    { "id": 4, "power": true, "brightness": 255, "color": {...}, "range": [50, 149], "power_w": 6.0 }
  ],
  "effect": "solid",
  "chip_temp_c": 42,
  "updated_at": 1714567890
}
```

---

## 四、Range 字段详解（分段点亮核心）

每条 WS2812 的 LED 范围通过 `range: [start, end]` 控制：

```
灯条 0 (150颗灯珠): range: [0, 149]   → 全亮
灯条 1 (150颗灯珠): range: [0, 99]    → 前100颗亮，后50颗灭
灯条 2 (150颗灯珠): range: [20, 80]  → 中间61颗亮，两边灭
灯条 3 (150颗灯珠): range: [0, 149]  → 全亮
灯条 4 (150颗灯珠): range: [50, 149] → 后100颗亮，前50颗灭
```

**range 规则**:
- `start < end` 时：点亮 [start, end] 区间
- `start == end` 时：仅点亮该颗
- `start > end` 时：视为无效，保持原状态
- `start == -1, end == -1`：全部关闭
- `start == 0, end == -1`：全部打开

---

## 五、devices.yaml 接入配置

```yaml
mqtt:
  host: 192.168.6.1
  port: 1883

extra_devices:
  # 灯条0 - 书房左
  - id: study.strip_0
    name: 灯条0
    room: study
    type: light
    min: 0
    max: 255
    unit: ""
    value_label: "亮度"

  # 灯条1 - 书房右
  - id: study.strip_1
    name: 灯条1
    room: study
    type: light
    min: 0
    max: 255
    unit: ""
    value_label: "亮度"

  # 灯条2 - 客厅
  - id: living.strip_2
    name: 灯条2
    room: living
    type: light
    min: 0
    max: 255
    unit: ""
    value_label: "亮度"

  # 灯条3 - 卧室左
  - id: bedroom.strip_3
    name: 灯条3
    room: bedroom
    type: light
    min: 0
    max: 255
    unit: ""
    value_label: "亮度"

  # 灯条4 - 卧室右
  - id: bedroom.strip_4
    name: 灯条4
    room: bedroom
    type: light
    min: 0
    max: 255
    unit: ""
    value_label: "亮度"

devices:
  # 单条控制 — 用 zone/<id> 快速 topic
  - id: study.strip_0
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/zone/0

  - id: study.strip_1
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/zone/1

  - id: living.strip_2
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/zone/2

  - id: bedroom.strip_3
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/zone/3

  - id: bedroom.strip_4
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/zone/4

  # 联合控制 — 用主 topic 控制全部
  - id: study.strip_all
    driver: mqtt
    protocol: ws2812
    set_topic: lamps/ws2815/command
    state_topic: lamps/ws2815/state
```

---

## 六、调试命令

```bash
# 全部打开白色
mosquitto_pub -h 192.168.6.1 -t 'lamps/ws2815/command' \
  -m '{"action":"global","power":true,"brightness":255,"color":{"r":255,"g":255,"b":255}}'

# 灯条0 彩虹特效
mosquitto_pub -h 192.168.6.1 -t 'lamps/ws2815/command' \
  -m '{"action":"zone","zone":0,"effect":"rainbow","speed":8,"brightness":200}'

# 灯条1 前50颗亮蓝色
mosquitto_pub -h 192.168.6.1 -t 'lamps/ws2815/command' \
  -m '{"action":"zone","zone":1,"power":true,"brightness":200,"color":{"r":0,"g":100,"b":255},"range":[0,49]}'

# 批量设置
mosquitto_pub -h 192.168.6.1 -t 'lamps/ws2815/command' \
  -m '{"action":"zones","zones":[{"id":0,"power":true,"brightness":200},{"id":1,"power":true,"brightness":150},{"id":2,"power":true,"brightness":100},{"id":3,"power":true,"brightness":80},{"id":4,"power":true,"brightness":50}]}'

# 快捷单条控制
mosquitto_pub -h 192.168.6.1 -t 'lamps/ws2815/zone/2' \
  -m '{"power":true,"brightness":255,"color":{"r":255,"g":100,"b":50}}'

# 订阅状态
mosquitto_sub -h 192.168.6.1 -t 'lamps/ws2815/state' -v
```

---

## 七、固件侧解析逻辑（ESP32/ESP8266）

```c
// 解析 MQTT command payload
void parseLedCommand(JsonDocument &doc) {
  String action = doc["action"];

  if (action == "global") {
    // 所有灯条统一控制
    for (int z = 0; z < ZONE_COUNT; z++) {
      applyZoneConfig(z, doc);
    }
  }
  else if (action == "zone") {
    int zone = doc["zone"] | 0;
    applyZoneConfig(zone, doc);
  }
  else if (action == "zones") {
    JsonArray arr = doc["zones"];
    for (JsonObject z : arr) {
      int id = z["id"] | 0;
      applyZoneConfig(id, z);
    }
  }
}

void applyZoneConfig(int zone, JsonObject cfg) {
  bool power = cfg["power"] | false;
  int brightness = cfg["brightness"] | 255;
  JsonObject color = cfg["color"];
  JsonArray range = cfg["range"];

  // 计算区间
  int start = range[0] | 0;
  int end   = range[1] | LED_COUNT_PER_STRIP - 1;

  // 逐 LED 应用颜色和亮度
  for (int i = start; i <= end && i < LED_COUNT_PER_STRIP; i++) {
    int r = color["r"] | 0;
    int g = color["g"] | 0;
    int b = color["b"] | 0;
    // 亮度缩放
    r = r * brightness / 255;
    g = g * brightness / 255;
    b = b * brightness / 255;
    leds[zone][i] = CRGB(r, g, b);
  }
  // 区间外灭掉
  for (int i = 0; i < start; i++) leds[zone][i] = CRGB(0,0,0);
  for (int i = end+1; i < LED_COUNT_PER_STRIP; i++) leds[zone][i] = CRGB(0,0,0);

  FastLED.show();
}
```