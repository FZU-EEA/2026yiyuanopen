# 在 PC(CPython)上验证纯逻辑:geometry / renderer / tracker(不依赖硬件)
# 运行:python tests/test_pure.py
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "firmware"))

import config as cfg
import geometry
import tracker as trackmod
from renderer import Renderer
from led_out import apply_floor
from ble_source import parse_touches


def approx(a, b, eps=1e-6):
    return abs(a - b) <= eps


# ---- geometry ----
xr, yr = geometry.polar_to_local(0.0, 2.0)
assert approx(xr, 0.0) and approx(yr, 2.0), (xr, yr)
xr, yr = geometry.polar_to_local(90.0, 2.0)
assert approx(xr, 2.0) and abs(yr) < 1e-6, (xr, yr)

off, scale = geometry.solve_affine_1d(0.0, 0.0, 2.0, 3.0)
assert approx(scale, 1.5) and approx(off, 0.0), (off, scale)

# 真实路径:上游 radar 发笛卡尔 (x,y)。实测确认 x=左右(±,平行灯条)=灯条位置、y=深度(>0,垂直灯条)=远近
# OX/SX 随标定方案变化,下面全部用 cfg.CAL 动态算期望值,不硬编码米数/比例(标定改过好几版了,
# 教训是任何写死具体数值的断言,标定一变就得跟着改,不如直接引用 cfg.CAL 的值)
OX = cfg.CAL["OX"]
SX = cfg.CAL["SX"]
px, py = geometry.to_corridor({"x": 0.0, "y": 0.1}, cfg.CAL)
assert approx(px, OX) and approx(py, 0.1), (px, py)          # x=0→灯条中点; y=深度0.1m → 很近(聚焦)
px, py = geometry.to_corridor({"x": -2.0, "y": 4.0}, cfg.CAL)
assert approx(px, OX + SX * -2.0) and approx(py, 4.0), (px, py)   # x=-2→灯条左侧; y=深度4.0m → 远(泛光)
print("[geometry] ok")

# ---- mqtt CSV 解析(与上游 radar_mmwave 的 $M 帧对齐)----
from mqtt_source import parse_frame
d = parse_frame("$M,0.5,2.0,-0.1,-0.3,1.5,0.2,0,0,0")
assert len(d) == 2, d
assert approx(d[0]["x"], 0.5) and approx(d[0]["y"], 2.0) and approx(d[0]["v"], -0.1), d[0]
assert parse_frame("garbage") is None
assert parse_frame("$M,1,2") is None                   # 不足9个数→丢帧
# y=左右侧偏,合法为负(修复过的老bug:曾经误当"离墙距离必须>0"给丢弃)
d2 = parse_frame("$M,-4.0,-2.5,0.1,0,0,0,0,0,0")
assert len(d2) == 1 and approx(d2[0]["y"], -2.5), d2
assert parse_frame("$M,0,0,0,0,0,0,0,0,0") == []       # 全空槽
print("[mqtt] ok")

# ---- renderer ----
# 注意:render() 复用同一内部缓冲(设备端零分配),下面每次渲染后立即取标量快照,
# 不保留 fb 引用做跨帧比较。
r = Renderer(cfg)
# 灯条物理中点(直接算,不依赖具体标定方案——标定改了好几版,这个不该跟着变)
center_px = cfg.LED_COUNT * cfg.PITCH / 2.0
center_led = center_px / cfg.PITCH     # 对应的期望灯序


def spot(py, px=center_px):
    """渲染单目标,立即返回快照:(点亮宽度, 峰值灯序, 峰值亮度和)"""
    fb = r.render([{"px": px, "py": py, "alpha": 1.0}])
    lit = [i for i, c in enumerate(fb) if (c[0] + c[1] + c[2]) > 1.0]
    peak_i = 0
    peak_v = -1.0
    for i in range(len(fb)):
        s = fb[i][0] + fb[i][1] + fb[i][2]
        if s > peak_v:
            peak_v = s
            peak_i = i
    width = (lit[-1] - lit[0]) if lit else 0
    return width, peak_i, peak_v


near_w, near_peak_i, near_peak_v = spot(0.05)
far_w, far_peak_i, far_peak_v = spot(cfg.PY_MAX * 0.95)

