"""BLE receiver — connect to XR_HUD_ESP32 and feed packets into SharedState.

Uses `bleak`. Runs in its own daemon thread with an asyncio loop so the
pygame main loop stays responsive. Gracefully degrades to a no-op when
bleak isn't installed or no adapter is present.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

from .hud_data import SharedState, parse_packet

log = logging.getLogger(__name__)

DEVICE_NAME = "XR_HUD_ESP32"
SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
CHAR_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"

SCAN_TIMEOUT = 8.0
RECONNECT_DELAY = 3.0


class BleReceiver:
    def __init__(self, state: SharedState) -> None:
        self.state = state
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._buffer = ""

    def start(self) -> bool:
        try:
            import bleak  # noqa: F401
        except ImportError:
            log.warning("bleak not installed; BLE disabled. `pip install bleak`")
            self.state.set_connected(False, "bleak missing")
            return False
        self._thread = threading.Thread(target=self._run, name="ble-rx", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    # ----------------------------------------------------------------------
    def _run(self) -> None:
        try:
            asyncio.run(self._loop())
        except Exception as e:  # pragma: no cover
            log.exception("BLE thread crashed: %s", e)
            self.state.set_connected(False, f"BLE crashed: {e}")

    async def _loop(self) -> None:
        from bleak import BleakClient, BleakScanner

        while not self._stop.is_set():
            self.state.set_connected(False, "正在搜索 ESP32...")
            try:
                device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=SCAN_TIMEOUT)
            except Exception as e:
                self.state.set_connected(False, f"扫描失败: {e}")
                await asyncio.sleep(RECONNECT_DELAY)
                continue
            if device is None:
                self.state.set_connected(False, "未找到 ESP32，重试中...")
                await asyncio.sleep(RECONNECT_DELAY)
                continue
            self.state.set_connected(False, "正在连接...")
            try:
                async with BleakClient(device) as client:
                    self.state.set_connected(True, "已连接")
                    self._buffer = ""

                    def on_notify(_handle: int, data: bytearray) -> None:
                        try:
                            text = data.decode("utf-8", errors="replace")
                        except Exception:
                            return
                        self._buffer += text
                        while "\n" in self._buffer:
                            line, self._buffer = self._buffer.split("\n", 1)
                            parse_packet(line, self.state)

                    await client.start_notify(CHAR_UUID, on_notify)
                    while client.is_connected and not self._stop.is_set():
                        await asyncio.sleep(0.5)
                    try:
                        await client.stop_notify(CHAR_UUID)
                    except Exception:
                        pass
            except Exception as e:
                self.state.set_connected(False, f"连接异常: {e}")
                await asyncio.sleep(RECONNECT_DELAY)
                continue
            self.state.set_connected(False, "已断开，重连中...")
            await asyncio.sleep(RECONNECT_DELAY)
