# humanthere_2812 — 雷达跟随光斑灯条(ESP32-S3 / MicroPython)设计规格

- 日期:2026-07-03
- 目标板:ESP32-S3 + MicroPython
- 灯条:WS2812 60 LED/m,**实测总长≈4m+另接9颗 = 249 颗**(GRB,待台架确认灯序;最初按180颗/3m设计,后经实测修正)
- 数据源:MQTT(上游发布雷达目标位置)

> 本文是脑暴定稿的设计规格。**未经用户批准前不写固件代码。** 文中标 **[默认/待定]** 的项是用户暂离时我按最合理默认锁定的,用户可推翻。

---

## 1. 需求(一句话)

在贴左墙的灯条上渲染一个跟随人移动的**高斯光斑**:人沿走廊移动→光斑中心跟着移动;**人离墙(灯条)越近→光斑越窄越亮越锐(聚光),越远→越宽越暗越糊(泛光)**。雷达在对面右墙/天花板,给出人的 (角度 θ, 距离 r);位置经 MQTT 送到 S3。

---

## 2. 硬件与接线

| 项 | 值 | 备注 |
|---|---|---|
| MCU | ESP32-S3 | WiFi + MQTT 客户端 |
| 灯条 | WS2812 ×180(60/m×3m) | 颜色序 **GRB**(参考 DSLamp:面板实测是 GRB 非 RGB,台架必验) |
| 数据脚 | GPIO(可配,建议 GPIO8) | 串 330–470Ω 抑制振铃 |
| 电平 | 3.3V→5V **建议加 74AHCT125** | 或"牺牲像素";首灯偶发闪烁即由此 |
| 供电 | **独立 5V**,满白 ~11A | 绝不从 S3 取电;选 ≥15A(留余量)电源 |
| 馈电 | 3m 高密度需**两端馈电** | 否则末端压降变暗发红 |
| 去耦 | 灯条首端并 **1000µF** | 抗上电浪涌 |
| 地 | S3 GND / 电源 GND / 灯条 GND **共地** | 否则数据无参考电平 |

---

## 3. 待定项(用户暂离,已按默认锁定)

| # | 项 | 状态 | 说明 |
|---|---|---|---|
| A | MQTT 消息格式 | ✅ **已定**(见 §4) | 上游 `radar/+/frame` CSV `$M,...` 笛卡尔 (x,y,v),已对齐 |
| B | 人数 | 最多 3 人,**默认只亮最近 1 个**,`MULTI` 开关放开 | 强制单人 / 强制多人 |
| C | 配色 | 随距离变色(近暖亮 / 远冷柔),可退化暖白 | 暖白单色 / 固定单色相 |

---

## 4. MQTT 契约(**已对齐上游** stongry/2026yiyuan `smart-home-backend/drivers/radar_mmwave.py`)

- 雷达:**E54-24LD12D 毫米波**,挂壁,发笛卡尔坐标(非极坐标)
- Broker:配置项 `MQTT_HOST/PORT/USER/PASS`(后端默认 127.0.0.1:1883,或云端中继)
- 订阅 topic:**`radar/+/frame`**(上游 `radar/<id>/frame`),QoS 0
- client_id **必须全局唯一**,别跟后端 `radar-mmwave-*` / `dslamp` 撞(共享 broker 会互踢)
- Payload:**CSV 明文**,S3 侧 **latest-wins**

```
$M,x1,y1,v1,x2,y2,v2,x3,y3,v3
```

- 最多 3 目标,单位 **米 / m·s⁻¹**
- **坐标系**:传感器=对面(右)墙中点=原点;**x=沿走廊(±)、y=离右墙(>0)、v=速度(靠近为负)**
- 某目标 `x==0 且 y==0` → 空槽跳过;不足 9 个数 → 丢帧;`y<=0` 视为噪声丢弃
- ⚠️ **MQTT 只有原始帧、无稳定 id**(后端稳定 id 只走 WebSocket)→ **S3 自己做就近匹配**(§7)
- 整条链路超过 `FEED_STALE` 无有效帧 → "无人渐隐"(§8)

---

## 5. 几何:雷达坐标 → 走廊坐标(可标定)

上游**直接发笛卡尔 (x,y)**(x=沿走廊±、y=离右墙>0),所以主路径无需极坐标变换,
只做一次仿射标定;极坐标 `polar_to_local` 仅作 fallback 保留。

