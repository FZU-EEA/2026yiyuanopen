# MQTT 订阅雷达原始帧 → 最新检测(latest-wins, 非阻塞),带整条超时。设备端。
#
# 上游契约(stongry/2026yiyuan smart-home-backend/drivers/radar_mmwave.py):
#   topic:   radar/<id>/frame   (通配订阅 radar/+/frame, QoS 0)
#   payload: "$M,x1,y1,v1,x2,y2,v2,x3,y3,v3"  最多3目标,米 / m·s⁻¹
#            x==0 且 y==0 → 空槽跳过;不足9个数 → 丢帧
#   坐标系:  传感器=对面墙中点=原点;x=沿走廊(±) y=离墙(>0) v=速度(靠近为负)
#   注意:    MQTT 只有原始帧、无稳定 id;稳定 id 的关联在 tracker 里自己做。
import time

try:
    from umqtt.robust import MQTTClient
except ImportError:
    MQTTClient = None


def parse_frame(s):
    """"$M,..." → [{"x","y","v"}](空槽跳过);非法帧返回 None(不改 latest)"""
    if not s.startswith("$M,"):
        return None
    parts = [p for p in s[3:].split(",") if p != ""]
    try:
        v = [float(x) for x in parts]
    except ValueError:
        return None
    if len(v) < 9:
        return None
    dets = []
    for k in range(3):
        x = v[k * 3]
        y = v[k * 3 + 1]
        sp = v[k * 3 + 2]
        if x == 0 and y == 0:
            continue          # 空槽
        dets.append({"x": x, "y": y, "v": sp})
    return dets


class MqttSource:
    def __init__(self, cfg):
        self.cfg = cfg
        self.client = None
        self.latest = []
        self._last = time.ticks_ms()
        self._last_poll_reconnect = time.ticks_ms()   # 看门狗:上次重连尝试的时间
        self._last_ping = time.ticks_ms()             # 上次主动发 PINGREQ 的时间
        self.rx_count = 0   # 临时诊断:收到几帧有效数据

    def connect(self):
        if MQTTClient is None:
            raise RuntimeError("umqtt.robust 不可用,请先安装到设备")
        # client_id 必须全局唯一(与后端 radar-mmwave-*/dslamp 区别),否则共享 broker 互踢
        c = MQTTClient(self.cfg.MQTT_CLIENT_ID, self.cfg.MQTT_HOST,
                       port=self.cfg.MQTT_PORT,
                       user=self.cfg.MQTT_USER or None,
                       password=self.cfg.MQTT_PASS or None,
                       keepalive=30)
        c.set_callback(self._cb)
        c.connect()
        c.subscribe(self.cfg.MQTT_TOPIC)
        self.client = c

    def _cb(self, topic, msg):
        try:
            s = msg.decode("utf-8") if isinstance(msg, (bytes, bytearray)) else str(msg)
            dets = parse_frame(s.strip())
            if dets is not None:
                self.latest = dets
                self._last = time.ticks_ms()
                self.rx_count += 1   # 临时诊断
        except Exception as e:
            print("cb err:", e)  # 临时诊断:坏包也打印出来看看,原来是静默吞掉的

    def poll(self):
        if self.client is None:
            return
        try:
            # ★排空积压(消除延迟):雷达~20Hz,每轮只处理1条会越积越久(实测~10s延迟)。
            # 连续 check_msg 读完 socket 里所有待处理帧,latest 只保留最新(last-wins)。
            # 用 rx_count 判断是否读空(比 check_msg 返回值跨版本更稳);最多 200 条兜底防卡死。
            for _ in range(200):
                before = self.rx_count
                self.client.check_msg()      # 空缓冲返回 None、不加 rx_count
                if self.rx_count == before:
                    break
        except OSError:
            self._reconnect()
            return
        now = time.ticks_ms()
        # ★关键:纯订阅方(只收雷达帧、自己不 publish)必须定期主动发 PINGREQ,
        # 否则 broker 到 keepalive(30s)没收到本端任何包,就把我们当死连接踢掉(反复重连)。
        if time.ticks_diff(now, self._last_ping) > self.cfg.MQTT_PING_MS:
            self._last_ping = now
            try:
                self.client.ping()
            except OSError:
                self._reconnect()
                return
        # 看门狗(放宽):连接"假装还活着"但静默死掉时的兜底。已有 ping 探活,这里设长,
        # 避免"雷达没人=没数据"被误判成死连接而狂重连(没数据时重连也拿不到数据)。
        if (time.ticks_diff(now, self._last) > self.cfg.MQTT_WATCHDOG_MS
                and time.ticks_diff(now, self._last_poll_reconnect) > self.cfg.MQTT_WATCHDOG_MS):
            self._last_poll_reconnect = now
            print("mqtt watchdog: no rx for %dms, forcing reconnect" % self.cfg.MQTT_WATCHDOG_MS)
            self._reconnect()

    def _reconnect(self):
        try:
            self.client.connect()
            self.client.subscribe(self.cfg.MQTT_TOPIC)
            now = time.ticks_ms()
            self._last = now          # 重连成功后重置计时,避免立刻又被看门狗判定超时
            self._last_ping = now     # 重连后重置心跳计时
        except Exception as e:
            print("mqtt reconnect fail:", e)

    def current(self):
        """区分"雷达真的报没人"和"断线不知道情况":
        - 断线/太久没收到任何消息(含"没人"的有效帧) → 返回 None,调用方应保持断线前最后画面,不淡出
        - 收到过有效帧(哪怕内容是"没人",即 self.latest==[]) → 正常返回,该淡出就淡出
        """
        if time.ticks_diff(time.ticks_ms(), self._last) > self.cfg.FEED_STALE:
            return None
        return self.latest
