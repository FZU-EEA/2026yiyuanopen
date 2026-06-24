# 高G刹车红灯 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 检测高G急刹（LIS2DH12 加速度对重力基线的偏离 ≥0.5g 持续 ≥120ms），把 G8 的 WS2812 灯条点成纯红最大亮度常亮，减速停后保持 1.5s 再灭；刹车优先于转向。

**Architecture:** 纯逻辑检测器 `brake_detect.py`（PC 可单测）+ `ws2812_light.py` 增加按颜色渲染与 `set_brake()` 覆盖 + `main.py` 在主线程 100ms 灯光节拍里读加速度喂检测器。因 IMU 读取原本在 upload 线程、灯光渲染在主线程，新增主线程 IMU 读会与 upload 线程争用 I2C，故引入 `i2c_lock` 串行化所有 I2C 设备读取。

**Tech Stack:** 定制 MicroPython（NUCLEO-F413ZH）、`machine`（I2C/bitstream）、`_thread`；PC 端 CPython + pytest（仅测纯逻辑）。

**源目录（可部署）：** `E:\2026socchina\200U_in_test\code\`（部署工具 `..\deploy_f413.py`，控制台口当前 **COM49**，会变）。

---

## File Structure

| 文件 | 责任 | 动作 |
|---|---|---|
| `code/brake_detect.py` | 纯逻辑刹车检测器（无硬件/时间依赖，dt 驱动） | 新建 |
| `tests/test_brake_detect.py` | PC 端 pytest 单测 | 新建 |
| `code/ws2812_light.py` | 灯条渲染：改为按 RGB 渲染 + `set_brake()` 红色覆盖 | 改 |
| `code/main.py` | `i2c_lock` 串行化 I2C + `tick_brake_light()` + 主循环接线 | 改 |

接口约定（贯穿全计划，命名固定）：
- `brake_detect.BrakeDetector(g=9.81, brake_g=0.5, freeze_g=0.3, sustain_ms=120, hold_ms=1500, ema_alpha=0.05)`
- `BrakeDetector.update(ax, ay, az, dt_ms) -> bool`（dt_ms = 距上次调用的毫秒，调用方用 `utime.ticks_diff` 算，规避 ticks 回绕）
- `ws2812_light.set_brake(on)`：只置标志，渲染在 `tick()` 内做
- `main.tick_brake_light()`：主线程每 100ms 调

---

## Task 1: brake_detect.py（纯逻辑）+ PC 单测（TDD）

**Files:**
- Create: `E:\2026socchina\200U_in_test\code\brake_detect.py`
- Test: `E:\2026socchina\200U_in_test\tests\test_brake_detect.py`

- [ ] **Step 1: 写失败测试**

Create `E:\2026socchina\200U_in_test\tests\test_brake_detect.py`:

```python
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "code"))
from brake_detect import BrakeDetector

G = 9.81
DT = 100  # ms per step


def feed(det, ax, ay, az, steps):
    out = False
    for _ in range(steps):
        out = det.update(ax, ay, az, DT)
    return out


def test_first_sample_seeds_and_no_trigger():
    det = BrakeDetector()
    assert det.update(0.0, 0.0, G, DT) is False


def test_rest_never_triggers():
    det = BrakeDetector()
    assert feed(det, 0.0, 0.0, G, 50) is False


def test_hard_brake_triggers_after_sustain():
    det = BrakeDetector()
    feed(det, 0.0, 0.0, G, 20)              # settle baseline at rest
    assert det.update(5.0, 0.0, G, DT) is False   # 1st over-sample: 100ms < 120
    assert det.update(5.0, 0.0, G, DT) is True    # 2nd: 200ms >= 120 -> active


def test_single_sample_bump_does_not_trigger():
    det = BrakeDetector()
    feed(det, 0.0, 0.0, G, 20)
    assert det.update(6.0, 0.0, G, DT) is False   # one 100ms spike < 120 sustain
    assert det.update(0.0, 0.0, G, DT) is False   # back to rest, counter reset


def test_brake_holds_then_releases_after_hold():
    det = BrakeDetector()
    feed(det, 0.0, 0.0, G, 20)
    feed(det, 5.0, 0.0, G, 3)               # active
    # below threshold; must stay on through ~1.4s, off after 1.5s
    assert feed(det, 0.0, 0.0, G, 13) is True     # 1300ms < 1500
    assert feed(det, 0.0, 0.0, G, 3) is False     # >1500ms total -> released


