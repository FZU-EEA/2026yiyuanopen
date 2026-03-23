"""
BSD Radar BLE Bridge for ESP32S3
Hardware: 60GHz BSD radar connected via UART1 (TX=GPIO11, RX=GPIO10, 921600 baud)
Protocol: AT6010 HCI  →  BLE Nordic UART Service
Frame format: 5A | LEN | TYPE | payload | CHECK
BSD payload (TYPE=0x07):
    u16 obj_num + u16 reserved + [s8 range_m, s8 angle_deg, s8 velo_ms, u8 id] × obj_num

BLE notify packet: [0xBD][count:u8][r:s8, a:s8, v:s8, id:u8] × count
"""

import bluetooth
import struct
import time
import sys
import neopixel
from machine import UART, Pin

# ── WS2812 LED (GPIO48 onboard NeoPixel) ─────────────────────────────────────
LED_PIN = 48
_np = neopixel.NeoPixel(Pin(LED_PIN), 1)

def _led_color(count: int) -> tuple:
    """Cyan(1 target) → Red(5+ targets), off when 0."""
    if count == 0:
        return (0, 0, 0)
    t = min(count / 5.0, 1.0)          # 0.0 … 1.0
    r = int(180 * t)
    g = int(80  * (1 - t))
    b = int(80  * (1 - t))
    return (r, g, b)

def _led_write(color: tuple):
    _np[0] = color
    _np.write()

# ── UART configuration ────────────────────────────────────────────────────────
UART_ID   = 1
BAUD_RATE = 921600
TX_PIN    = 11
RX_PIN    = 10

# ── AT6010 HCI constants ──────────────────────────────────────────────────────
FRAME_MAGIC    = 0x5A
BSD_TYPE       = 0x07
TARGET_STRUCT  = struct.calcsize("bbbB")   # s8 range, s8 angle, s8 velo, u8 id  = 4 bytes
HEADER_SIZE    = 3                          # MAGIC(1) + LEN(1) + TYPE(1)

# ── BLE / NUS UUIDs ──────────────────────────────────────────────────────────
_NUS_SERVICE_UUID = bluetooth.UUID("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
_NUS_TX_UUID      = bluetooth.UUID("6E400003-B5A3-F393-E0A9-E50E24DCCA9E")  # notify
_NUS_RX_UUID      = bluetooth.UUID("6E400002-B5A3-F393-E0A9-E50E24DCCA9E")  # write

# ── Target lifetime ───────────────────────────────────────────────────────────
TARGET_TIMEOUT_MS = 800     # keep targets for 800 ms then expire
NOTIFY_INTERVAL_MS = 150    # BLE notification period

# ── Advertising payload builder ───────────────────────────────────────────────
def _adv_payload(name: str, services=None, appearance=0):
    payload = bytearray()

    def _append(adtype, value):
        payload.extend(struct.pack("BB", len(value) + 1, adtype) + value)

    # Flags: LE General Discoverable + BR/EDR not supported
    _append(0x01, struct.pack("B", 0x06))

    if name:
        n = name.encode()
        _append(0x09, n)

    if services:
        for uuid in services:
            b = bytes(uuid)
            if len(b) == 2:
                _append(0x03, b)
            elif len(b) == 16:
                _append(0x07, b)

    if appearance:
        _append(0x19, struct.pack("<H", appearance))

    return bytes(payload)


# ── HCI frame parser ──────────────────────────────────────────────────────────
class AT6010Parser:
    """Streaming parser for AT6010 HCI frames."""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes):
        """Feed raw bytes; returns list of parsed BSD target lists."""
        self._buf += data
        results = []
        while True:
            # Find magic byte
            idx = self._buf.find(FRAME_MAGIC)
            if idx < 0:
                self._buf.clear()
                break
            if idx > 0:
                del self._buf[:idx]
            # Need at least MAGIC + LEN + TYPE
            if len(self._buf) < HEADER_SIZE:
                break
            length = self._buf[1]        # payload length (after TYPE byte)
            frame_type = self._buf[2]
            total = HEADER_SIZE + length + 1  # +1 for CHECK byte
            if len(self._buf) < total:
                break                    # wait for more data
            frame = self._buf[:total]
            del self._buf[:total]

            # Verify checksum: sum of all bytes except CHECK, low byte
            check = sum(frame[:-1]) & 0xFF
            if check != frame[-1]:
                print(f"[Parser] Checksum error: expected {frame[-1]:#04x} got {check:#04x}")
                continue

            if frame_type != BSD_TYPE:
                continue               # ignore non-BSD frames

            payload = frame[HEADER_SIZE:-1]
            targets = self._parse_bsd_payload(payload)
            if targets is not None:
                results.append(targets)

        return results

    @staticmethod
    def _parse_bsd_payload(payload: bytes):
        """Parse BSD payload into list of (range, angle, velocity, id) tuples."""
        if len(payload) < 4:
            return None
        obj_num = struct.unpack_from("<H", payload, 0)[0]
        # skip reserved u16 at offset 2
        offset = 4
        targets = []
        for _ in range(obj_num):
            if offset + TARGET_STRUCT > len(payload):
                break
            r, a, v, tid = struct.unpack_from("bbbB", payload, offset)
            targets.append((r, a, v, tid))
            offset += TARGET_STRUCT
        return targets


