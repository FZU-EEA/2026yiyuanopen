# -*- coding: UTF-8 -*-
# glove_ble.py - BLE GATT Server via the CLI-firmware bridge (FCM360W, QuecPython v1.12)
#
# Channel model (ar-network-spec 22 section 3):
#   QPY --UART2 TX (GPIO13/J2-5) --wire--> UART0 RX (GPIO5/J1-2)  : commands to CLI
#   CLI --UART0 TX (GPIO6/J1-3)  --wire--> UART2 RX (GPIO17/J2-4) : OK/ERROR + BLE events
#
# CLI command set unlocked by "ble_switch_mode ecr_ble_cmd" (NOT persistent: every
# boot must re-run the unlock sequence). GATT layout is fixed by the CLI firmware:
#   service 0x180B (handle 14)
#     0x2A2D write       handle 16  <- control writes from the central (A7Z)
#     0x2A2F notify/ind  handle 19  -> input frames (CCCD = handle 20 == 0x14)
#     0x2A2E read/write  handle 22  -> status value
#
# Validated end-to-end 2026-06-12, see FCM360W_BLE修复报告.md.

import utime
import _thread
from machine import UART

# fixed handles of CLI service 0 (measured on FCM360WAAR11A02_CC)
HANDLE_CONTROL = 16      # 0x10
HANDLE_NOTIFY = 19       # 0x13
HANDLE_NOTIFY_CCCD = 20  # 0x14
HANDLE_STATUS = 22       # 0x16

ADV_CMD = 'ble start_adv 1 0x30 0x30 7'  # type=1 connectable, 30 ms, ch 37/38/39


