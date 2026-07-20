# 就近匹配跟踪(association)+ One-Euro 平滑 + 出现淡入/消失淡出/超时。
# 纯逻辑(可 CPython 单测)。
#
# 为什么要自己做 association:上游 MQTT `radar/+/frame` 只发原始检测(每帧最多3个
# (x,y,v)),没有稳定 id;后端的稳定 id 只走 WebSocket。所以 S3 侧照后端
# radar_mmwave._associate 的思路(GATE 门限就近匹配 + 短时保持)自己给稳定轨迹。
import math
import geometry


class OneEuro:
    """One-Euro 低通:低速强平滑抗抖,高速放开跟手。t 单位 ms。"""

    def __init__(self, min_cutoff=1.0, beta=0.0, dcutoff=1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.dcutoff = dcutoff
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = 0

    def _alpha(self, cutoff, dt):
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t_ms):
        if self.x_prev is None:
            self.x_prev = x
            self.t_prev = t_ms
            return x
        dt = (t_ms - self.t_prev) / 1000.0
        if dt <= 0.0:
            dt = 0.001
        self.t_prev = t_ms
        dx = (x - self.x_prev) / dt
        a_d = self._alpha(self.dcutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self.dx_prev
        self.dx_prev = dx_hat
        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self.x_prev
        self.x_prev = x_hat
        return x_hat


class Tracker:
    def __init__(self, cfg):
        self.cal = cfg.CAL
        self.oe = cfg.ONE_EURO
        self.fade_in = cfg.FADE_IN
        self.fade_out = cfg.FADE_OUT
        self.timeout = cfg.TARGET_TIMEOUT   # ms,单目标多久没匹配就开始淡出
        self.gate2 = cfg.GATE * cfg.GATE    # 关联门限平方(走廊坐标, m²)
        self.max_targets = cfg.MAX_TARGETS
        self.tracks = {}                    # id -> {fx,fy,px,py,alpha,last}
        self._next_id = 1

    def update(self, raw, now):
        """raw: [{"x","y",..}] 或 [{"theta","r",..}] 原始检测; now: ms。
        → [{"px","py","alpha"}] 平滑后活跃目标(带稳定内部轨迹)。"""
        # 1) 几何:原始检测 → 走廊坐标 (px,py)
        dets = []
        for tg in raw:
            px, py = geometry.to_corridor(tg, self.cal)
            dets.append((px, py))

        # 2) 就近匹配(所有 已有轨迹×检测 配对,按距离升序贪心配)
        pairs = []
        for tid in self.tracks:
            tr = self.tracks[tid]
            for di in range(len(dets)):
                dx = dets[di][0] - tr["px"]
                dy = dets[di][1] - tr["py"]
                pairs.append((dx * dx + dy * dy, tid, di))
        pairs.sort()
        matched_t = set()
        matched_d = set()
        for d2, tid, di in pairs:
            if d2 > self.gate2:
                break                       # 已排序,后面只会更大
            if tid in matched_t or di in matched_d:
                continue
            tr = self.tracks[tid]
            tr["px"] = tr["fx"](dets[di][0], now)
            tr["py"] = tr["fy"](dets[di][1], now)
            tr["last"] = now
            matched_t.add(tid)
            matched_d.add(di)

        # 3) 未匹配的检测 → 新轨迹(受 MAX_TARGETS 限制)
        for di in range(len(dets)):
            if di in matched_d:
                continue
            if len(self.tracks) >= self.max_targets:
                break
            tid = self._next_id
            self._next_id += 1
            tr = {"fx": OneEuro(**self.oe), "fy": OneEuro(**self.oe),
                  "px": dets[di][0], "py": dets[di][1], "alpha": 0.0, "last": now}
            tr["px"] = tr["fx"](dets[di][0], now)
            tr["py"] = tr["fy"](dets[di][1], now)
            self.tracks[tid] = tr
            matched_t.add(tid)

        # 4) alpha 淡入/淡出 + 超时清理
        out = []
        dead = []
        for tid in self.tracks:
            tr = self.tracks[tid]
            if tid in matched_t:
                tr["alpha"] = min(1.0, tr["alpha"] + self.fade_in)
            elif (now - tr["last"]) > self.timeout:
                tr["alpha"] = max(0.0, tr["alpha"] - self.fade_out)
            if tr["alpha"] <= 0.0 and tid not in matched_t:
                dead.append(tid)
                continue
            out.append({"px": tr["px"], "py": tr["py"], "alpha": tr["alpha"]})
        for tid in dead:
            del self.tracks[tid]
        return out