assert far_w > near_w, ("far should be wider", near_w, far_w)          # 远=泛光更宽
assert abs(near_peak_i - center_led) <= 2, ("peak should be @strip center", near_peak_i, center_led)
assert near_peak_v > far_peak_v, ("near should be brighter", near_peak_v, far_peak_v)  # 近=聚光更亮
print("[renderer] ok  near_w=%d far_w=%d peak@%d near_v=%.0f far_v=%.0f"
      % (near_w, far_w, near_peak_i, near_peak_v, far_peak_v))

# ---- 超出灯条物理范围 → 夹到边缘 + 强制"最远"处理(边缘泛光,不是裁掉不显示)----
# 用 py=PY_MAX 精确(close=0)做基准,跟 out_of_range 强制的 close=0 严格对齐
# (上面 far_w/far_peak_v 用的是 PY_MAX*0.95, close=0.05,不是严格0,不能直接比)
true_far_w, _, true_far_peak_v = spot(cfg.PY_MAX)
lo_w, lo_peak_i, lo_peak_v = spot(0.05, px=-5.0)        # 远超左边界
hi_w, hi_peak_i, hi_peak_v = spot(0.05, px=10.0)        # 远超右边界(灯条长=LED_COUNT*PITCH,均远小于10m)
# sigma 很宽时高斯顶部平坦,exp 查表量化后允许几颗灯的容差(参照上面 near_peak_i 的 ±2 判法)
assert lo_peak_i <= 5, ("clamp near left edge", lo_peak_i)
assert hi_peak_i >= cfg.LED_COUNT - 6, ("clamp near right edge", hi_peak_i, cfg.LED_COUNT)
# 光斑被夹在边缘时,高斯窗口有一半会超出灯条物理长度被截断,
# 所以可见宽度应约为不受限时(true_far_w)的一半,而不是 near 那种窄亮聚焦
assert abs(lo_w - true_far_w / 2) <= 8 and abs(hi_w - true_far_w / 2) <= 8, \
    ("edge width ~= half of far width (clipped by strip boundary)", lo_w, hi_w, true_far_w)
assert approx(lo_peak_v, true_far_peak_v) and approx(hi_peak_v, true_far_peak_v), \
    ("out-of-range brightness == far(close=0) brightness", lo_peak_v, hi_peak_v, true_far_peak_v)
print("[renderer-edge] ok  超范围夹到边缘(左@%d 右@%d)并按最远泛光处理" % (lo_peak_i, hi_peak_i))

# ---- 多目标(cfg.MULTI=True 时应同时渲染多个人,不是只留最近一个)----
assert cfg.MULTI is True, "本次改动前提:MULTI 应为 True 才需要测这个"
far_px = center_px + 1.5   # 离中心足够远,两个光斑不会重叠糊成一坨
multi_fb = r.render([
    {"px": center_px, "py": 0.05, "alpha": 1.0},   # 近,应该聚焦明亮
    {"px": far_px, "py": 0.05, "alpha": 1.0},      # 也近,但在另一个位置
])
i1 = int(center_px / cfg.PITCH)
i2 = int(far_px / cfg.PITCH)
sum1 = sum(multi_fb[i1])
sum2 = sum(multi_fb[i2])
assert sum1 > 50 and sum2 > 50, ("两个目标都应可见,不能只剩一个", sum1, sum2)
# 两个位置之间(中点附近)应该基本是暗的,证明是两个独立光斑而不是混成一条
mid_i = (i1 + i2) // 2
assert sum(multi_fb[mid_i]) < min(sum1, sum2), ("中间应比两个峰暗(两个独立光斑)", sum(multi_fb[mid_i]), sum1, sum2)
print("[renderer-multi] ok  两个目标同时可见(led%d=%.0f, led%d=%.0f)" % (i1, sum1, i2, sum2))

# ---- tracker(就近匹配关联 + 淡入淡出;raw 无 id,靠 association 给稳定轨迹)----
tk = trackmod.Tracker(cfg)
raw = [{"x": 0.0, "y": 1.0, "v": 0.0}]
alphas = []
for t in range(0, 700, 33):
    out = tk.update(raw, t)
    assert len(out) == 1, ("single person should stay 1 track", len(out))
    alphas.append(out[0]["alpha"])
assert alphas[-1] > alphas[0] and approx(alphas[-1], 1.0), ("alpha rise->1", alphas)

