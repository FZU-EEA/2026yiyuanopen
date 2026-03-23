"""
ESP32 XR HUD BLE 数据发送例程 (MicroPython)

功能: 通过BLE向XR HUD Android App发送导航和状态数据

数据协议:
  HR:72;SPD:35;DEST:公司;TIME:00:15;DIST:3.2km;LOC:中山路;TURN:L;TDIST:200m;LS:0;RS:1\n

字段说明:
  HR    - 心率 (整数)
  SPD   - 当前速度 (km/h)
  DEST  - 目的地名称
  TIME  - 剩余时间
  DIST  - 剩余距离
  LOC   - 当前位置
  TURN  - 转向方向 (L=左转, R=右转, S=直行, U=掉头, SL=稍左, SR=稍右, N=无)
  TDIST - 距下一个转向的距离
  LS    - 左转向灯 (0/1)
  RS    - 右转向灯 (0/1)

硬件连接 (可选):
  GPIO 4: 左转向灯按钮 (低电平有效)
  GPIO 5: 右转向灯按钮 (低电平有效)

使用方法:
  1. ESP32刷入MicroPython固件
  2. 将此文件上传为 main.py
  3. 重启ESP32即可自动运行
"""

import bluetooth
import struct
import time
import random
from machine import Pin
from micropython import const

# BLE相关常量
_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_INDICATE_DONE = const(20)

_FLAG_READ = const(0x0002)
_FLAG_WRITE = const(0x0008)
_FLAG_NOTIFY = const(0x0010)

# UUID - 必须与Android端一致
_SERVICE_UUID = bluetooth.UUID("4fafc201-1fb5-459e-8fcc-c5c9c331914b")
_CHAR_UUID = bluetooth.UUID("beb5483e-36e1-4688-b7f5-ea07361b26a8")
_CCCD_UUID = bluetooth.UUID(0x2902)

# 服务定义: characteristic + CCCD descriptor
_HUD_SERVICE = (
    _SERVICE_UUID,
    (
        (
            _CHAR_UUID,
            _FLAG_READ | _FLAG_NOTIFY,
            (
                (_CCCD_UUID, _FLAG_READ | _FLAG_WRITE),
            ),
        ),
    ),
)

# 引脚 (ESP32-S3 可用引脚)
pin_left = Pin(4, Pin.IN, Pin.PULL_UP)
pin_right = Pin(5, Pin.IN, Pin.PULL_UP)


class XRHUDBLE:
    """XR HUD BLE 服务端"""

    def __init__(self, name="XR_HUD_ESP32"):
        self._ble = bluetooth.BLE()
        self._ble.active(True)
        self._ble.irq(self._irq)
        ((self._handle, self._cccd_handle),) = self._ble.gatts_register_services((_HUD_SERVICE,))
        self._connections = set()
        self._payload = self._advertising_payload(name=name)
        self._advertise()
        print("BLE广播已启动，设备名称:", name)

    def _irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            conn_handle, _, _ = data
            self._connections.add(conn_handle)
            print("客户端已连接, handle:", conn_handle)
            # 连接后继续广播，支持多连接
            self._advertise()
        elif event == _IRQ_CENTRAL_DISCONNECT:
            conn_handle, _, _ = data
            self._connections.discard(conn_handle)
            print("客户端已断开, handle:", conn_handle)
            self._advertise()

    def is_connected(self):
        return len(self._connections) > 0

    def send(self, data_str):
        """写入数据并通知客户端"""
        encoded = data_str.encode("utf-8")
        # gatts_write + send_notify=True 会自动触发通知
        self._ble.gatts_write(self._handle, encoded, True)
        # 同时手动 notify 带数据，双保险
        for conn in list(self._connections):
            try:
                self._ble.gatts_notify(conn, self._handle, encoded)
            except OSError as e:
                print("notify失败:", e)
                self._connections.discard(conn)

    def _advertise(self):
        # 间隔100ms (单位微秒)，确保Android能快速扫描到
        self._ble.gap_advertise(100_000, adv_data=self._payload)

    @staticmethod
    def _advertising_payload(name=None, services=None):
        """构造BLE广播数据包"""
        payload = bytearray()

        # Flags: General Discoverable + BR/EDR Not Supported (必须有，否则Android可能忽略)
        payload += struct.pack("BBB", 2, 0x01, 0x06)

        if name:
            name_bytes = name.encode("utf-8")
            payload += struct.pack("BB", len(name_bytes) + 1, 0x09) + name_bytes

        if services:
            for uuid in services:
                b = bytes(uuid)
                if len(b) == 2:
                    payload += struct.pack("BB", 3, 0x03) + b
                elif len(b) == 16:
                    payload += struct.pack("BB", 17, 0x07) + b

        return payload