def test_slow_tilt_does_not_trigger():
    det = BrakeDetector()
    det.update(0.0, 0.0, G, DT)
    # rotate gravity from +Z to +X in 200 small steps; EMA tracks it
    triggered = False
    for i in range(1, 201):
        f = i / 200.0
        ax = G * f
        az = G * (1.0 - f)
        if det.update(ax, 0.0, az, DT):
            triggered = True
    assert triggered is False
```

- [ ] **Step 2: 跑测试确认失败**

Run: `python -m pytest E:\2026socchina\200U_in_test\tests\test_brake_detect.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'brake_detect'`

- [ ] **Step 3: 写最小实现**

Create `E:\2026socchina\200U_in_test\code\brake_detect.py`:

```python
# -*- coding: UTF-8 -*-
# Orientation-independent hard-braking detector for the helmet brake light.
# Pure logic: NO hardware / time imports. Caller passes accel samples + dt_ms.
# MicroPython- and CPython-compatible (no f-strings, no type annotations).

DEF_G = 9.81


class BrakeDetector(object):
    def __init__(self, g=DEF_G, brake_g=0.5, freeze_g=0.3,
                 sustain_ms=120, hold_ms=1500, ema_alpha=0.05):
        self.brake_thresh = brake_g * g
        self.freeze_thresh = freeze_g * g
        self.sustain_ms = sustain_ms
        self.hold_ms = hold_ms
        self.alpha = ema_alpha
        self._bx = None
        self._by = None
        self._bz = None
        self._over_ms = 0
        self._below_ms = 0
        self._active = False

    def reset(self):
        self._bx = None
        self._by = None
        self._bz = None
        self._over_ms = 0
        self._below_ms = 0
        self._active = False

    def update(self, ax, ay, az, dt_ms):
        # seed gravity baseline on first sample
        if self._bx is None:
            self._bx = ax
            self._by = ay
            self._bz = az
            return self._active
        dx = ax - self._bx
        dy = ay - self._by
        dz = az - self._bz
        mag = (dx * dx + dy * dy + dz * dz) ** 0.5
        # track gravity slowly, but FREEZE during dynamic events so the
        # baseline does not absorb a sustained brake.
        if mag < self.freeze_thresh:
            a = self.alpha
            self._bx = self._bx + (ax - self._bx) * a
            self._by = self._by + (ay - self._by) * a
            self._bz = self._bz + (az - self._bz) * a
        if mag >= self.brake_thresh:
            self._over_ms = self._over_ms + dt_ms
            self._below_ms = 0
            if self._over_ms >= self.sustain_ms:
                self._active = True
        else:
            self._over_ms = 0
            if self._active:
                self._below_ms = self._below_ms + dt_ms
                if self._below_ms >= self.hold_ms:
                    self._active = False
        return self._active
```

- [ ] **Step 4: 跑测试确认通过**

Run: `python -m pytest E:\2026socchina\200U_in_test\tests\test_brake_detect.py -v`
Expected: PASS（6 passed）

- [ ] **Step 5: 提交**

```bash
cd /e/2026socchina/200U_in_test
git -C /e/2026socgit status   # 注意:2026socchina 不是 git 仓库;源在此,版本化副本在 socgit(见 Task 5)
```
说明：`E:\2026socchina\200U_in_test` 非 git 仓库（工作区）。本任务先在工作区落地+本地测过；版本化提交统一在 Task 5（同步进 `E:\2026socgit` 后一次性 commit）。本步骤仅确认测试通过、无需 commit。

---

## Task 2: ws2812_light.py — 按 RGB 渲染 + set_brake 红色覆盖

**Files:**
- Modify: `E:\2026socchina\200U_in_test\code\ws2812_light.py`

把"开/关布尔 → 黄色"的渲染改成"按 RGB 渲染"，新增刹车红覆盖。无 pytest（硬件渲染），用设备 REPL 验证。

- [ ] **Step 1: 加常量与状态（模块顶部，紧接 `WS2812B_TIMING_NS` 行后）**

在 `BLINK_MS = 500` / `WS2812B_TIMING_NS = (400, 850, 800, 450)` 附近增加：

```python
BRAKE_RGB = (255, 0, 0)   # 刹车:纯红、最大亮度(不经 BRIGHTNESS 缩放)
```

把状态区的 `_last_left_on / _last_right_on` 改为按颜色去重，并加刹车标志。将：

```python
_last_left_on = None
_last_right_on = None
_last_head_on = None
```
替换为：
```python
_last_left_rgb = None
_last_right_rgb = None
_last_head_on = None
_brake_on = False
```

- [ ] **Step 2: 颜色字节助手 + 按 RGB 的 strip 写入器**

将现有 `_to_grb_bytes(on)` 函数整体替换为按 RGB：

```python
def _grb_bytes(rgb):
    red, green, blue = rgb
    data = bytearray()
    for _ in range(STRIP_LED_COUNT):
        data.append(green)
        data.append(red)
        data.append(blue)
    return data
