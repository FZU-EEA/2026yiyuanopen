import bluetooth
from machine import Pin
from neopixel import NeoPixel
import time
import struct

# ============================================================
# BLE Client - 接收 LED 数据并同步显示
# 运行于 XIAO ESP32-S3
# WS2812 信号线: D0 (GPIO1)
# LED 数量: 10
# 功能: 自动扫描连接 BLE Server, 接收 LED 数据,
#       串口打印 + 灯条同步显示
# ============================================================

# ----- 硬件配置 -----
NUM_LEDS = 10
WS2812_PIN = 1   # D0 = GPIO1

# ----- BLE 配置 -----
LED_SVC_UUID = bluetooth.UUID("12345678-1234-5678-1234-56789abcdef0")
LED_CHR_UUID = bluetooth.UUID("12345678-1234-5678-1234-56789abcdef1")
TARGET_NAME = "ESP32-LED"

# ----- 扫描配置 -----
SCAN_DURATION_MS = 5000
SCAN_INTERVAL_US = 30000
SCAN_WINDOW_US = 30000

# ----- BLE IRQ 事件常量 -----
_IRQ_SCAN_RESULT = 5
_IRQ_SCAN_DONE = 6
_IRQ_PERIPHERAL_CONNECT = 7
_IRQ_PERIPHERAL_DISCONNECT = 8
_IRQ_GATTC_SERVICE_RESULT = 9
_IRQ_GATTC_SERVICE_DONE = 10
_IRQ_GATTC_CHARACTERISTIC_RESULT = 11
_IRQ_GATTC_CHARACTERISTIC_DONE = 12
_IRQ_GATTC_WRITE_DONE = 17
_IRQ_GATTC_NOTIFY = 18
_IRQ_MTU_EXCHANGED = 21

# ============================================================
# BLE Client
# ============================================================