# ==================== 导航模拟数据 ====================

demo_steps = [
    # === 第一段: 福大科教园 → 围头湾 (4.8km, 约12分钟) ===
    {
        "dest": "围头湾", "time": "00:12", "dist": "4.8km", "spd": 15,
        "loc": "福大科教园", "turn": "S", "tdist": "200m",
        "ls": 0, "rs": 0, "hr_base": 70,
    },
    {
        "dest": "围头湾", "time": "00:11", "dist": "4.5km", "spd": 28,
        "loc": "科教园南门", "turn": "R", "tdist": "100m",
        "ls": 0, "rs": 1, "hr_base": 72,
    },
    {
        "dest": "围头湾", "time": "00:10", "dist": "4.2km", "spd": 42,
        "loc": "围头路", "turn": "S", "tdist": "1.5km",
        "ls": 0, "rs": 0, "hr_base": 74,
    },
    {
        "dest": "围头湾", "time": "00:08", "dist": "3.5km", "spd": 45,
        "loc": "围头路", "turn": "S", "tdist": "800m",
        "ls": 0, "rs": 0, "hr_base": 73,
    },
    {
        "dest": "围头湾", "time": "00:06", "dist": "2.8km", "spd": 35,
        "loc": "围头路/金井大道", "turn": "L", "tdist": "300m",
        "ls": 1, "rs": 0, "hr_base": 76,
    },
    {
        "dest": "围头湾", "time": "00:05", "dist": "2.3km", "spd": 48,
        "loc": "金井大道", "turn": "S", "tdist": "800m",
        "ls": 0, "rs": 0, "hr_base": 75,
    },
    {
        "dest": "围头湾", "time": "00:04", "dist": "1.7km", "spd": 38,
        "loc": "金井大道/围头路", "turn": "SR", "tdist": "200m",
        "ls": 0, "rs": 0, "hr_base": 77,
    },
    {
        "dest": "围头湾", "time": "00:03", "dist": "1.2km", "spd": 40,
        "loc": "围头村", "turn": "S", "tdist": "600m",
        "ls": 0, "rs": 0, "hr_base": 74,
    },
    {
        "dest": "围头湾", "time": "00:01", "dist": "0.4km", "spd": 22,
        "loc": "围头海角", "turn": "R", "tdist": "100m",
        "ls": 0, "rs": 1, "hr_base": 78,
    },
    {
        "dest": "围头湾", "time": "00:00", "dist": "0.0km", "spd": 0,
        "loc": "围头湾", "turn": "N", "tdist": "到达",
        "ls": 0, "rs": 0, "hr_base": 80,
    },
    # === 第二段: 围头湾 → 塘东村 (3.2km, 约8分钟) ===
    {
        "dest": "塘东村", "time": "00:08", "dist": "3.2km", "spd": 12,
        "loc": "围头湾", "turn": "U", "tdist": "50m",
        "ls": 0, "rs": 0, "hr_base": 82,
    },
    {
        "dest": "塘东村", "time": "00:07", "dist": "2.9km", "spd": 36,
        "loc": "围头路", "turn": "L", "tdist": "500m",
        "ls": 1, "rs": 0, "hr_base": 79,
    },
    {
        "dest": "塘东村", "time": "00:06", "dist": "2.4km", "spd": 44,
        "loc": "围头路", "turn": "S", "tdist": "600m",
        "ls": 0, "rs": 0, "hr_base": 76,
    },
    {
        "dest": "塘东村", "time": "00:04", "dist": "1.8km", "spd": 30,
        "loc": "围头路/塘东路", "turn": "R", "tdist": "200m",
        "ls": 0, "rs": 1, "hr_base": 78,
    },
    {
        "dest": "塘东村", "time": "00:03", "dist": "1.3km", "spd": 42,
        "loc": "塘东路", "turn": "S", "tdist": "800m",
        "ls": 0, "rs": 0, "hr_base": 75,
    },
    {
        "dest": "塘东村", "time": "00:01", "dist": "0.5km", "spd": 25,
        "loc": "塘东沙堤", "turn": "SL", "tdist": "200m",
        "ls": 0, "rs": 0, "hr_base": 80,
    },
    {
        "dest": "塘东村", "time": "00:00", "dist": "0.0km", "spd": 0,
        "loc": "塘东村", "turn": "N", "tdist": "到达",
        "ls": 0, "rs": 0, "hr_base": 83,
    },
    # === 第三段: 塘东村 → 福大科教园 (4.0km, 约10分钟) ===
    {
        "dest": "福大科教园", "time": "00:10", "dist": "4.0km", "spd": 10,
        "loc": "塘东村", "turn": "U", "tdist": "30m",
        "ls": 0, "rs": 0, "hr_base": 85,
    },
    {
        "dest": "福大科教园", "time": "00:09", "dist": "3.6km", "spd": 38,
        "loc": "塘东路", "turn": "L", "tdist": "300m",
        "ls": 1, "rs": 0, "hr_base": 81,
    },
    {
        "dest": "福大科教园", "time": "00:08", "dist": "3.2km", "spd": 32,
        "loc": "塘东路/围头路", "turn": "R", "tdist": "200m",
        "ls": 0, "rs": 1, "hr_base": 79,
    },
    {
        "dest": "福大科教园", "time": "00:07", "dist": "2.8km", "spd": 46,
        "loc": "围头路", "turn": "S", "tdist": "1.2km",
        "ls": 0, "rs": 0, "hr_base": 76,
    },
    {
        "dest": "福大科教园", "time": "00:05", "dist": "2.0km", "spd": 50,
        "loc": "围头路", "turn": "S", "tdist": "500m",
        "ls": 0, "rs": 0, "hr_base": 74,
    },
    {
        "dest": "福大科教园", "time": "00:04", "dist": "1.5km", "spd": 35,
        "loc": "金井大道", "turn": "R", "tdist": "400m",
        "ls": 0, "rs": 1, "hr_base": 77,
    },
    {
        "dest": "福大科教园", "time": "00:03", "dist": "1.0km", "spd": 40,
        "loc": "金井大道", "turn": "S", "tdist": "300m",
        "ls": 0, "rs": 0, "hr_base": 73,
    },
    {
        "dest": "福大科教园", "time": "00:02", "dist": "0.6km", "spd": 28,
        "loc": "金井大道/围头路", "turn": "SL", "tdist": "200m",
        "ls": 0, "rs": 0, "hr_base": 75,
    },
    {
        "dest": "福大科教园", "time": "00:01", "dist": "0.2km", "spd": 18,
        "loc": "科教园南门", "turn": "L", "tdist": "100m",
        "ls": 1, "rs": 0, "hr_base": 78,
    },
    {
        "dest": "福大科教园", "time": "00:00", "dist": "0.0km", "spd": 0,
        "loc": "福大科教园", "turn": "N", "tdist": "到达",
        "ls": 0, "rs": 0, "hr_base": 82,
    },
]