```

将 `_make_strip(pin, label)` 内两处 `def write(on):` 改为按 rgb：

```python
def _make_strip(pin, label):
    try:
        import neopixel
        strip = neopixel.NeoPixel(pin, STRIP_LED_COUNT)

        def write(rgb):
            for index in range(STRIP_LED_COUNT):
                strip[index] = rgb
            strip.write()

        _log(label, "driver=neopixel")
        return write
    except Exception:
        pass

    if not hasattr(machine, "bitstream"):
        raise RuntimeError("{} no neopixel or machine.bitstream".format(label))

    def write(rgb):
        machine.bitstream(pin, 0, WS2812B_TIMING_NS, _grb_bytes(rgb))

    _log(label, "driver=machine.bitstream")
    return write
```

`_color(on)` 保持不变（返回缩放后的黄色或 `OFF_RGB`），它现在产出的是 RGB 元组，正好喂给新写入器。

- [ ] **Step 3: 左右写入器改为按 RGB 去重**

将 `_write_left` / `_write_right` 替换为：

```python
def _write_left(rgb):
    global _last_left_rgb
    if _left_strip is None:
        return
    if _last_left_rgb == rgb:
        return
    _left_strip(rgb)
    _last_left_rgb = rgb


def _write_right(rgb):
    global _last_right_rgb
    if _right_strip is None:
        return
    if _last_right_rgb == rgb:
        return
    _right_strip(rgb)
    _last_right_rgb = rgb
```

`_write_head(on)` 不变（GPIO）。`init()` 内把 `_last_left_on = None` / `_last_right_on = None` 两行改为 `_last_left_rgb = None` / `_last_right_rgb = None`（连同已有的 `global` 声明里同名变量一并改名）。

- [ ] **Step 4: set_brake + tick 刹车覆盖 + off 用 RGB**

新增（放在 `tick()` 之前）：

```python
def set_brake(on):
    global _brake_on
    _brake_on = bool(on)
```

将 `tick()` 替换为：

```python
def tick():
    if not _ready:
        return False

    now = _ticks_ms()
    blink = _blink_on(now)
    _write_head(_state["head"])
    if _brake_on:
        _write_left(BRAKE_RGB)            # 刹车优先:整条纯红常亮
    else:
        _write_left(_color(_state["left"] and blink))
    _write_right(_color(_state["right"] and blink))
    return True
