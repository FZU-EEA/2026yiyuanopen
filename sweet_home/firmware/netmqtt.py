# netmqtt.py — sweet_home 设备统一 MQTT 接入(配合 netprov)。
# 订阅命令 + 上报状态,协作式:tick() 放进设备已有的主循环,不阻塞本地按键控制。
#
# 用法:
#   import netmqtt
#   def on_cmd(c):                       # 收到云端命令
#       if c == "on":  dev_on();  net.publish("on")
#       elif c == "off": dev_off(); net.publish("off")
#   net = netmqtt.Net("led", on_cmd)     # kind = 设备类型
#   net.start()                          # 首次没配 WiFi 会在这开 BLE 等 App 配网
#   while True:
#       ...本地按键逻辑(不变)...
#       net.tick()                       # 收命令 + 上报 + 断线自愈
#       time.sleep_ms(2)
#
# 主题:sweet_home/<kind>/<芯片ID后6位>/cmd(订阅) 与 .../state(上报,retain)。
import time, ubinascii, machine, netprov


def dev_id():
    return ubinascii.hexlify(machine.unique_id()).decode().upper()[-6:]


class Net:
    def __init__(self, kind, on_cmd, loc=None):
        # loc=固定位置 id(如 "living"),让主题可预测便于后端 devices.yaml 绑定;
        # 不传则用芯片 ID 后 6 位(动态)。
        self.id = dev_id()
        self.cid = "%s-%s" % (kind, self.id)         # MQTT client-id 仍带芯片ID,保证唯一不互踢
        tid = loc or self.id
        self.cmd_topic = ("sweet_home/%s/%s/cmd" % (kind, tid)).encode()
        self.state_topic = ("sweet_home/%s/%s/state" % (kind, tid)).encode()
        self.on_cmd = on_cmd
        self.mqtt = None
        self._pending = None
        self._last = 0
        self._last_ping = 0        # keepalive 心跳计时
        self._last_pub = None      # 最后真实上报的状态,重连时重发(避免 retained 停在 online)

    def start(self):
        netprov.ensure_wifi(name=self.cid)     # 没配过→开 BLE 等 App;配过→连 WiFi
        self._connect()
        print("[netmqtt]", self.cid, "cmd topic:", self.cmd_topic)

    def _connect(self):
        self.mqtt = netprov.connect_mqtt(self.cid)
        if self.mqtt:
            try:
                self.mqtt.set_callback(self._cb)
                self.mqtt.subscribe(self.cmd_topic)
                # 重连时重发最后真实状态(没有则 online),避免 retained 被 online 覆盖、要拨一下才同步
                self.mqtt.publish(self.state_topic, self._last_pub or b"online", retain=True)
                self._last_ping = time.ticks_ms()
            except Exception:
                self.mqtt = None

    def _cb(self, topic, msg):
        try:
            self.on_cmd(msg.decode().strip())
        except Exception as e:
            print("[netmqtt] cmd err:", e)

    def publish(self, state):
        """主循环里调用:标记要上报的状态,真正发送集中在 tick()。"""
        self._pending = state if isinstance(state, (bytes, bytearray)) else str(state).encode()

    def tick(self):
        if self.mqtt:
            try:
                self.mqtt.check_msg()                  # 非阻塞:有命令则触发回调
            except OSError as e:
                if not (e.args and e.args[0] in (11, 110, -110)):  # EAGAIN/ETIMEDOUT=没消息,忽略
                    self.mqtt = None
            except Exception:
                self.mqtt = None
            if self.mqtt and self._pending is not None:
                try:
                    self.mqtt.publish(self.state_topic, self._pending, retain=True)
                    self._last_pub = self._pending     # 记住最后真实状态,供重连重发
                    self._pending = None
                except Exception:
                    self.mqtt = None
        now = time.ticks_ms()
        if self.mqtt and time.ticks_diff(now, self._last_ping) > 25000:   # keepalive 心跳:每25s发PINGREQ,防broker 60s超时踢线(根治频繁掉线重连)
            self._last_ping = now
            try:
                self.mqtt.ping()
            except Exception:
                self.mqtt = None
        if time.ticks_diff(now, self._last) > 3000:    # 每 3s 自愈
            self._last = now
            if not netprov.wifi_ok():
                netprov.wifi_kick(); self.mqtt = None
            elif self.mqtt is None:
                self._connect()
