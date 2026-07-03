"""DSLamp BLE driver — bleak GATT central for Wi-Fi provisioning + direct control.

The board itself acts as the BLE **central** (instead of a phone's Web Bluetooth,
as `Death Stranding Table Lamp/code/provisioner.html` did). It scans for
`DSLamp-*` peripherals, connects GATT, and writes the same JSON command protocol
(§4 of `Death Stranding Table Lamp/PROTOCOL.md`) to the CMD characteristic —
crucially the Wi-Fi provisioning command `{"wifi":{"ssid":..,"password":..}}` —
while reading/subscribing the STATE characteristic for confirmation
(`wifi:true` then `mqtt:true`).

GATT contract (from provisioner.html / PROTOCOL.md §2), firmware unchanged:
  • name prefix  DSLamp-{SUFFIX}
  • Service      4f4f4d43-4c41-4d50-0001-000000000000
  • CMD  char    …-0001  (write, UTF-8 JSON)
  • STATE char   …-0002  (read + notify, UTF-8 JSON)

No bonding — the peripheral uses Just Works, same as Web Bluetooth.

WS frames (pushed via broadcast, mirroring the other Phase 8 drivers' raw
`{"type": ...}` dicts so the existing /api/ws and /api/ar/ws clients see them):
  • {"type": "ble_scan_result",      "scanning": bool, "devices": [...]}
  • {"type": "ble_lamp_state",       "addr": "..", "state": {...}}
  • {"type": "ble_provision_status", "addr": "..", "state": "...", "message": ".."}
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Optional

from . import Broadcast

try:
    from bleak import BleakClient, BleakScanner
    _HAVE_BLEAK = True
except ImportError:  # keep the backend bootable if bleak isn't installed yet
    _HAVE_BLEAK = False

log = logging.getLogger(__name__)

SVC_UUID = "4f4f4d43-4c41-4d50-0001-000000000000"
CMD_UUID = "4f4f4d43-4c41-4d50-0001-000000000001"
STATE_UUID = "4f4f4d43-4c41-4d50-0001-000000000002"
NAME_PREFIX = "DSLamp-"

DEFAULT_SCAN_SECS = 6.0
WIFI_TIMEOUT = 25.0      # 等灯连上 Wi-Fi 的上限
MQTT_TIMEOUT = 10.0      # Wi-Fi 后再等 MQTT 上线(尽力,超时不算失败)


class DslampBleError(RuntimeError):
    pass


class DslampBleDriver:
    """板子当 BLE 主机:扫 DSLamp-*、GATT 连接、写命令(含配网)、读/订阅状态。"""

    def __init__(self, scan_secs: float = DEFAULT_SCAN_SECS):
        self._scan_secs = max(1.0, float(scan_secs))
        self._broadcast: Optional[Broadcast] = None
        # 串行化适配器占用(bleak 扫描/连接互不重入;注意与 bluetooth.py 的
        # bluetoothctl 经典扫描仍可能争 hci0,配网是用户手动触发且短暂,一般不并发)。
        self._lock = asyncio.Lock()
        self._clients: dict[str, "BleakClient"] = {}          # addr -> 已连 client
        self._states: dict[str, dict] = {}                    # addr -> 最近 STATE
        self._watchers: dict[str, tuple] = {}                 # addr -> (wifi_fut, mqtt_fut)

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast

    async def stop(self) -> None:
        for client in list(self._clients.values()):
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self._clients.clear()

    # -- read API used by HTTP handlers ----------------------------------

    def state(self, addr: str) -> Optional[dict]:
        return self._states.get(addr)

    # -- scan ------------------------------------------------------------

    async def scan(self, timeout: Optional[float] = None) -> list[dict]:
        _require_bleak()
        secs = float(timeout) if timeout else self._scan_secs
        # 用 detection_callback + 主动扫描收集整个窗口内的广播,比一次性
        # BleakScanner.discover() 更稳:后者对已进 BlueZ 缓存的设备容易漏报。
        seen: dict[str, tuple] = {}

        def _cb(dev, adv) -> None:
            name = adv.local_name or dev.name or ""
            if name.startswith(NAME_PREFIX):
                rssi = adv.rssi if adv.rssi is not None else 0
                seen[dev.address] = (name, int(rssi))

        async with self._lock:
            await self._push_scan(True, [])
            try:
                scanner = BleakScanner(detection_callback=_cb, scanning_mode="active")
                await scanner.start()
                await asyncio.sleep(secs)
                await scanner.stop()
            except Exception as e:  # noqa: BLE001
                await self._push_scan(False, [])
                raise DslampBleError(f"BLE 扫描失败: {e}")
        devices = [
            {"addr": addr, "name": name, "rssi": rssi, "suffix": name[len(NAME_PREFIX):]}
            for addr, (name, rssi) in seen.items()
        ]
        devices.sort(key=lambda d: -d["rssi"])
        await self._push_scan(False, devices)
        return devices

    # -- connect / commands ----------------------------------------------

    async def connect(self, addr: str) -> dict:
        _require_bleak()
        async with self._lock:
            client = self._clients.get(addr)
            if client is not None and client.is_connected:
                return self._states.get(addr, {})
            client = BleakClient(addr, disconnected_callback=self._on_disc(addr))
            try:
                await client.connect()
                await client.start_notify(STATE_UUID, self._notify_cb(addr))
                raw = await client.read_gatt_char(STATE_UUID)
            except Exception as e:  # noqa: BLE001
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                raise DslampBleError(f"BLE 连接 {addr} 失败: {e}")
            self._clients[addr] = client
        state = self._parse_state(bytes(raw)) or {}
        self._states[addr] = state
        await self._push_state(addr, state)
        return state

    async def disconnect(self, addr: str) -> None:
        client = self._clients.pop(addr, None)
        if client is None:
            return
        try:
            await client.disconnect()
        except Exception as e:  # noqa: BLE001
            raise DslampBleError(f"BLE 断开 {addr} 失败: {e}")

    async def send_cmd(self, addr: str, obj: dict) -> None:
        """往 CMD 特征写一条 JSON(通用:power/color/brightness/effect/reboot/clear_wifi)。"""
        client = self._clients.get(addr)
        if client is None or not client.is_connected:
            raise DslampBleError(f"未连接: {addr}")
        payload = json.dumps(obj).encode("utf-8")
        try:
            await client.write_gatt_char(CMD_UUID, payload, response=True)
        except Exception as e:  # noqa: BLE001
            raise DslampBleError(f"BLE 写入 {addr} 失败: {e}")

    # -- provisioning ----------------------------------------------------

    async def provision(self, addr: str, ssid: str, password: str = "") -> dict:
        """写 Wi-Fi 凭据并等 STATE notify 确认(wifi:true → 再尽力等 mqtt:true)。"""
        _require_bleak()
        if not ssid:
            raise DslampBleError("ssid 不能为空")
        if addr not in self._clients or not self._clients[addr].is_connected:
            await self.connect(addr)

        loop = asyncio.get_running_loop()
        wifi_fut: asyncio.Future = loop.create_future()
        mqtt_fut: asyncio.Future = loop.create_future()
        # 若当前已是 wifi/mqtt(重复配网),别干等
        cur = self._states.get(addr, {})
        if cur.get("wifi"):
            wifi_fut.set_result(True)
        if cur.get("mqtt"):
            mqtt_fut.set_result(True)
        self._watchers[addr] = (wifi_fut, mqtt_fut)
        try:
            await self._push_prov(addr, "writing", "写入 Wi-Fi 凭据…")
            await self.send_cmd(addr, {"wifi": {"ssid": ssid, "password": password}})
            try:
                await asyncio.wait_for(wifi_fut, timeout=WIFI_TIMEOUT)
            except asyncio.TimeoutError:
                await self._push_prov(addr, "timeout", "Wi-Fi 连接超时,请检查 SSID/密码(需 2.4G)")
                return {"ok": False, "wifi": False, "mqtt": False}
            await self._push_prov(addr, "wifi_ok", "Wi-Fi 已连接")
            mqtt = False
            try:
                await asyncio.wait_for(mqtt_fut, timeout=MQTT_TIMEOUT)
                mqtt = True
                await self._push_prov(addr, "mqtt_ok", "MQTT 已上线")
            except asyncio.TimeoutError:
                pass  # Wi-Fi 通了即算配网成功;MQTT 取决于 broker 可达性
            await self._push_prov(addr, "done", "配网完成")
            return {"ok": True, "wifi": True, "mqtt": mqtt}
        finally:
            self._watchers.pop(addr, None)

    # -- internals -------------------------------------------------------

    def _on_disc(self, addr: str):
        def cb(_client) -> None:
            self._clients.pop(addr, None)
            log.info("ble: %s disconnected", addr)
        return cb

    def _notify_cb(self, addr: str):
        def cb(_sender, data: bytearray) -> None:
            try:
                asyncio.get_running_loop().create_task(
                    self._handle_notify(addr, bytes(data))
                )
            except RuntimeError:
                pass
        return cb

    async def _handle_notify(self, addr: str, data: bytes) -> None:
        state = self._parse_state(data)
        if state is None:
            return
        self._states[addr] = state
        watcher = self._watchers.get(addr)
        if watcher is not None:
            wifi_fut, mqtt_fut = watcher
            if state.get("wifi") and not wifi_fut.done():
                wifi_fut.set_result(True)
            if state.get("mqtt") and not mqtt_fut.done():
                mqtt_fut.set_result(True)
        await self._push_state(addr, state)

    def _parse_state(self, data: bytes) -> Optional[dict]:
        if not data:
            return None
        text = data.decode("utf-8", errors="ignore")
        try:
            obj = json.loads(text)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            # 灯的完整 STATE(含 5 灯带)会超 BLE 512B 单值上限被截断 → JSON 不完整。
            # 配网关心的 wifi/mqtt/name 在 strips 之前、未被截断,尽力抢救顶层字段。
            salvaged = _salvage_state(text)
            if salvaged:
                return salvaged
            log.warning("ble: unparseable state (%dB)", len(data))
            return None

    # -- broadcast helpers ----------------------------------------------

    async def _push_scan(self, scanning: bool, devices: list[dict]) -> None:
        await self._emit({"type": "ble_scan_result", "scanning": scanning, "devices": devices})

    async def _push_state(self, addr: str, state: dict) -> None:
        await self._emit({"type": "ble_lamp_state", "addr": addr, "state": state})

    async def _push_prov(self, addr: str, state: str, message: str = "") -> None:
        await self._emit({"type": "ble_provision_status", "addr": addr,
                          "state": state, "message": message})

    async def _emit(self, obj: dict) -> None:
        if self._broadcast is None:
            return
        try:
            await self._broadcast(json.dumps(obj))
        except Exception as e:  # noqa: BLE001
            log.warning("ble broadcast failed: %s", e)


def _salvage_state(text: str) -> Optional[dict]:
    """从被 512B 截断的 STATE JSON 里抢救顶层标量字段。

    顶层 name/wifi/mqtt 在 strips 之前,恒可取到;power/color/brightness/effect
    取第一处匹配(本固件顶层无这些字段,命中的是 strips[0],正是 PROTOCOL.md 里
    '顶层汇总=灯带0'的语义),作为直控预览的近似值。
    """
    out: dict = {}
    m = re.search(r'"name"\s*:\s*"([^"]*)"', text)
    if m:
        out["name"] = m.group(1)
    for key in ("wifi", "mqtt", "online", "power"):
        m = re.search(r'"' + key + r'"\s*:\s*(true|false)', text)
        if m:
            out[key] = (m.group(1) == "true")
    m = re.search(r'"effect"\s*:\s*"([^"]*)"', text)
    if m:
        out["effect"] = m.group(1)
    m = re.search(r'"brightness"\s*:\s*([0-9.]+)', text)
    if m:
        try:
            out["brightness"] = float(m.group(1))
        except ValueError:
            pass
    m = re.search(r'"color"\s*:\s*\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]', text)
    if m:
        out["color"] = [int(m.group(1)), int(m.group(2)), int(m.group(3))]
    return out or None


def _require_bleak() -> None:
    if not _HAVE_BLEAK:
        raise DslampBleError("bleak 未安装 — 请在板子上执行 pip3 install bleak")


def driver_from_env() -> DslampBleDriver:
    """Convenience factory mirroring the other Phase 8 drivers."""
    raw = os.environ.get("DSLAMP_BLE_SCAN_SECS", "")
    try:
        secs = float(raw.strip()) if raw else DEFAULT_SCAN_SECS
    except ValueError:
        secs = DEFAULT_SCAN_SECS
    log.info("DSLamp BLE scan window: %.1fs (bleak=%s)", secs, _HAVE_BLEAK)
    return DslampBleDriver(secs)