class BleCli(object):
    """Owns UART2 and the CLI BLE state machine. Thread-safe notify/status."""

    def __init__(self, dev_name='glove_L', use_echoclose=False):
        self.dev_name = dev_name
        self.use_echoclose = use_echoclose
        self.conn = -1               # conn_handle, -1 = no link
        self.subscribed = False      # central wrote CCCD of the notify char
        self.adv_on = False
        self.cmd_fail_streak = 0
        self.on_control = None       # callback(cmd_hex_bytes) - set by app
        self.on_link_change = None   # callback(connected_bool) - optional

        self._uart = UART(UART.UART2, 115200, 8, 0, 1, 0)
        self._txlock = _thread.allocate_lock()
        self._rxline = b''
        self._wait_token = None      # substring being awaited by _cmd()
        self._wait_hit = 0           # 0 pending, 1 OK, -1 ERROR
        self._alive = True
        _thread.stack_size(8 * 1024)
        _thread.start_new_thread(self._reader, ())

    # ---------- low level ----------

    def _write(self, line):
        # single writer at a time; CLI parses line-oriented input
        if isinstance(line, str):
            line = line.encode()
        self._txlock.acquire()
        try:
            self._uart.write(line + b'\r\n')
        finally:
            self._txlock.release()

    def _cmd(self, line, ok_token='OK', timeout_ms=2000):
        """Send one CLI command, wait for OK/ERROR seen by the reader thread."""
        self._wait_hit = 0
        self._wait_token = ok_token.encode() if isinstance(ok_token, str) else ok_token
        self._write(line)
        t0 = utime.ticks_ms()
        while utime.ticks_diff(utime.ticks_ms(), t0) < timeout_ms:
            if self._wait_hit != 0:
                break
            utime.sleep_ms(5)
        hit = self._wait_hit
        self._wait_token = None
        if hit == 1:
            self.cmd_fail_streak = 0
            return True
        self.cmd_fail_streak += 1
        print('[ble] cmd failed (%d): %s' % (self.cmd_fail_streak, line))
        return False

    # ---------- reader thread ----------

    def _reader(self):
        while self._alive:
            try:
                n = self._uart.any()
                if not n:
                    utime.sleep_ms(5)
                    continue
                data = self._uart.read(n)
                if not data:
                    continue
                self._rxline += data
                while b'\n' in self._rxline:
                    idx = self._rxline.find(b'\n')
                    line = self._rxline[:idx].strip()
                    self._rxline = self._rxline[idx + 1:]
                    if line:
                        self._handle_line(line)
            except Exception as e:
                print('[ble] reader exc:', e)
                utime.sleep_ms(100)

    def _handle_line(self, line):
        # command completion (token match takes priority; token stored as bytes)
        tok = self._wait_token
        if tok is not None:
            if tok in line:
                self._wait_hit = 1
            elif b'ERROR' in line:
                self._wait_hit = -1

        # asynchronous BLE events (substrings taken from real CLI logs)
        if b'Connect Success, conn_handle =' in line:
            try:
                self.conn = int(line.split(b'=')[-1].strip(), 0)
            except Exception:
                self.conn = 1
            self.adv_on = False   # firmware auto-stops adv on connect
            print('[ble] connected, conn =', self.conn)
            if self.on_link_change:
                try:
                    self.on_link_change(True)
                except Exception as e:
                    print('[ble] link cb exc:', e)
        elif b'Disconnect_Reason' in line:
            print('[ble] disconnected:', line)
            self.conn = -1
            self.subscribed = False
            if self.on_link_change:
                try:
                    self.on_link_change(False)
                except Exception as e:
                    print('[ble] link cb exc:', e)
            # spec 21 section 9: resume advertising within 1 s
            self._write(ADV_CMD)
        elif b'adv activity success' in line:
            self.adv_on = True
        elif b'Char handle:0x14' in line:
            # CCCD write on the notify characteristic -> central subscribed
            self.subscribed = True
            print('[ble] central subscribed')
        elif b'Char handle:0x10, write_data:' in line:
            # control command from the central (hex ASCII per spec 22 section 3.7)
            payload = line.split(b'write_data:')[-1].strip()
            if self.on_control and payload:
                try:
                    self.on_control(payload)
                except Exception as e:
                    print('[ble] control cb exc:', e)

    # ---------- bring-up ----------

    def _wait_boot_quiet(self, quiet_ms=1000, max_ms=10000):
        t0 = utime.ticks_ms()
        last = utime.ticks_ms()
        while utime.ticks_diff(utime.ticks_ms(), t0) < max_ms:
            if self._uart.any():
                self._uart.read(self._uart.any())
                last = utime.ticks_ms()
            elif utime.ticks_diff(utime.ticks_ms(), last) >= quiet_ms:
                return True
            utime.sleep_ms(20)
        return True  # proceed anyway; commands have their own retries

    def start(self):
        """Unlock CLI BLE, register GATT, start advertising. Returns True on success.
        Re-runnable: call again for full recovery (spec 22 section 3.4)."""
        self._wait_boot_quiet()
        if self.use_echoclose:
            # open question 22 section 8-2: verify event lines survive echoclose
            self._cmd('echoclose')
        steps = (
            ('ble_switch_mode ecr_ble_cmd', 'OK'),
            ('ble init 0', 'OK'),
        )
        for line, tok in steps:
            if not self._cmd(line, tok) and not self._cmd(line, tok):
                return False
        # set GAP name only when NV differs (avoid NV wear; name persists)
        self._wait_hit = 0
        self._wait_token = ('ble_dev_name: ' + self.dev_name).encode()
        self._write('ble get_dev_name')
        utime.sleep_ms(600)
        name_ok = (self._wait_hit == 1)
        self._wait_token = None
        if not name_ok:
            if not self._cmd('ble set_dev_name ' + self.dev_name):
                return False
        return self.advertise()

    def advertise(self):
        if self.conn >= 0:
            return True
        ok = self._cmd(ADV_CMD, 'adv activity success', 3000)
        self.adv_on = ok
        return ok

    # ---------- data path ----------

    def notify(self, hex_payload):
        """Push one input frame (hex bytes from glove_frame.build_input).
        Fire-and-forget: does NOT wait for OK (throughput); reader still
        tracks ERROR lines via cmd_fail_streak heuristics elsewhere."""
        if self.conn < 0 or not self.subscribed:
            return False
        cmd = ('ble notify %d %d ' % (self.conn, HANDLE_NOTIFY)).encode()
        self._write(cmd + hex_payload)
        return True

    def set_status(self, hex_payload):
        """Refresh the readable status characteristic (1 Hz, spec 22 section 3.6)."""
        if self.conn < 0:
            return False
        cmd = ('ble set_char_value %d %d ' % (self.conn, HANDLE_STATUS)).encode()
        self._write(cmd + hex_payload)
        return True

    def stop(self):
        self._alive = False
        try:
            self._cmd('ble stop_adv', 'OK', 1000)
        except Exception:
            pass