# 缓慢移动(GATE 内)应保持同一条轨迹,不新增
out = tk.update([{"x": 0.3, "y": 1.0, "v": 0.0}], 733)
assert len(out) == 1, ("in-gate move keeps 1 track", out)

# 两个相距远的目标(左右位置差很大)→ 2 条轨迹
tk2 = trackmod.Tracker(cfg)
out2 = tk2.update([{"x": -1.0, "y": 0.0}, {"x": -1.0, "y": 3.0}], 0)
assert len(out2) == 2, ("two people -> 2 tracks", len(out2))

# 消失 → 超时后淡出到 0
faded = []
for t in range(733, 4200, 33):
    out = tk.update([], t)
    faded.append(out[0]["alpha"] if out else 0.0)
assert faded[-1] == 0.0, ("should fade to 0", faded[-5:])
print("[tracker] ok  fade-in->%.2f, assoc keeps id, fade-out->0" % alphas[-1])

# ---- led_out.apply_floor(保底亮度,不依赖硬件的纯函数)----
FLOOR = int(cfg.MIN_BRIGHTNESS * 255)   # 0.3*255=76
# 近乎全黑的暗色应被按比例放大到 floor,且保持色比(蓝仍最亮)
r, g, b = apply_floor(2, 3, 7, FLOOR)
assert max(r, g, b) == FLOOR, ("peak should hit floor exactly", r, g, b)
assert b >= g >= r, ("color ratio preserved (B originally largest)", r, g, b)
# 已经比 floor 亮的不受影响
assert apply_floor(200, 100, 50, FLOOR) == (200, 100, 50), "already bright enough, unchanged"
# 全暗(无目标)不应被强行点亮
assert apply_floor(0, 0, 0, FLOOR) == (0, 0, 0), "fully dark (no target) must stay off"
print("[led_out] ok  apply_floor(2,3,7)->%s  (floor=%d)" % (apply_floor(2, 3, 7, FLOOR), FLOOR))

# ---- ble_source.parse_touches(蓝牙触屏协议解析,不依赖硬件的纯函数)----
def _encode_touch(u, v):
    uu = min(65535, max(0, round(u * 65535)))
    vv = min(65535, max(0, round(v * 65535)))
    return bytes(((uu >> 8) & 0xFF, uu & 0xFF, (vv >> 8) & 0xFF, vv & 0xFF))


assert parse_touches(b"", cfg.MAX_TARGETS, cfg.X_SPAN, cfg.PY_MAX) == []       # 空数据不炸
assert parse_touches(bytes((0,)), cfg.MAX_TARGETS, cfg.X_SPAN, cfg.PY_MAX) == []  # 显式"0个触摸"

raw1 = bytes((1,)) + _encode_touch(0.0, 0.0)      # 左上角:最左(u=0→x=-X_SPAN/2) 最近(v=0→y=0)
d1 = parse_touches(raw1, cfg.MAX_TARGETS, cfg.X_SPAN, cfg.PY_MAX)
assert len(d1) == 1 and approx(d1[0]["x"], -cfg.X_SPAN / 2.0, eps=1e-2) and approx(d1[0]["y"], 0.0, eps=1e-3), d1

raw2 = bytes((1,)) + _encode_touch(1.0, 1.0)      # 右下角:最右(u=1→x=+X_SPAN/2) 最远(v=1→y=PY_MAX)
d2 = parse_touches(raw2, cfg.MAX_TARGETS, cfg.X_SPAN, cfg.PY_MAX)
assert len(d2) == 1 and approx(d2[0]["x"], cfg.X_SPAN / 2.0, eps=1e-2), d2   # x=+X_SPAN/2 → 灯条右端
assert approx(d2[0]["y"], cfg.PY_MAX, eps=1e-2), d2   # y=深度=PY_MAX → 最远

# 两指同时触摸 → 两个检测,数量超过 MAX_TARGETS 会被截断
raw3 = bytes((2,)) + _encode_touch(0.2, 0.3) + _encode_touch(0.8, 0.1)
d3 = parse_touches(raw3, cfg.MAX_TARGETS, cfg.X_SPAN, cfg.PY_MAX)
assert len(d3) == 2, d3
print("[ble_source] ok  单指(x=%.2f,y=%.2f)/双指 解析正确,越界数据不炸" % (d1[0]["x"], d1[0]["y"]))

print("\nALL PURE TESTS PASSED")