# ── BLE GATT server ───────────────────────────────────────────────────────────
class BsdBleServer:
    """Nordic UART Service BLE server that streams BSD radar data."""

    def __init__(self):
        self._ble = bluetooth.BLE()
        self._ble.active(True)
        self._ble.irq(self._irq)
        self._notify_count = 0
        self._probe_fail_count = 0   # consecutive full-probe failures → re-advertise
        self.ble_connected = False   # flag read by main loop for LED

        # Register GATT service
        tx_char = (
            _NUS_TX_UUID,
            bluetooth.FLAG_NOTIFY,
        )
        rx_char = (
            _NUS_RX_UUID,
            bluetooth.FLAG_WRITE | bluetooth.FLAG_WRITE_NO_RESPONSE,
        )
        nus_service = (_NUS_SERVICE_UUID, (tx_char, rx_char))
        ((self._tx_handle, self._rx_handle),) = self._ble.gatts_register_services(
            (nus_service,)
        )

        self._connections = set()
        self._active_handle = None   # cached working conn_handle
        self._needs_advertise = False
        self._adv_payload = _adv_payload(name="BSD-Radar")
        self._advertise()

    # ── IRQ handler ──────────────────────────────────────────────────────────
    def _irq(self, event, data):
        try:
            sys.stdout.write(f"[IRQ] event={event}\n")
            if event == bluetooth.IRQ_CENTRAL_CONNECT:
                conn_handle, addr_type, addr = data
                self._connections.add(conn_handle)
                self._active_handle = conn_handle
                self.ble_connected = True
                sys.stdout.write(f"[BLE] Connected handle={conn_handle}\n")

            elif event == bluetooth.IRQ_CENTRAL_DISCONNECT:
                conn_handle, addr_type, addr = data
                self._connections.discard(conn_handle)
                if self._active_handle == conn_handle:
                    self._active_handle = None
                self.ble_connected = len(self._connections) > 0
                sys.stdout.write(f"[BLE] Disconnected handle={conn_handle}\n")
                self._needs_advertise = True

            elif event == bluetooth.IRQ_GATTS_WRITE:
                conn_handle, value_handle = data
                if conn_handle not in self._connections:
                    self._connections.add(conn_handle)
                    self._active_handle = conn_handle
                    self.ble_connected = True
                    sys.stdout.write(f"[BLE] Connected via WRITE handle={conn_handle}\n")

        except Exception as e:
            sys.stdout.write(f"[IRQ ERR] event={event} err={e}\n")

    def _advertise(self, interval_us=150_000):
        try:
            self._ble.gap_advertise(None)           # stop first
        except Exception:
            pass
        self._ble.gap_advertise(interval_us, adv_data=self._adv_payload)
        sys.stdout.write("[BLE] Advertising as BSD-Radar ...\n")

    def check_advertise(self):
        """Call from main loop to safely restart advertising after disconnect."""
        if self._needs_advertise:
            self._needs_advertise = False
            time.sleep_ms(100)   # small delay for BLE stack to settle
            self._advertise()

    # ── Notify clients ───────────────────────────────────────────────────────
    def notify(self, targets):
        """Send BSD notify packet to all connected centrals.

        Packet: [0xBD][count:u8][r:s8, a:s8, v:s8, id:u8] × count
        """
        count = min(len(targets), 20)    # cap to keep within MTU
        buf = bytearray(2 + count * 4)
        buf[0] = 0xBD
        buf[1] = count
        offset = 2
        for r, a, v, tid in targets[:count]:
            struct.pack_into("bbbB", buf, offset, r, a, v, tid)
            offset += 4

        # Use cached handle first; if stale, probe 1-6 to find active connection.
        # NimBLE assigns conn_handle starting at 1 (not 0).
        # gatts_notify fails fast on wrong handles, so probing is safe.
        if self._active_handle is not None:
            handles = [self._active_handle]
        else:
            handles = list(range(1, 7))   # probe handles 1..6

        sent = False
        for conn_handle in handles:
            try:
                self._ble.gatts_notify(conn_handle, self._tx_handle, buf)
                if self._active_handle != conn_handle:
                    self._active_handle = conn_handle
                    sys.stdout.write(f"[BLE] Found handle={conn_handle}\n")
                self._notify_count += 1
                if self._notify_count <= 5 or self._notify_count % 20 == 0:
                    sys.stdout.write(f"[BLE] Notify #{self._notify_count} {len(buf)}B\n")
                self._probe_fail_count = 0
                sent = True
                break   # success
            except Exception:
                if conn_handle == self._active_handle:
                    self._active_handle = None   # cached handle went stale

        if not sent:
            self._probe_fail_count += 1
            if self._probe_fail_count >= 20:   # ~3 s at 150 ms interval
                self._probe_fail_count = 0
                self._needs_advertise = True
                sys.stdout.write("[BLE] Notify timeout, re-advertising\n")

    @property
    def connected(self):
        return True   # always attempt; probe loop skips quickly on failure


