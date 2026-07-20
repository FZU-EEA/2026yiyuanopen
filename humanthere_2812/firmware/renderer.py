# 目标 → 每灯浮点 (r,g,b) 帧缓冲。窗口高斯 + exp 查表,纯函数,可 CPython 单测
import math

_LUT_N = 256
_LUT_MAX = 6.0
_EXP = [math.exp(-(_LUT_MAX * i / _LUT_N)) for i in range(_LUT_N)]


def _exp_neg(e):
    """exp(-e), e>=0;查表,e>=6 直接归零(exp(-6)≈0.0025 可忽略)"""
    if e >= _LUT_MAX:
        return 0.0
    return _EXP[int(e / _LUT_MAX * _LUT_N)]


def _clamp01(v):
    if v < 0.0:
        return 0.0
    if v > 1.0:
        return 1.0
    return v


def hsv_to_rgb(h, s, v):
    """h: 0..360度, s,v: 0..1 → (r,g,b) 0..255。手写(不依赖 colorsys,MicroPython 无此库)。"""
    h = h % 360.0
    c = v * s
    x = c * (1.0 - abs((h / 60.0) % 2.0 - 1.0))
    m = v - c
    if h < 60.0:
        r1, g1, b1 = c, x, 0.0
    elif h < 120.0:
        r1, g1, b1 = x, c, 0.0
    elif h < 180.0:
        r1, g1, b1 = 0.0, c, x
    elif h < 240.0:
        r1, g1, b1 = 0.0, x, c
    elif h < 300.0:
        r1, g1, b1 = x, 0.0, c
    else:
        r1, g1, b1 = c, 0.0, x
    return ((r1 + m) * 255.0, (g1 + m) * 255.0, (b1 + m) * 255.0)


class Renderer:
    def __init__(self, cfg):
        self.n = cfg.LED_COUNT
        self.pitch = cfg.PITCH
        self.sig_min = cfg.SIGMA_MIN
        self.sig_max = cfg.SIGMA_MAX
        self.amp_near = cfg.AMP_NEAR
        self.amp_far = cfg.AMP_FAR
        self.py_max = cfg.PY_MAX
        self.hue_near = cfg.HUE_NEAR
        self.hue_far = cfg.HUE_FAR
        self.sat = cfg.SAT
        self.multi = cfg.MULTI
        self._fb = [[0.0, 0.0, 0.0] for _ in range(self.n)]

    def render(self, tracks):
        """tracks: [{"px","py","alpha"}] → 每灯 [r,g,b] 线性 0..255(+叠加, 未 clamp)。
        注意:返回的是复用的内部缓冲(设备端零分配),下一帧会被覆写;
        需跨帧比较请自行拷贝。设备端 render→show 立即消费,无影响。"""
        fb = self._fb
        for i in range(self.n):
            c = fb[i]
            c[0] = 0.0
            c[1] = 0.0
            c[2] = 0.0
        if not tracks:
            return fb
        if not self.multi:
            best = None
            for t in tracks:
                if best is None or t["py"] < best["py"]:
                    best = t
            tracks = [best]
        for t in tracks:
            self._draw(fb, t)
        return fb

    def _draw(self, fb, t):
        n = self.n
        c_raw = t["px"] / self.pitch                    # 光斑中心(第几颗灯,未夹取)
        out_of_range = c_raw < 0.0 or c_raw > (n - 1)    # 超出灯条物理范围
        if c_raw < 0.0:
            c = 0.0
        elif c_raw > n - 1:
            c = n - 1
        else:
            c = c_raw
        close = 1.0 - _clamp01(t["py"] / self.py_max)  # 靠近度 0..1,近=1
        if out_of_range:
            close = 0.0                                  # 超范围强制按"最远"处理→边缘泛光
        sigma = self.sig_min + (self.sig_max - self.sig_min) * (1.0 - close)
        if sigma < 0.3:
            sigma = 0.3
        amp = (self.amp_far + (self.amp_near - self.amp_far) * close) * t.get("alpha", 1.0)
        # 色相沿 hue_far→hue_near 线性扫过(0..240度=红..蓝,途经橙黄绿青,幻彩过渡)
        hue = self.hue_far + (self.hue_near - self.hue_far) * close
        cr, cg, cb = hsv_to_rgb(hue, self.sat, 1.0)
        inv = 1.0 / (2.0 * sigma * sigma)
        lo = int(c - 3.0 * sigma)
        hi = int(c + 3.0 * sigma) + 1
        if lo < 0:
            lo = 0
        if hi > n:
            hi = n
        for i in range(lo, hi):
            d = i - c
            g = _exp_neg(d * d * inv) * amp
            px = fb[i]
            px[0] += cr * g
            px[1] += cg * g
            px[2] += cb * g
