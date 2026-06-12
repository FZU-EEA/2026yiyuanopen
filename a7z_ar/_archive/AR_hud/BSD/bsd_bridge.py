"""
BSD 雷达桥接脚本 - 运行在 ESP32S3
将 AT6010 HCI 数据解析后以文本格式输出到 USB 串口
输出格式: BSD:<n>[;<r>,<a>,<v>,<id>]...\n
  n=0 表示无目标 (心跳)
波特率: 921600, 雷达TX->GPIO10(RX), 雷达RX->GPIO11(TX)
"""

from machine import UART, Pin
import time, struct, sys

uart = UART(1, baudrate=921600, tx=Pin(11), rx=Pin(10), rxbuf=512)
_buf  = bytearray()
FADE_MS   = 800    # 目标消失时间
OUT_MS    = 150    # 输出间隔


def _process():
    """从缓冲区提取完整 HCI 帧，返回 BSD 目标列表"""
    global _buf
    results = []
    while len(_buf) >= 4:
        idx = _buf.find(b'\x5a')
        if idx < 0:
            _buf = bytearray(); break
        if idx > 0:
            _buf = _buf[idx:]
        if len(_buf) < 3:
            break
        total = 3 + _buf[1]
        if len(_buf) < total:
            break
        frame = bytes(_buf[:total])
        _buf  = _buf[total:]
        if (sum(frame[:-1]) & 0xFF) != frame[-1]:
            _buf = bytes([0x5a]) + _buf  # rewind past bad frame
            continue
        if frame[2] != 0x07:   # only BSD
            continue
        payload = frame[3:-1]
        if len(payload) < 4:
            continue
        num = struct.unpack('<H', payload[0:2])[0]
        off = 4
        for _ in range(min(num, 8)):
            if off + 4 > len(payload):
                break
            r  = struct.unpack('b', bytes([payload[off]]))[0]
            a  = struct.unpack('b', bytes([payload[off+1]]))[0]
            v  = struct.unpack('b', bytes([payload[off+2]]))[0]
            oid = payload[off+3]
            results.append((r, a, v, oid))
            off += 4
    return results


active   = {}      # oid -> (r, a, v, ts_ms)
last_out = time.ticks_ms()

print("BSD_BRIDGE_READY")

while True:
    chunk = uart.read(128)
    now   = time.ticks_ms()

    if chunk:
        _buf += chunk
        for r, a, v, oid in _process():
            active[oid] = (r, a, v, now)

    # 清除过期目标
    for k in [k for k, val in active.items()
              if time.ticks_diff(now, val[3]) > FADE_MS]:
        del active[k]

    # 定期输出
    if time.ticks_diff(now, last_out) >= OUT_MS:
        last_out = now
        parts = ['BSD:{}'.format(len(active))]
        for oid, (r, a, v, _) in active.items():
            parts.append('{},{},{},{}'.format(r, a, v, oid))
        sys.stdout.write(';'.join(parts) + '\n')

    time.sleep_ms(15)
