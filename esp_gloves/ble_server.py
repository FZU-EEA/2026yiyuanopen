import bluetooth
from machine import Pin
from neopixel import NeoPixel
import time
import struct

# ============================================================
# BLE Server - WS2812 五色波浪动效 + BLE 广播
# 运行于标准 ESP32-S3 开发板
# WS2812 信号线: GPIO48 (可修改 WS2812_PIN)
# LED 数量: 10
# 功能: 本地显示波浪动效，同时通过 BLE 通知发送 LED 数据
# ============================================================

# ----- 硬件配置 -----
NUM_LEDS = 10
WS2812_PIN = 48   # 标准 ESP32-S3 常用 GPIO48; 外接灯带请改为实际引脚

# ----- BLE 配置 -----
DEVICE_NAME = "ESP32-LED"
LED_SVC_UUID = bluetooth.UUID("12345678-1234-5678-1234-56789abcdef0")
LED_CHR_UUID = bluetooth.UUID("12345678-1234-5678-1234-56789abcdef1")

# ----- 波浪动效颜色 -----
COLORS = [
    (255, 0, 0),      # 红
    (180, 150, 0),    # 黄
    (0, 0, 255),      # 蓝
    (0, 255, 0),      # 绿
    (128, 0, 128),    # 紫
]

FRAME_MS = 66          # ~15 FPS
WAVE_SPEED = 0.15      # 每帧颜色偏移量

# ============================================================
# 颜色插值
# ============================================================

def interpolate(c1, c2, t):
    """两个 RGB 颜色之间线性插值, t 范围 0.0~1.0"""
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )

def encode_leds(np, num_leds):
    """将 NeoPixel 数据编码为两包, 每包带 1 字节包号 + 15 字节数据"""
    # 包1: [0x01] + LED0~LED4 (15字节) = 16字节
    # 包2: [0x02] + LED5~LED9 (15字节) = 16字节
    half = num_leds // 2
    buf1 = bytearray(1 + half * 3)
    buf1[0] = 0x01
    for i in range(half):
        r, g, b = np[i]
        buf1[1 + i * 3]     = r
        buf1[1 + i * 3 + 1] = g
        buf1[1 + i * 3 + 2] = b

    buf2 = bytearray(1 + half * 3)
    buf2[0] = 0x02
    for i in range(half):
        r, g, b = np[half + i]
        buf2[1 + i * 3]     = r
        buf2[1 + i * 3 + 1] = g
        buf2[1 + i * 3 + 2] = b

    return buf1, buf2

# ============================================================
# BLE Server
# ============================================================

class BLELedServer:
    def __init__(self):
        self._ble = bluetooth.BLE()
        self._ble.active(True)
        self._ble.irq(self._irq)
        self._connections = set()
        self._handle = None
        self._register_services()
        self._advertise()
        print("BLE Server 已启动, 设备名:", DEVICE_NAME)

    def _register_services(self):
        LED_CHR = (LED_CHR_UUID, bluetooth.FLAG_READ | bluetooth.FLAG_NOTIFY)
        LED_SVC = (LED_SVC_UUID, (LED_CHR,))
        ((self._handle,),) = self._ble.gatts_register_services((LED_SVC,))
        self._ble.gatts_set_buffer(self._handle, 60)
        # 请求更大的 MTU 以支持 30 字节数据
        self._ble.config(mtu=64)

    def _irq(self, event, data):
        _IRQ_CENTRAL_CONNECT = 1
        _IRQ_CENTRAL_DISCONNECT = 2

        if event == _IRQ_CENTRAL_CONNECT:
            conn_handle, _, _ = data
            self._connections.add(conn_handle)
            print("客户端已连接, handle:", conn_handle)
            self._advertise()

        elif event == _IRQ_CENTRAL_DISCONNECT:
            conn_handle, _, _ = data
            self._connections.discard(conn_handle)
            print("客户端已断开, handle:", conn_handle)
            self._advertise()

    def _advertise(self):
        name_bytes = DEVICE_NAME.encode()
        adv_data = bytearray()
        adv_data += struct.pack("BB", 2, 0x01) + b'\x06'
        adv_data += struct.pack("BB", len(name_bytes) + 1, 0x09) + name_bytes
        self._ble.gap_advertise(100_000, adv_data=adv_data)

    def notify(self, data):
        for conn in self._connections:
            try:
                self._ble.gatts_notify(conn, self._handle, data)
            except OSError:
                pass

    def is_connected(self):
        return len(self._connections) > 0

# ============================================================
# 主程序
# ============================================================

def main():
    np = NeoPixel(Pin(WS2812_PIN, Pin.OUT), NUM_LEDS)
    server = BLELedServer()
    offset = 0.0
    num_colors = len(COLORS)

    print("波浪动效运行中...")

    while True:
        t_start = time.ticks_ms()

        # 生成波浪帧
        for i in range(NUM_LEDS):
            pos = (i / NUM_LEDS * num_colors + offset) % num_colors
            idx1 = int(pos) % num_colors
            idx2 = (idx1 + 1) % num_colors
            frac = pos - int(pos)
            np[i] = interpolate(COLORS[idx1], COLORS[idx2], frac)
        np.write()

        # 通过 BLE 分两包发送帧数据
        buf1, buf2 = encode_leds(np, NUM_LEDS)
        server.notify(buf1)
        time.sleep_ms(5)  # 包间短暂延迟，避免丢包
        server.notify(buf2)

        offset += WAVE_SPEED
        if offset >= num_colors:
            offset -= num_colors

        # 帧率控制
        elapsed = time.ticks_diff(time.ticks_ms(), t_start)
        sleep_time = FRAME_MS - elapsed
        if sleep_time > 0:
            time.sleep_ms(sleep_time)

# 异常恢复包装
while True:
    try:
        main()
    except Exception as e:
        print("异常:", e)
        time.sleep(3)
