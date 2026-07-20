# gamma + 配色顺序 + 主亮度 + 保底亮度 + neopixel 推灯。设备端。
# machine/neopixel 仅设备端可用;包一层 try 让纯逻辑函数也能在 PC(CPython)上单测。
try:
    from machine import Pin
    import neopixel
except ImportError:
    Pin = None
    neopixel = None


def _c255(v):
    if v <= 0.0:
        return 0
    if v >= 255.0:
        return 255
    return int(v + 0.5)


def _reorder(rgb, order):
    r, g, b = rgb
    if order == "GRB":
        return (g, r, b)
    if order == "BRG":
        return (b, r, g)
    if order == "GBR":
        return (g, b, r)
    return (r, g, b)   # RGB


def apply_floor(r, g, b, floor):
    """有光就保底:峰值 channel 低于 floor 时按比例整体放大(保持色比不失真);
    全暗(peak=0,没有目标)不受影响,不会把整条灯常亮在保底值。"""
    peak = r
    if g > peak:
        peak = g
    if b > peak:
        peak = b
    if peak <= 0 or peak >= floor:
        return r, g, b
    scale = floor / peak
    return (min(255, int(r * scale + 0.5)),
            min(255, int(g * scale + 0.5)),
            min(255, int(b * scale + 0.5)))


class LedOut:
    def __init__(self, cfg):
        self.n = cfg.LED_COUNT
        self.np = neopixel.NeoPixel(Pin(cfg.LED_PIN), self.n)
        self.master = cfg.MASTER
        self.order = cfg.COLOR_ORDER
        self.floor = int(cfg.MIN_BRIGHTNESS * 255)   # 保底亮度(0..255)
        # gamma 查表(线性 0..255 → 感知校正)
        self.gamma = [int((i / 255.0) ** cfg.GAMMA * 255.0 + 0.5) for i in range(256)]

    def show(self, fb):
        g = self.gamma
        m = self.master
        np = self.np
        order = self.order
        floor = self.floor
        for i in range(self.n):
            px = fb[i]
            R = g[_c255(px[0] * m)]
            G = g[_c255(px[1] * m)]
            B = g[_c255(px[2] * m)]
            R, G, B = apply_floor(R, G, B, floor)
            np[i] = _reorder((R, G, B), order)
        np.write()

    def fill(self, rgb):
        pk = _reorder(rgb, self.order)
        for i in range(self.n):
            self.np[i] = pk
        self.np.write()