class BLELedClient:
    def __init__(self, np):
        self._ble = bluetooth.BLE()
        self._ble.active(True)
        self._ble.config(mtu=64)  # 请求更大 MTU 支持 30 字节帧
        self._ble.irq(self._irq)
        self._np = np

        self._conn_handle = None
        self._start_handle = None
        self._end_handle = None
        self._value_handle = None
        self._connected = False
        self._scanning = False
        self._need_rescan = False  # 标志位: 需要重新扫描

        self._addr_type = None
        self._addr = None

        self._frame_count = 0  # 帧计数器，控制打印频率
        self._buf1 = None  # 缓存第一包数据

    def _irq(self, event, data):

        if event == _IRQ_SCAN_RESULT:
            addr_type, addr, adv_type, rssi, adv_data = data
            if self._find_name_in_adv(adv_data, TARGET_NAME):
                self._addr_type = addr_type
                self._addr = bytes(addr)
                self._ble.gap_scan(None)  # 停止扫描
                print("找到服务器! RSSI:", rssi)

        elif event == _IRQ_SCAN_DONE:
            self._scanning = False
            if self._addr:
                print("正在连接...")
                self._ble.gap_connect(self._addr_type, self._addr)
            else:
                print("未找到服务器, 稍后重新扫描...")
                self._need_rescan = True  # 不在 IRQ 中直接扫描

        elif event == _IRQ_PERIPHERAL_CONNECT:
            conn_handle, _, _ = data
            self._conn_handle = conn_handle
            self._connected = True
            self._need_rescan = False
            print("已连接! 正在发现服务...")
            self._ble.gattc_discover_services(conn_handle, LED_SVC_UUID)

        elif event == _IRQ_PERIPHERAL_DISCONNECT:
            conn_handle, _, _ = data
            self._connected = False
            self._conn_handle = None
            self._value_handle = None
            self._start_handle = None
            self._end_handle = None
            self._addr = None
            self._frame_count = 0
            print("连接断开!")
            # 清灭灯条
            for i in range(NUM_LEDS):
                self._np[i] = (0, 0, 0)
            self._np.write()
            # 设置标志位，由主循环处理重连
            self._need_rescan = True

        elif event == _IRQ_GATTC_SERVICE_RESULT:
            conn_handle, start_handle, end_handle, uuid = data
            if uuid == LED_SVC_UUID:
                self._start_handle = start_handle
                self._end_handle = end_handle
                print("找到 LED 服务")

        elif event == _IRQ_GATTC_SERVICE_DONE:
            if self._start_handle is not None:
                print("正在发现特征...")
                self._ble.gattc_discover_characteristics(
                    self._conn_handle, self._start_handle, self._end_handle
                )
            else:
                print("未找到 LED 服务, 断开连接")
                self._ble.gap_disconnect(self._conn_handle)

        elif event == _IRQ_GATTC_CHARACTERISTIC_RESULT:
            conn_handle, def_handle, value_handle, properties, uuid = data
            if uuid == LED_CHR_UUID:
                self._value_handle = value_handle
                print("找到 LED 特征, handle:", value_handle)

        elif event == _IRQ_GATTC_CHARACTERISTIC_DONE:
            if self._value_handle is not None:
                print("正在订阅通知...")
                self._ble.gattc_write(
                    self._conn_handle,
                    self._value_handle + 1,
                    struct.pack('<h', 1),
                    1
                )
            else:
                print("未找到 LED 特征, 断开连接")
                self._ble.gap_disconnect(self._conn_handle)

        elif event == _IRQ_GATTC_WRITE_DONE:
            conn_handle, value_handle, status = data
            if status == 0:
                print("通知订阅成功! 开始接收数据...")
            else:
                print("通知订阅失败, status:", status)

        elif event == _IRQ_GATTC_NOTIFY:
            conn_handle, value_handle, notify_data = data
            self._on_notify(bytes(notify_data))

        elif event == _IRQ_MTU_EXCHANGED:
            conn_handle, mtu = data
            print("MTU:", mtu)

    def _on_notify(self, data):
        """处理收到的 LED 帧数据 (分两包: 0x01+15字节, 0x02+15字节)"""
        if len(data) < 2:
            return

        pkt_id = data[0]
        payload = data[1:]

        if pkt_id == 0x01:
            # 第一包: LED0~LED4
            self._buf1 = payload
        elif pkt_id == 0x02 and self._buf1 is not None:
            # 第二包: LED5~LED9, 与第一包拼接后显示
            buf2 = payload
            half = NUM_LEDS // 2

            for i in range(half):
                r = self._buf1[i * 3]
                g = self._buf1[i * 3 + 1]
                b = self._buf1[i * 3 + 2]
                self._np[i] = (r, g, b)

            for i in range(half):
                r = buf2[i * 3]
                g = buf2[i * 3 + 1]
                b = buf2[i * 3 + 2]
                self._np[half + i] = (r, g, b)

            self._np.write()
            self._buf1 = None

            # 每 15 帧打印一次 (~1秒)
            self._frame_count += 1
            if self._frame_count % 15 == 0:
                print("帧{}: LED0=({},{},{}) LED4=({},{},{}) LED9=({},{},{})".format(
                    self._frame_count,
                    self._np[0][0], self._np[0][1], self._np[0][2],
                    self._np[4][0], self._np[4][1], self._np[4][2],
                    self._np[9][0], self._np[9][1], self._np[9][2],
                ))

    def _find_name_in_adv(self, adv_data, name):
        """从广播数据中匹配设备名"""
        target = name.encode()
        i = 0
        while i < len(adv_data):
            length = adv_data[i]
            if length == 0:
                break
            if i + 1 >= len(adv_data):
                break
            ad_type = adv_data[i + 1]
            if ad_type in (0x08, 0x09):
                ad_name = adv_data[i + 2 : i + 1 + length]
                if ad_name == target:
                    return True
            i += 1 + length
        return False

    def scan(self):
        """开始扫描 BLE 服务器"""
        if not self._scanning:
            self._scanning = True
            self._addr = None
            self._need_rescan = False
            print("正在扫描 BLE 服务器 ({})...".format(TARGET_NAME))
            self._ble.gap_scan(SCAN_DURATION_MS, SCAN_INTERVAL_US, SCAN_WINDOW_US, True)

    def is_connected(self):
        return self._connected

    def need_rescan(self):
        return self._need_rescan

# ============================================================
# 主程序
# ============================================================

def main():
    np = NeoPixel(Pin(WS2812_PIN, Pin.OUT), NUM_LEDS)
    for i in range(NUM_LEDS):
        np[i] = (0, 0, 0)
    np.write()

    client = BLELedClient(np)
    client.scan()

    print("BLE Client 已启动, 等待连接...")

    while True:
        # 在主循环中处理重连，避免在 IRQ 回调中操作 BLE
        if client.need_rescan() and not client.is_connected():
            time.sleep_ms(3000)
            client.scan()

        time.sleep_ms(100)

# 异常恢复
while True:
    try:
        main()
    except Exception as e:
        print("异常:", e)
        time.sleep(3)
