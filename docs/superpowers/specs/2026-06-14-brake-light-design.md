# 设计:高G刹车红灯（UniKnect F413 + 200U 骑行头盔）

- 日期：2026-06-14
- 设备：NUCLEO-F413ZH（定制 MicroPython）+ UniKnect Gen1-PRO（EC200U）骑行头盔集成设备
- 相关代码：`uniknect-ec200u/f413-200u-bringup-20260613/device-code/`（`main.py` / `ws2812_light.py` / 新增 `brake_detect.py`）

## 1. 目标

头盔作为集成"通信 + 环境监测 + 运动检测"设备。新增**刹车灯**行为：检测到**高G减速（急刹）**时，把 WS2812 灯条点成**纯红、最大亮度、常亮**，给后方提示；减速结束后保持一小段余晖再灭。

## 2. 硬件现状（约束）

- 实物只有**一条 WS2812 灯条，接在 G8（PG8）**，平时作转向灯（琥珀色，`ws2812_light.py` 中 `LEFT`）。
- 加速度计 **LIS2DH12 在 I2C(1) @ 0x19**，已可用（`main.py` 的 `imu` 对象，`imu.acceleration` 返回 (x,y,z) m/s²，静止合力 ≈ 9.81）。
- 头灯 G7 为 GPIO 开关；右灯条未接。
- 灯控原协议：BLE 0xFFE2 收 `210,head,left,right,211`。
- I2C 是 F413 本地总线，与 EC200U AT 通路无关，可较快轮询。

## 3. 需求（已确认）

| 项 | 决定 |
|---|---|
| 红灯载体 | **复用 G8 灯条**：刹车时整条置 `(255,0,0)` 最大亮度常亮；平时仍作转向。**刹车优先覆盖转向**。 |
| 触发判据 | 加速度对 1g 的**偏离幅度** `|动态加速度| ≥ 0.5g`（≈4.9 m/s²），朝向无关。 |
| 灭灯 | 减速结束（掉回阈值下）后**保持 ~1.5s** 再灭（尾灯余晖）。 |

## 4. 架构（三个隔离单元）

```
[main.py 100ms 灯光tick]
   读 imu.acceleration (x,y,z)  ──►  [brake_detect.BrakeDetector.update()]  ──► bool active
                                                                                  │
                                                          ws2812_light.set_brake(active)
                                                                                  │
                                              [ws2812_light tick] active? G8=纯红255 : 原转向逻辑
```

- **`brake_detect.py`（新增，纯逻辑、无硬件依赖）**：输入加速度样本 + 时间戳，输出"刹车 on/off"。可在 PC 上单元测试。
- **`ws2812_light.py`（改）**：新增 `set_brake(on)`；渲染时 `on` → G8 纯红 255 常亮（覆盖转向），`off` → 恢复原 LEFT 转向渲染。
- **`main.py`（改）**：在已有 `LIGHT_TICK_MS=100` 节拍里读加速度 → 喂 detector → `set_brake()`。

各单元接口清晰：detector 只懂数学、light 只懂渲染、main 只做串接。

## 5. 刹车检测算法（`brake_detect.py`）

朝向无关，靠"动态加速度幅度"：

1. **重力基线** `g_vec`：慢速 EMA（τ≈2s）跟踪重力方向。首样本直接 seed。`α = dt/τ ≈ 0.1/2 = 0.05`。
2. **动态加速度** `d = a − g_vec`，`mag = sqrt(dx²+dy²+dz²)`。
3. **冻结基线**：当 `mag ≥ FREEZE(0.3g≈2.9)` 时**不更新** EMA，防止长急刹把基线带偏导致 `mag` 衰减。
4. **触发**：`mag ≥ BRAKE(0.5g≈4.9)` 且**持续 ≥ SUSTAIN(120ms)** → `active=True`（滤掉单次颠簸）。
5. **释放**：`mag` 掉回 BRAKE 以下后，距"最后一次超阈"过了 `HOLD(1500ms)` → `active=False`；其间再超阈则刷新。

常量（device 顶部可调）：`G=9.81`、`BRAKE_G=0.5`、`FREEZE_G=0.3`、`SUSTAIN_MS=120`、`HOLD_MS=1500`、`EMA_ALPHA=0.05`、采样 dt=`LIGHT_TICK_MS=100`。

API（建议）：
```python
class BrakeDetector:
    def __init__(self, g=9.81, brake_g=0.5, freeze_g=0.3,
                 sustain_ms=120, hold_ms=1500, ema_alpha=0.05): ...
    def update(self, ax, ay, az, now_ms):  # -> bool active
        ...
```
（MicroPython 兼容：不用 f-string / 类型注解；用 `utime.ticks_diff` 比较时间。）

## 6. 渲染（`ws2812_light.py`）

- 模块级 `_brake_on`，`set_brake(on)` 设标志。
- 左灯条渲染处：`_brake_on` 为真 → 整条 `(255,0,0)`（满 255，**不走**转向那个 `BRIGHTNESS=48` 缩放）、常亮、不闪；为假 → 走原 LEFT 转向逻辑。
- 刹车结束后自动恢复 BLE 命令设定的转向状态。

## 7. 容错

- 读加速度失败 / `i2c_is_unhealthy()` → 跳过该 tick（不喂 detector、不误触发）；连续无数据时 HOLD 自然超时灭灯。
- `imu` 为 None（未接/未初始化）→ 刹车功能静默禁用，不影响其它。
- detector 对异常输入（NaN/None）防御性跳过。

## 8. 功耗提醒

18 颗 WS2812 全红 255 ≈ 360mA。需确认灯条供电余量（当前该条能正常点亮，预期 OK）。非阻断项，实测留意。

## 9. 测试

- **PC 单测**（`brake_detect.py` 纯逻辑）：合成序列——静止(0,0,9.81) → 急刹(x 叠加 5 m/s² 持续 300ms) → 恢复；断言 active 在 ~120ms 后置真、减速停后 ~1.5s 置假；单次 50ms/6 m/s² 颠簸**不触发**；缓慢倾斜不触发。
- **设备验证**：部署 + 复位，手持板子做一次明显"急停"动作（沿水平方向猛减速）→ G8 变纯红、维持 ~1.5s 余晖后恢复；轻晃不触发。

## 10. 不做（YAGNI）

- 不通过 BLE 上报刹车状态（后续可加）。
- 不做阈值的运行时远程配置。
- 不加专用后置红灯条（复用 G8）。
- 不区分"刹车"与"碰撞/摔车"（仅按幅度，统一点红）。

## 11. 验收标准

1. 急刹（≥0.5g 持续 ≥120ms）→ G8 在 ~0.1-0.2s 内变纯红满亮常亮。
2. 减速结束后保持 ~1.5s 再灭，随后恢复原转向/熄灭状态。
3. 日常颠簸、缓慢倾斜、转弯不误触发（合理范围内）。
4. 刹车功能不影响 4G/TCP/GNSS/BLE/音频/转向既有功能。
5. `brake_detect.py` 通过 PC 单元测试。
