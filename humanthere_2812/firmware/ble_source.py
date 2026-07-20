# BLE 触屏控制 —— 独立模式专用(ble_main.py 用,不碰 WiFi/MQTT)。
# 协议(浏览器 -> 设备,GATT 特征值写入):
#   byte0: 触摸点数量 n (0..MAX_TARGETS)
#   之后每个触摸点 4 字节: u_hi,u_lo,v_hi,v_lo (大端 uint16,各自 0..65535 代表 0.0..1.0)
#   u = 左右(0=灯条最左端,1=最右端);v = 远近(0=最近/聚焦,1=最远/泛光)
import time

try:
    import bluetooth
    from micropython import const
except ImportError:
    bluetooth = None

if bluetooth is not None:
    _IRQ_CENTRAL_CONNECT = const(1)
    _IRQ_CENTRAL_DISCONNECT = const(2)
    _IRQ_GATTS_WRITE = const(3)

    _SERVICE_UUID = bluetooth.UUID("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
    _CHAR_UUID = bluetooth.UUID("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
    _CHAR = (_CHAR_UUID, bluetooth.FLAG_WRITE | bluetooth.FLAG_WRITE_NO_RESPONSE)
    _SERVICE = (_SERVICE_UUID, (_CHAR,))


def parse_touches(raw, max_targets, y_span, py_max):
    """纯函数,可在 PC 上单测。raw: bytes/bytearray → [{"x","y","v"}](跟雷达帧同形状)。
    非法/过短数据返回 []（当没有触摸,不炸)。"""
    if not raw or len(raw) < 1:
        return []
    n = raw[0]
    if n > max_targets:
        n = max_targets
    out = []
    for i in range(n):
        off = 1 + i * 4
        if off + 4 > len(raw):
            break
        u = ((raw[off] << 8) | raw[off + 1]) / 65535.0
        v = ((raw[off + 2] << 8) | raw[off + 3]) / 65535.0
        y = u * y_span            # 左右 → 灯条位置(跟 geometry.to_corridor 的 y 语义一致)
        x = -(v * py_max)         # 远近 → 深度(沿用"深度为负"的既有约定,geometry 会 abs())
        out.append({"x": x, "y": y, "v": 0.0})
    return out


class BleSource:
    def __init__(self, cfg):
        if bluetooth is None:
            raise RuntimeError("此固件不支持 bluetooth 模块")
        self.cfg = cfg
        self.latest = []
        self._last = time.ticks_ms()
        self.ble = bluetooth.BLE()
        self.ble.active(True)
        self.ble.irq(self._irq)
        ((self._handle,),) = self.ble.gatts_register_services((_SERVICE,))
        self._connected = False
        self._advertise()

    def _advertise(self):
        name = self.cfg.BLE_NAME.encode()
        adv = bytearray((2, 0x01, 0x06))              # flags: general discoverable, no BR/EDR
        adv += bytes((len(name) + 1, 0x09)) + name    # complete local name
        self.ble.gap_advertise(100000, adv)

    def _irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            self._connected = True
        elif event == _IRQ_CENTRAL_DISCONNECT:
            self._connected = False
            self.latest = []           # 断开连接 = 没有触摸,别定在最后一帧
            self._advertise()          # 断开后继续广播,方便重连
        elif event == _IRQ_GATTS_WRITE:
            conn_handle, attr_handle = data
            if attr_handle == self._handle:
                raw = self.ble.gatts_read(self._handle)
                self.latest = parse_touches(raw, self.cfg.MAX_TARGETS, self.cfg.Y_SPAN, self.cfg.PY_MAX)
                self._last = time.ticks_ms()

    def current(self):
        """太久没收到消息 → 当没人(返回 []，走正常淡出,不是"冻结");
        本来就是空触摸列表(手指抬起)也是同样效果,两者统一处理即可。"""
        if time.ticks_diff(time.ticks_ms(), self._last) > self.cfg.BLE_STALE_MS:
            return []
        return self.latest