**仿射标定到走廊坐标**
```
px = OX + SX * x         # 沿灯条方向的位置 (m)     OX=灯条中点=灯长/2≈1.5, SX=±1
py = OY + SY * y         # 人到左墙(灯条)垂直距离 (m) OY=走廊宽, SY=-1(把"离右墙"翻成"离左墙")
```
- 默认 `CAL = {OX:1.5, SX:1, OY:2.0, SY:-1}`
- 光斑左右反了 → `SX=-1`;远近聚焦反了 → 调 `SY/OY`
- **两点标定流程**:人站两个已知点,记录原始 (x,y),用 `geometry.solve_affine_1d` 分别解出 (OX,SX)、(OY,SY),写回 `config.py`

**衍生量**
```
c        = px / PITCH                 # 光斑中心(第几颗灯,亚像素浮点)
close    = 1 - clamp(py / PY_MAX,0,1) # 靠近度 0..1,近=1
```
`PY_MAX` = 走廊宽度 **[默认 2.0m]**。

---

## 6. 光斑渲染(效果的灵魂)

**灯条物理范围之外的处理**:实测雷达覆盖空间远大于 3m 灯条(`x` 可达 ±4m 以上),`px` 换算出的灯序经常落在 `[0, LED_COUNT)` 之外。约定:**以灯 90/91(灯条中点,对应 `CAL.OX=1.5`)为中心,超出物理范围时不裁掉不显示,而是把光斑中心夹到最近的边缘(灯0或灯 LED_COUNT-1),并强制按"最远"处理(`close=0`→最宽`SIGMA_MAX`、最暗`AMP_FAR`、最冷`COLOR_FAR`)——即"边缘泛光"**。由于高斯窗口有一半会超出物理灯条被截断,边缘泛光的可见宽度约为居中不受限时的一半,这是预期行为。

对每个目标算一个高斯,窗口化(只算中心 ±3σ 的灯)以省 MPy 算力;exp 用 256 项查表。

```
sigma = SIGMA_MIN + (SIGMA_MAX - SIGMA_MIN) * (1 - close)   # 近窄远宽 (单位:灯)
amp   = AMP_FAR   + (AMP_NEAR  - AMP_FAR)   * close          # 近亮远暗
# 仅对 i ∈ [c-3σ, c+3σ]:
b_i   = amp * expLUT( (i - c)^2 / (2*sigma^2) )
```

**配色 [默认 C=随距离变色]**
```
color_i = lerp(COLOR_FAR, COLOR_NEAR, close) * b_i
# COLOR_NEAR = 暖白/暖橙 (聚光),COLOR_FAR = 冷蓝/冷白 (泛光)
# 退化模式:COLOR_NEAR = COLOR_FAR = 暖白 → 只靠亮度/宽度表现远近
```

**多目标 [默认 B]**:各光斑**颜色分量分别相加**后 clamp(光是叠加的)。默认只渲染最近 1 个(`MULTI=False`);`MULTI=True` 时渲染全部(上限 3)。

**收尾**
1. One-Euro(或 EMA)平滑 `c` 与 `sigma`,抗雷达抖动(见 §7)
2. gamma 校正(**[默认 γ=2.6]**)后写 WS2812
3. 主亮度上限 `MASTER`(**[默认 0.5]**)压总电流

参数区间 **[默认]**:`SIGMA_MIN=1.5`,`SIGMA_MAX=18`(灯),`AMP_NEAR=1.0`,`AMP_FAR=0.5`。

---

## 7. 跟踪与平滑(Tracker)

- **就近匹配 association**(MQTT 无稳定 id,自建):已有轨迹×本帧检测按距离升序贪心配对,
  `GATE=1.2m` 门限内匹配、门限外新建轨迹,超时清理——照后端 `radar_mmwave._associate` 一套
- 每条轨迹一个 One-Euro 平滑器,平滑走廊坐标 `px,py`
- **出现**:新轨迹从当前值起、alpha 快速淡入;**消失**:超 `TARGET_TIMEOUT`(默认 600ms,对齐后端 HOLD)无匹配 → alpha 淡出,归零后删除
- **单人模式**(渲染层):每帧选 `py` 最小(最近)的一条渲染
- 雷达帧率 < 渲染帧率(~30Hz)→ One-Euro 在两帧间平滑,运动顺滑

---

## 8. 主循环与错误处理

```python
# 无 if __name__ 守卫(DSLamp 教训:开机会跳过 main)
connect_wifi(); mqtt = MqttSource(...); mqtt.connect()
while True:
    now = ticks_ms()
    mqtt.poll()                       # check_msg 非阻塞,更新 latest targets
    targets = tracker.update(mqtt.latest, now)
    fb = renderer.render(targets, now)
    led_out.show(fb)                  # gamma + MASTER + neopixel 推灯
    frame_pace(now, FPS)              # 维持 ~30 FPS
```

