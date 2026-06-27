"""VAD 调音台用：进程内 VAD trace 总线（环形缓冲 + SSE 广播 + 参数热更新）。

SileroVAD 是单例，参数(threshold/threshold_low/silence_threshold_ms)是它的实例属性，
直接改属性即可热更新、对后续帧立即生效、无需重启。
"""
import time
import asyncio
from collections import deque

TAG = __name__


class VADTraceBus:
    def __init__(self, maxlen=800):
        self.buf = deque(maxlen=maxlen)
        self.subscribers = []  # [(loop, asyncio.Queue)]
        self.vad = None        # 活动的 VADProvider 实例（热更新用）
        self.params = {
            "threshold": 0.5,
            "threshold_low": 0.3,
            "min_silence_duration_ms": 700,
        }
        # KWS 调音台（设备端声学唤醒阈值 + 唤醒事件）
        self.kws_threshold = 0.6
        self.kws_subs = []
        self.kws_events = deque(maxlen=200)

    # ---- VAD 实例注册 / 参数热更新 ----
    def register_vad(self, vad):
        self.vad = vad
        self.params = self._read()

    def _read(self):
        v = self.vad
        if v is None:
            return dict(self.params)
        return {
            "threshold": round(float(v.vad_threshold), 4),
            "threshold_low": round(float(v.vad_threshold_low), 4),
            "min_silence_duration_ms": int(v.silence_threshold_ms),
        }

    def set_params(self, threshold=None, threshold_low=None, min_silence_duration_ms=None):
        v = self.vad
        if v is not None:
            if threshold is not None:
                v.vad_threshold = float(threshold)
            if threshold_low is not None:
                v.vad_threshold_low = float(threshold_low)
            if min_silence_duration_ms is not None:
                v.silence_threshold_ms = int(min_silence_duration_ms)
        self.params = self._read()
        return self.params

    # ---- 帧/事件广播 ----
    def record(self, ev):
        ev["t"] = time.time()
        self.buf.append(ev)
        dead = []
        for loop, q in self.subscribers:
            try:
                loop.call_soon_threadsafe(q.put_nowait, ev)
            except Exception:
                dead.append((loop, q))
        for d in dead:
            try:
                self.subscribers.remove(d)
            except Exception:
                pass

    def subscribe(self, loop):
        q = asyncio.Queue(maxsize=4000)
        self.subscribers.append((loop, q))
        return q

    def unsubscribe(self, loop, q):
        try:
            self.subscribers.remove((loop, q))
        except Exception:
            pass

    # ---- KWS（设备端声学唤醒）----
    def set_kws_threshold(self, v):
        try:
            v = float(v)
            if 0.1 <= v <= 0.99:
                self.kws_threshold = round(v, 3)
        except Exception:
            pass
        return self.kws_threshold

    def record_wake(self, ev):
        ev["t"] = time.time()
        self.kws_events.append(ev)
        dead = []
        for loop, q in self.kws_subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, ev)
            except Exception:
                dead.append((loop, q))
        for d in dead:
            try:
                self.kws_subs.remove(d)
            except Exception:
                pass

    def subscribe_kws(self, loop):
        q = asyncio.Queue(maxsize=1000)
        self.kws_subs.append((loop, q))
        return q

    def unsubscribe_kws(self, loop, q):
        try:
            self.kws_subs.remove((loop, q))
        except Exception:
            pass


bus = VADTraceBus()