# ── Target cache with expiry ──────────────────────────────────────────────────
class TargetCache:
    """Stores the latest radar targets and expires stale ones."""

    def __init__(self, timeout_ms: int = TARGET_TIMEOUT_MS):
        self._timeout = timeout_ms
        self._targets = {}   # id → (range, angle, velocity, id, timestamp_ms)

    def update(self, targets):
        now = time.ticks_ms()
        for r, a, v, tid in targets:
            self._targets[tid] = (r, a, v, tid, now)

    def get_active(self):
        now = time.ticks_ms()
        active = []
        expired = []
        for tid, entry in self._targets.items():
            r, a, v, _id, ts = entry
            if time.ticks_diff(now, ts) <= self._timeout:
                active.append((r, a, v, _id))
            else:
                expired.append(tid)
        for tid in expired:
            del self._targets[tid]
        return active


# ── Main loop ─────────────────────────────────────────────────────────────────
def main():
    print("[BSD] Initializing UART1 ...")
    uart = UART(
        UART_ID,
        baudrate=BAUD_RATE,
        tx=Pin(TX_PIN),
        rx=Pin(RX_PIN),
        rxbuf=4096,
    )

    print("[BSD] Initializing BLE server ...")
    server  = BsdBleServer()
    parser  = AT6010Parser()
    cache   = TargetCache(TARGET_TIMEOUT_MS)

    last_notify  = time.ticks_ms()
    last_led_tog = time.ticks_ms()
    led_on       = False

    _led_write((0, 0, 0))          # ensure LED off at startup

    last_adv_check = time.ticks_ms()
    ADV_WATCHDOG_MS = 5000   # restart advertising every 5s when not connected

    print("[BSD] Entering main loop ...")
    while True:
        # ── Re-advertise: after disconnect IRQ, or watchdog every 5s ─────────
        server.check_advertise()
        now_check = time.ticks_ms()
        if not server.connected and time.ticks_diff(now_check, last_adv_check) >= ADV_WATCHDOG_MS:
            server._advertise()
            last_adv_check = now_check

        # ── Read UART ────────────────────────────────────────────────────────
        if uart.any():
            raw = uart.read(512)
            if raw:
                parsed_frames = parser.feed(raw)
                for targets in parsed_frames:
                    cache.update(targets)
                    if targets:
                        print(f"[Radar] {len(targets)} target(s): {targets}")

        now = time.ticks_ms()

        # ── BLE notify + stdout 上报 ──────────────────────────────────────────
        if time.ticks_diff(now, last_notify) >= NOTIFY_INTERVAL_MS:
            active = cache.get_active()
            count  = len(active)

            # BLE
            if server.connected:
                server.notify(active)

            # 上位机串口输出 BSD:n:C/D;r,a,v,id;...  (C=connected D=disconnected)
            state = 'C' if server.connected else 'D'
            line = f"BSD:{count}:{state}"
            for r, a, v, tid in active:
                line += f";{r},{a},{v},{tid}"
            sys.stdout.write(line + '\n')

            last_notify = now

        # ── WS2812 flash ──────────────────────────────────────────────────────
        active_now = cache.get_active()
        count      = len(active_now)
        if server.ble_connected and count == 0:
            # BLE connected but no targets → steady white (dim)
            if not led_on:
                led_on = True
                _led_write((30, 30, 30))
        elif count > 0:
            # flash faster as targets increase: 400ms → 100ms
            flash_ms = max(100, 400 - count * 60)
            if time.ticks_diff(now, last_led_tog) >= flash_ms:
                led_on = not led_on
                _led_write(_led_color(count) if led_on else (0, 0, 0))
                last_led_tog = now
        else:
            if led_on:
                led_on = False
                _led_write((0, 0, 0))

        # ── Yield to MicroPython scheduler ───────────────────────────────────
        time.sleep_ms(5)


if __name__ == "__main__":
    main()