- **WiFi/MQTT 断线**:用 `umqtt.robust` 自动重连;断网期间**继续渲染**(走无人渐隐),绝不卡死
- **无人渐隐**:无存活目标 → 每帧亮度 ×DECAY(**[默认 0.9]**)直到全黑,而非硬灭
- **不放阻塞调用进主循环**(DSLamp 教训:卡死只能物理拔插)
- 可选看门狗 WDT 喂狗
- **供电保护**:additive 后 clamp + `MASTER` 上限,防满白拉爆电源

---

## 9. 模块划分(单一职责、可单测)

| 文件 | 职责 | 可否 CPython 单测 |
|---|---|---|
| `config.py` | 全部可调参数 + WiFi/MQTT 密钥 | — |
| `main.py` | 启动、WiFi、MQTT、主循环 | 否(硬件) |
| `mqtt_source.py` | umqtt.robust 订阅 + JSON 解析 → latest targets(非阻塞) | 解析部分可 |
| `geometry.py` | 极坐标→走廊坐标 + 标定仿射(纯函数) | **是** |
| `tracker.py` | 每目标 One-Euro 平滑、出现/消失/超时 | **是** |
| `renderer.py` | 目标 → 每灯浮点 (r,g,b) 帧缓冲(窗口高斯+expLUT,纯函数) | **是** |
| `led_out.py` | gamma LUT + 配色 + MASTER + neopixel 推灯 | 否(硬件) |

`geometry/tracker/renderer` 为纯函数,可在 PC 上用 CPython + 桩单测。

---

## 10. 测试策略

**主机侧(CPython 纯函数)**
- `geometry`:已知 (θ,r) → 断言 (px,py);两点标定解算正确
- `renderer`:喂单目标 → 断言高斯形状(峰值在 c、近窄远宽、能量单调)、多目标叠加 clamp、窗口边界
- `tracker`:出现淡入 / 超时淡出 / 单人选最近 / 抖动被平滑

**设备侧(台架)**
- 移动"假高斯"驱动灯条,验灯序(GRB)、gamma、电平、供电
- 订阅真实 MQTT,打印 latest targets 核对
- 现场走位,标定 + 调 σ/A 曲线

---

## 11. Bring-up / Workflow(推进顺序)

1. **台架点灯**:假高斯扫过灯条 → 验 GRB 灯序、gamma、电平、供电(先不接雷达/网络)
2. **联网 + MQTT**:S3 连 WiFi、订阅 topic、打印收到的 targets 核对格式
3. **几何 + 标定**:走到已知点采原始 (θ,r) → 解 `{OX,SX,OY,SY}` 写 config
4. **打通全链**:MQTT → geometry → tracker → renderer → led_out
5. **调曲线**:σ/A/配色/平滑/渐隐现场调(可选加串口在线调参)
6. **现场硬化**:走廊实测,长条补两端馈电,压 MASTER 定总电流,断网重连演练

---

## 12. 关键配置项(`config.py` 草案,值为 [默认])

```python
# 灯条
LED_PIN      = 8
LED_COUNT    = 180
COLOR_ORDER  = "GRB"
PITCH        = 1/60          # m/灯
FPS          = 30
MASTER       = 0.5           # 主亮度上限(控电流)
GAMMA        = 2.6

# 光斑
SIGMA_MIN, SIGMA_MAX = 1.5, 18.0   # 灯
AMP_NEAR,  AMP_FAR   = 1.0, 0.5
PY_MAX     = 2.0                    # 走廊宽 m(close 归一化)
COLOR_NEAR = (255,150,60)          # 暖(聚光)
COLOR_FAR  = (120,160,255)         # 冷(泛光)
MULTI      = False                 # 默认只亮最近一个
MAX_TARGETS= 3

# 标定(两点标定后填)
OX, SX, OY, SY = 0.0, 1.0, 0.0, 1.0

# 行为
TARGET_TIMEOUT = 800   # ms
DECAY          = 0.9   # 无人渐隐

# 网络
WIFI_SSID, WIFI_PASS = "", ""
MQTT_HOST, MQTT_PORT = "", 1883
MQTT_USER, MQTT_PASS = "", ""
MQTT_TOPIC = "radar/targets"
```

---

## 13. DSLamp 踩坑预防(复用你上次台灯经验)

- 颜色序 **GRB** 非 RGB,台架先验
- **不加 `if __name__ == "__main__"` 守卫**(开机会跳过 main)
- MQTT payload 精简(参考上次 BLE 状态瘦身)
- 主循环无阻塞调用(卡死只能物理拔插)
- WiFi 需配网/凭据(参考上次 ip 字段/配网页)