def build_packet(step, left_signal, right_signal):
    """构造数据包字符串"""
    ls = 1 if left_signal else step["ls"]
    rs = 1 if right_signal else step["rs"]
    # 心率基于每步的 hr_base 加随机波动 ±3
    hr = step["hr_base"] + random.randint(-3, 3)
    # 速度加随机波动 ±2 (停车时保持0)
    spd = max(0, step["spd"] + random.randint(-2, 2)) if step["spd"] > 0 else 0
    return (
        f"HR:{hr};"
        f"SPD:{spd};"
        f"DEST:{step['dest']};"
        f"TIME:{step['time']};"
        f"DIST:{step['dist']};"
        f"LOC:{step['loc']};"
        f"TURN:{step['turn']};"
        f"TDIST:{step['tdist']};"
        f"LS:{ls};"
        f"RS:{rs}\n"
    )


# ==================== 主循环 ====================

def main():
    print("XR HUD ESP32 启动 (MicroPython)")
    ble = XRHUDBLE()

    step_index = 0
    last_step_time = time.ticks_ms()
    step_interval = 3000  # 每3秒切换模拟数据
    send_interval = 500   # 500ms发送一次 (2Hz)
    last_send_time = time.ticks_ms()

    while True:
        now = time.ticks_ms()

        # 读取按钮状态 (低电平有效)
        left_btn = not pin_left.value()
        right_btn = not pin_right.value()

        # 切换模拟数据
        if time.ticks_diff(now, last_step_time) > step_interval:
            last_step_time = now
            step_index = (step_index + 1) % len(demo_steps)
            step = demo_steps[step_index]
            print(f"Step {step_index}: {step['loc']} -> {step['dest']}, "
                  f"Turn: {step['turn']} in {step['tdist']}")

        # 始终写入数据（不管有没有连接，客户端连上后可以读取到最新值）
        if time.ticks_diff(now, last_send_time) > send_interval:
            last_send_time = now
            packet = build_packet(demo_steps[step_index], left_btn, right_btn)
            ble.send(packet)

        time.sleep_ms(10)


main()