```

将 `off()` 内 `_write_left(0)` / `_write_right(0)` 改为 `_write_left(OFF_RGB)` / `_write_right(OFF_RGB)`（`_write_head(0)` 不变）。

- [ ] **Step 5: 设备验证（REPL 手动）**

部署本文件并抢 REPL 手测（无 pytest）：

```bash
cd /e/2026socchina/200U_in_test
python deploy_f413.py E:\\2026socchina\\200U_in_test\\code ws2812_light.py
```
然后抢 REPL（或用 `run_test.py` 复位）后在 REPL 执行：
```python
import ws2812_light as w
w.init()
w.set_brake(True); w.tick()    # 期望: G8 整条纯红、满亮、常亮
w.set_brake(False); w.tick()   # 期望: G8 熄灭(无转向命令时)
```
Expected: `set_brake(True)+tick()` → G8 纯红满亮；`set_brake(False)+tick()` → 熄灭。
（commit 见 Task 5。）

---

## Task 3: main.py — i2c_lock 串行化 + tick_brake_light + 接线

**Files:**
- Modify: `E:\2026socchina\200U_in_test\code\main.py`

> 背景：`read_sensors()`（含 `imu.acceleration`）在 **upload 线程** 跑；刹车读 IMU 在 **主线程**。两线程共用 `i2c_bus` → 必须用锁串行化，否则总线撞车/挂死。

- [ ] **Step 1: 新增 i2c_lock 与刹车检测器全局**

在全局区（`i2c_fail_counts={'heart':0,'imu':0,'aht':0}` 那行后）增加：

```python
i2c_lock=_thread.allocate_lock()
_brake_detector=None
_brake_last_ms=0
```
（`_thread` 已在文件顶部 import。）

- [ ] **Step 2: 给 read_sensors 的 I2C 读加锁**

将 `read_sensors()` 中这段（imu/aht 读取）：

```python
    if time.ticks_diff(now,last_i2c_sensor_ms)>=I2C_SENSOR_INTERVAL_MS:
        last_i2c_sensor_ms=now
        if imu:
            try:
                ax,ay,az=imu.acceleration
                _record_i2c_success('imu')
            except Exception as e:
                _record_i2c_failure('imu',e,I2C_OTHER_FAIL_LIMIT)
        if aht:
            try:
                t=aht.temperature
                h=aht.relative_humidity
                _record_i2c_success('aht')
            except Exception as e:
                _record_i2c_failure('aht',e,I2C_OTHER_FAIL_LIMIT)
```
替换为（外层加 `i2c_lock`）：
```python
    if time.ticks_diff(now,last_i2c_sensor_ms)>=I2C_SENSOR_INTERVAL_MS:
        last_i2c_sensor_ms=now
        i2c_lock.acquire()
        try:
            if imu:
                try:
                    ax,ay,az=imu.acceleration
                    _record_i2c_success('imu')
                except Exception as e:
                    _record_i2c_failure('imu',e,I2C_OTHER_FAIL_LIMIT)
            if aht:
                try:
                    t=aht.temperature
                    h=aht.relative_humidity
                    _record_i2c_success('aht')
                except Exception as e:
                    _record_i2c_failure('aht',e,I2C_OTHER_FAIL_LIMIT)
        finally:
            i2c_lock.release()
```

- [ ] **Step 3: 给 read_heart_sensor 的 I2C 段加锁**

在 `read_heart_sensor()` 中，将 `try:`（`heart_sensor.check()` 起）到其 `except Exception as e:` 块外层包上锁。把：

```python
    try:
        heart_sensor.check()
        _record_i2c_success('heart')
```
改为：
```python
    i2c_lock.acquire()
    try:
        heart_sensor.check()
        _record_i2c_success('heart')
```
并在该函数末尾的 `except` 块之后追加 `finally` 释放——即把结尾：
```python
    except Exception as e:
        heart_bpm=0
        _record_i2c_failure('heart',e,I2C_MAX30102_FAIL_LIMIT)
        _heart_debug("error:"+str(e),heart_ir,False,heart_bpm)
```
改为：
```python
    except Exception as e:
        heart_bpm=0
        _record_i2c_failure('heart',e,I2C_MAX30102_FAIL_LIMIT)
        _heart_debug("error:"+str(e),heart_ir,False,heart_bpm)
    finally:
        i2c_lock.release()
```

- [ ] **Step 4: 给 recover_i2c_sensors 的总线重建加锁**

在 `recover_i2c_sensors()` 中，将：
```python
    try:
        i2c_bus=machine.I2C(1,freq=I2C_FREQ)
    except Exception as e:
        print("[I2C] bus recreate failed:",e)
        return False
    i2c_fail_counts={'heart':0,'imu':0,'aht':0}
    _init_i2c_sensors(i2c_bus)
```
替换为：
```python
    i2c_lock.acquire()
    try:
        try:
            i2c_bus=machine.I2C(1,freq=I2C_FREQ)
        except Exception as e:
            print("[I2C] bus recreate failed:",e)
            return False
        i2c_fail_counts={'heart':0,'imu':0,'aht':0}
        _init_i2c_sensors(i2c_bus)
    finally:
        i2c_lock.release()
