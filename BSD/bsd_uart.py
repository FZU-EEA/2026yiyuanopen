"""
AT6010 BSD Radar -> USB-Serial for ESP32S3
Hardware : 60GHz BSD radar <- UART1 TX=GPIO11 RX=GPIO10 921600 baud
Protocol : AT6010 HCI  frame: 5A | LEN | TYPE(0x07) | payload | CHECK
BSD payload: u16 obj_num + u16 rsv + [s8 range_m, s8 angle_deg, s8 velo_ms, u8 id] × n
Output   : USB-CDC stdout  -> BSD:{count};r,a,v,id;...  every 150 ms
LED      : off=no target / dim-white=idle / flash=target detected
Note     : Radar only transmits when a target is detected (BSD trigger mode)
"""
import struct
import sys
import time
import neopixel
from machine import UART, Pin

# ── LED ───────────────────────────────────────────────────────────────────────
_np = neopixel.NeoPixel(Pin(48), 1)

def _led(r, g, b):
    _np[0] = (r, g, b)
    _np.write()

# ── UART to AT6010 BSD radar ──────────────────────────────────────────────────
_uart = UART(1, baudrate=921600, tx=Pin(11), rx=Pin(10), rxbuf=4096)

# ── AT6010 使能命令（若已保存Flash可省略，保留此处更保险）────────────────────
_CMD_ENABLE = b'\x58\xD1\x01\x01\x2B\x01'

# ── AT6010 HCI constants ──────────────────────────────────────────────────────
FRAME_MAGIC   = 0x5A
BSD_TYPE      = 0x07
HEADER_SIZE   = 3          # MAGIC(1) + LEN(1) + TYPE(1)
TARGET_SIZE   = 4          # s8 range, s8 angle, s8 velo, u8 id

_TIMEOUT_MS   = 800        # target expiry if no fresh frame
_INTERVAL_MS  = 150        # serial output period


# ── AT6010 streaming parser ───────────────────────────────────────────────────
class AT6010Parser:
    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes):
        """Return list of target tuples (range_m, angle_deg, velo_ms, id)."""
        self._buf += data
        results = []
        while True:
            idx = self._buf.find(FRAME_MAGIC)
            if idx < 0:
                self._buf.clear()
                break
            if idx > 0:
                del self._buf[:idx]
            if len(self._buf) < HEADER_SIZE:
                break
            length     = self._buf[1]   # payload bytes after TYPE
            frame_type = self._buf[2]
            total      = HEADER_SIZE + length + 1   # +1 CHECK
            if len(self._buf) < total:
                break
            frame = bytes(self._buf[:total])
            del self._buf[:total]

            # verify checksum
            if (sum(frame[:-1]) & 0xFF) != frame[-1]:
                continue
            if frame_type != BSD_TYPE:
                continue

            payload = frame[HEADER_SIZE:-1]
            if len(payload) < 4:
                continue
            obj_num = struct.unpack_from('<H', payload, 0)[0]
            offset  = 4  # skip reserved u16
            for _ in range(obj_num):
                if offset + TARGET_SIZE > len(payload):
                    break
                r, a, v, tid = struct.unpack_from('bbbB', payload, offset)
                results.append((r, a, v, tid))
                offset += TARGET_SIZE

        return results


# ── Target cache with expiry ──────────────────────────────────────────────────
class TargetCache:
    def __init__(self):
        self._targets = {}   # id → (r, a, v, id, ts_ms)

    def update(self, targets):
        now = time.ticks_ms()
        for r, a, v, tid in targets:
            self._targets[tid] = (r, a, v, tid, now)

    def active(self):
        now = time.ticks_ms()
        out, expired = [], []
        for tid, entry in self._targets.items():
            r, a, v, _id, ts = entry
            if time.ticks_diff(now, ts) <= _TIMEOUT_MS:
                out.append((r, a, v, _id))
            else:
                expired.append(tid)
        for tid in expired:
            del self._targets[tid]
        return out


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = AT6010Parser()
    cache  = TargetCache()
    t_out  = time.ticks_ms()
    t_led  = time.ticks_ms()
    led_on = False
    _led(0, 0, 0)

    # 发送使能命令，等回复
    _uart.write(_CMD_ENABLE)
    time.sleep_ms(400)
    if _uart.any():
        _uart.read(16)   # 丢弃 ACK

    sys.stdout.write("BSD_READY\n")

    while True:
        # ── Read BSD radar UART ───────────────────────────────────────────────
        if _uart.any():
            raw = _uart.read(512)
            if raw:
                targets = parser.feed(raw)
                if targets:
                    cache.update(targets)

        now    = time.ticks_ms()
        active = cache.active()
        count  = len(active)

        # ── Serial output  BSD:{count};r,a,v,id;... ──────────────────────────
        if time.ticks_diff(now, t_out) >= _INTERVAL_MS:
            if count > 0:
                line = f"BSD:{count}"
                for r, a, v, tid in active:
                    line += f";{r},{a},{v},{tid}"
                sys.stdout.write(line + '\n')
            else:
                sys.stdout.write("BSD:0\n")
            t_out = now

        # ── LED flash when target detected ────────────────────────────────────
        if count > 0:
            flash_ms = max(100, 400 - count * 60)
            if time.ticks_diff(now, t_led) >= flash_ms:
                led_on = not led_on
                r = min(180, 60 * count)
                g = max(0, 80 - count * 16)
                _led(r, g, 0) if led_on else _led(0, 0, 0)
                t_led = now
        elif led_on:
            led_on = False
            _led(0, 0, 0)

        time.sleep_ms(5)


if __name__ == "__main__":
    main()
