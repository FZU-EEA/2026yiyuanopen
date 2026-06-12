"""
BSD 雷达 - AT6010 HCI 协议解析
波特率: 921600, ESP32S3: 雷达TX->GPIO10(RX), 雷达RX->GPIO11(TX)
自动上报帧格式: 5A | LEN | TYPE | payload... | CHECK
TYPE=7 为 BSD 目标信息
"""

from machine import UART, Pin
import struct
import time

uart = UART(1, baudrate=921600, tx=Pin(11), rx=Pin(10), rxbuf=1024)
time.sleep_ms(200)

_buf = bytearray()


def calc_check(data):
    return sum(data) & 0xFF


def _feed(new_bytes):
    global _buf
    if new_bytes:
        _buf += new_bytes

    results = []
    while len(_buf) >= 3:
        # 找 5A 帧头
        idx = _buf.find(b'\x5A')
        if idx < 0:
            _buf = bytearray()
            break
        if idx > 0:
            _buf = _buf[idx:]

        if len(_buf) < 3:
            break

        llen = _buf[1]           # LEN = TYPE + payload 字节数
        frame_total = 1 + 1 + llen + 1   # 5A + LEN + payload + CHECK

        if len(_buf) < frame_total:
            break                # 等待更多数据

        frame = _buf[:frame_total]

        # 校验 CHECK
        check_calc = calc_check(frame[:-1])
        if check_calc != frame[-1]:
            _buf = _buf[1:]      # 跳过这个 5A 继续
            continue

        typ  = frame[2]
        payload = frame[3:-1]    # TYPE 之后到 CHECK 之前

        if typ == 0x07:          # BSD 目标信息
            objs = _parse_bsd(payload)
            if objs is not None:
                results.append(objs)

        _buf = _buf[frame_total:]

    return results


def _parse_bsd(payload):
    """解析 BSD payload, 返回目标列表 [(range_m, angle_deg, velo_ms, obj_id), ...]"""
    if len(payload) < 4:
        return None
    obj_num = struct.unpack('<H', payload[0:2])[0]
    # reserved 2 bytes
    targets = []
    offset = 4
    for i in range(obj_num):
        if offset + 4 > len(payload):
            break
        r = struct.unpack('b', bytes([payload[offset]]))[0]     # s8 range m
        a = struct.unpack('b', bytes([payload[offset+1]]))[0]   # s8 angle deg
        v = struct.unpack('b', bytes([payload[offset+2]]))[0]   # s8 velo m/s
        oid = payload[offset+3]
        targets.append((r, a, v, oid))
        offset += 4
    return targets


def run():
    global _buf
    _buf = bytearray()
    print("BSD 雷达启动 (921600, TX=GPIO11, RX=GPIO10)")
    print("只有速度 >6km/h 的接近目标才会触发")
    print("-" * 40)

    no_data = 0
    while True:
        chunk = uart.read(128)
        if chunk:
            no_data = 0
            for targets in _feed(chunk):
                if not targets:
                    continue
                for r, a, v, oid in targets:
                    warn = " !! 警告 !!" if abs(v) > 5 else ""
                    print("目标[{}]: {:.0f}m  角度:{:+d}°  速度:{:+d}m/s{}".format(
                        oid, r, a, v, warn))
        else:
            no_data += 1
            if no_data % 60 == 0:
                print("[无数据 {}s]".format(no_data // 20))
        time.sleep_ms(50)


def raw_dump(seconds=5):
    """打印原始 HCI 帧，调试用"""
    print("=== RAW HCI DUMP {}s ===".format(seconds))
    deadline = time.ticks_add(time.ticks_ms(), seconds * 1000)
    total = 0
    buf = bytearray()
    while time.ticks_diff(deadline, time.ticks_ms()) > 0:
        d = uart.read(64)
        if d:
            buf += d
            total += len(d)
        time.sleep_ms(20)
    print("共 {} 字节".format(total))
    # 按12字节对齐显示
    for i in range(0, min(len(buf), 120), 12):
        frame = buf[i:i+12]
        if len(frame) == 12 and frame[2] == 0x07:
            # BSD帧，解析出来
            p = frame[3:-1]
            if len(p) >= 4:
                num = struct.unpack('<H', p[0:2])[0]
                suffix = ""
                if num > 0 and len(p) >= 8:
                    r = struct.unpack('b', bytes([p[4]]))[0]
                    a = struct.unpack('b', bytes([p[5]]))[0]
                    v = struct.unpack('b', bytes([p[6]]))[0]
                    suffix = " => BSD: {}目标 r={}m a={}° v={}m/s".format(num,r,a,v)
                print(' '.join('{:02X}'.format(b) for b in frame) + suffix)
            else:
                print(' '.join('{:02X}'.format(b) for b in frame))
        else:
            print(' '.join('{:02X}'.format(b) for b in frame))


if __name__ == "__main__":
    raw_dump(3)
    run()