```

- [ ] **Step 5: 初始化检测器（init_light_control 内）**

在 `init_light_control()` 成功分支（`print("WS2812 light ready:",ws2812_light_ready)` 之后）增加：

```python
        global _brake_detector,_brake_last_ms
        try:
            import brake_detect
            _brake_detector=brake_detect.BrakeDetector()
            _brake_last_ms=time.ticks_ms()
            print("Brake detector ready")
        except Exception as e:
            _brake_detector=None
            print("Brake detector init failed:",e)
```
（注意把 `global` 放在函数体已有 `global ws2812_light,ws2812_light_ready` 那行旁边/合并：改成 `global ws2812_light,ws2812_light_ready,_brake_detector,_brake_last_ms`，函数内不要重复 `global`。）

- [ ] **Step 6: 新增 tick_brake_light()**

紧接 `tick_light_control()` 之后新增：

```python
def tick_brake_light():
    global _brake_last_ms
    if (not LIGHT_CONTROL_ENABLED) or (not ws2812_light_ready) or ws2812_light is None:
        return
    if imu is None or _brake_detector is None or i2c_is_unhealthy():
        return
    i2c_lock.acquire()
    try:
        ax,ay,az=imu.acceleration
    except Exception:
        return
    finally:
        i2c_lock.release()
    now=time.ticks_ms()
    dt=time.ticks_diff(now,_brake_last_ms)
    _brake_last_ms=now
    if dt<=0 or dt>2000:        # 跳过首拍/异常间隔
        return
    try:
        active=_brake_detector.update(ax,ay,az,dt)
        ws2812_light.set_brake(active)
    except Exception as e:
        print("brake tick err:",e)
```
注意：`ax,ay,az` 在 `try` 内赋值、`finally` 释放锁后再使用——若读失败（走了 `except: return`），不会用到未定义值。

- [ ] **Step 7: 主循环接线（两处）**

正常主循环（`main()` 内）将：
```python
            poll_light_commands()
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
```
改为：
```python
            poll_light_commands()
            tick_brake_light()
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
```

诊断 `no_ble` 循环（`run_diag_mode()` 内）将：
```python
        while running:
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
```
改为：
```python
        while running:
            tick_brake_light()
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
```

- [ ] **Step 8: 兼容性自检**

Run: `python E:\2026socchina\200U_in_test\scripts\check_quecpython_compat.py E:\2026socchina\200U_in_test\code` （若该检查器适用本定制 MicroPython；不适用则跳过并说明）
若无该检查器：人工核对新增代码无 f-string、无类型注解、无 walrus。
（commit 见 Task 5。）

---

## Task 4: 部署 + 设备端端到端验证

**Files:** 无（部署既有改动）

- [ ] **Step 1: 部署三个文件**

```bash
cd /e/2026socchina/200U_in_test
python deploy_f413.py E:\\2026socchina\\200U_in_test\\code brake_detect.py ws2812_light.py main.py
```
Expected: 三个文件 `local=N device=N OK`。

- [ ] **Step 2: 复位并抓启动日志**

```bash
python run_test.py 60 E:\\2026socchina\\200U_in_test\\runtime_brake_boot.log
```
Expected 日志含：`WS2812 light ready: True`、`Brake detector ready`、`advertising name=200helmet`、`SEND OK`（既有功能不受影响）。

- [ ] **Step 3: 触发刹车手测**

设备运行中，手持板子（或头盔）做一次明显的"急停/猛减速"动作（沿水平方向快速制动）。
Expected: G8 灯条**立即变纯红满亮**，动作停止后**保持 ~1.5s** 再恢复（熄灭或回到转向状态）。

- [ ] **Step 4: 误触发与共存检查**

- 轻晃、缓慢倾斜、平移走动：G8 **不**变红（或仅在确实 ≥0.5g 急动作时短亮）。
- 同步确认日志仍有 `SEND OK`（TCP）、BLE 广播、GNSS、心率读数正常 —— 刹车功能未拖垮既有任务。
Expected: 无明显误触发；既有功能全部正常。

- [ ] **Step 5: BLE 转向共存（可选）**

从 PC 发左转灯控（如 `blefull.exe <当前广播地址> "210,0,1,0,211"`），G8 黄色闪；随后做急刹动作 → 刹车红**覆盖**黄闪；刹车释放后回到黄闪。
Expected: 刹车优先于转向，释放后恢复。

---

## Task 5: 同步进 git 仓库并提交

**Files:**
- Copy → `E:\2026socgit\uniknect-ec200u\f413-200u-bringup-20260613\device-code\`（brake_detect.py / ws2812_light.py / main.py）
- Copy → `E:\2026socgit\uniknect-ec200u\f413-200u-bringup-20260613\tests\test_brake_detect.py`

- [ ] **Step 1: 复制改动文件到仓库归档**

```bash
SRC=/e/2026socchina/200U_in_test
DST=/e/2026socgit/uniknect-ec200u/f413-200u-bringup-20260613
cp "$SRC/code/brake_detect.py" "$DST/device-code/"
cp "$SRC/code/ws2812_light.py" "$DST/device-code/"
cp "$SRC/code/main.py" "$DST/device-code/"
mkdir -p "$DST/tests"
cp "$SRC/tests/test_brake_detect.py" "$DST/tests/"
```

- [ ] **Step 2: PC 测试在仓库副本也跑通（防止只在工作区对）**

Run: `python -m pytest /e/2026socchina/200U_in_test/tests/test_brake_detect.py -v`
Expected: PASS（6 passed）。

- [ ] **Step 3: 提交**

```bash
cd /e/2026socgit
git add uniknect-ec200u/f413-200u-bringup-20260613/device-code uniknect-ec200u/f413-200u-bringup-20260613/tests docs/superpowers/plans/2026-06-14-brake-light.md
git commit -F - <<'EOF'
feat(uniknect-ec200u): high-G brake red-light on G8 strip

