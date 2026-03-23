#!/usr/bin/env python3
"""
MS60-3015 BSD Radar - PC端解析器 (AT6010 HCI协议)
波特率: 921600
自动上报帧: 5A | LEN | TYPE(0x07) | u16 obj_num | u16 rsv | [s8 r, s8 a, s8 v, u8 id]×n | CHECK

用法:
    python bsd_com_monitor.py COM48
    python bsd_com_monitor.py COM48 --raw
"""
import sys
import struct
import time
import serial

BAUD     = 921600
BSD_TYPE = 0x07

# ── AT6010 使能命令 ───────────────────────────────────────────────────────────
CMD_ENABLE = bytes([0x58, 0xD1, 0x01, 0x01, 0x2B, 0x01])

# ── AT6010 HCI 自动上报帧解析 ────────────────────────────────────────────────
class AT6010Parser:
    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes):
        """返回 [(range_m, angle_deg, velo_ms, id), ...] 列表"""
        self._buf += data
        results = []
        while True:
            idx = self._buf.find(0x5A)
            if idx < 0:
                self._buf.clear()
                break
            if idx > 0:
                del self._buf[:idx]
            if len(self._buf) < 3:
                break
            length = self._buf[1]
            total  = 3 + length          # HEAD(1) + LEN(1) + PAYLOAD(len) + CHECK(1)
            if len(self._buf) < total:
                break
            frame = bytes(self._buf[:total])
            del self._buf[:total]

            # checksum: sum(frame[:-1]) & 0xFF
            if (sum(frame[:-1]) & 0xFF) != frame[-1]:
                continue
            frame_type = frame[2]
            if frame_type != BSD_TYPE:
                continue

            payload = frame[3:-1]        # skip HEAD, LEN, TYPE, CHECK
            if len(payload) < 4:
                continue
            obj_num = struct.unpack_from('<H', payload, 0)[0]
            offset  = 4
            for _ in range(obj_num):
                if offset + 4 > len(payload):
                    break
                r, a, v, tid = struct.unpack_from('bbbB', payload, offset)
                results.append((r, a, v, tid))
                offset += 4
        return results


# ── 主程序 ───────────────────────────────────────────────────────────────────
def main():
    port    = sys.argv[1] if len(sys.argv) > 1 else 'COM48'
    raw_dbg = '--raw' in sys.argv

    print(f"MS60-3015 BSD Monitor | {port} @ {BAUD} (AT6010 HCI)")
    print("=" * 55)

    parser = AT6010Parser()
    frame_count = 0

    try:
        with serial.Serial(port, BAUD, timeout=0.5) as ser:
            print(f"[OK] 已连接 {port}")
            ser.reset_input_buffer()

            # 发使能命令
            ser.write(CMD_ENABLE)
            time.sleep(0.3)
            ack = ser.read(16)
            if ack:
                print(f"[EN] 使能ACK: {ack.hex()}")
            ser.reset_input_buffer()
            print("[>>] 等待目标... (BSD模式: 仅检测到目标时上报)")

            while True:
                chunk = ser.read(256)
                if not chunk:
                    continue
                if raw_dbg:
                    print(f"  RAW: {' '.join(f'{b:02X}' for b in chunk)}")

                for r, a, v, tid in parser.feed(chunk):
                    frame_count += 1
                    zone   = 'LEFT' if a < -13 else ('RIGHT' if a > 13 else 'CENTER')
                    threat = 'DANGER' if abs(r) < 1 else ('WARN' if abs(r) < 2 else 'OK')
                    print(f"[#{frame_count:5d}] r={r:+4d}m  a={a:+4d}°  v={v:+4d}m/s  "
                          f"id={tid}  zone={zone:6s}  [{threat}]")

    except serial.SerialException as e:
        print(f"[ERR] {e}")
    except KeyboardInterrupt:
        print(f"\n[STOP] 共接收 {frame_count} 帧")


if __name__ == '__main__':
    main()