- brake_detect.py: orientation-independent detector (|accel-gravity| >= 0.5g,
  120ms sustain, 1.5s release hold), dt-driven, PC unit-tested.
- ws2812_light.py: RGB-based strip render + set_brake() red override on G8.
- main.py: i2c_lock serializes IMU/AHT/heart reads across upload+main threads;
  tick_brake_light() reads accel on the 100ms light tick and drives brake.
- tests/test_brake_detect.py: 6 pytest cases (sustain/hold/bump/slow-tilt).

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>
EOF
git log --oneline -1
```
Expected: 提交成功。

---

## Self-Review

**Spec coverage（逐条对 `2026-06-14-brake-light-design.md`）：**
- §3 G8 变纯红 → Task 2（`BRAKE_RGB=(255,0,0)`，`tick()` 刹车覆盖）✓
- §3 ≥0.5g 触发 / §5 算法（EMA 基线、冻结、sustain 120ms、hold 1500ms）→ Task 1（`brake_detect.py` + 6 测试）✓
- §3 减速停后 1.5s → Task 1 hold + 测试 `test_brake_holds_then_releases_after_hold` ✓
- §4 三单元划分 → Task 1/2/3 ✓
- §6 红用满 255 不缩放 → `BRAKE_RGB` 不经 `_dim` ✓
- §7 容错（I2C 失败跳过、IMU 缺失禁用）→ Task 3 `tick_brake_light` 守卫 ✓
- §9 测试（PC 单测 + 设备验证）→ Task 1 + Task 4 ✓
- **新增（spec 未覆盖、计划补上）**：跨线程 I2C 竞争 → `i2c_lock` 串行化（Task 3 Step 2-4、Step 6）。

**Placeholder 扫描：** 无 TBD/TODO；每个改动均给出完整代码。Task 3 Step 8 的兼容检查器为"若适用"——已给出人工核对替代，非占位。

**类型/命名一致：** `BrakeDetector.update(ax,ay,az,dt_ms)`、`set_brake(on)`、`tick_brake_light()`、`i2c_lock`、`_brake_detector`、`_brake_last_ms`、`BRAKE_RGB`、`_last_left_rgb/_last_right_rgb` 全计划一致。

**风险点（实现时留意）：** ws2812_light.py 的去重变量改名（`_last_left_on→_last_left_rgb`）需把所有引用（`init()`/`_write_left`/`_write_right`）一并改到，漏改会 NameError；Task 2 Step 1/3 已覆盖。
