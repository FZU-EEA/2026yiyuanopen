"""Bluetooth driver — async wrapper over `bluetoothctl` (BlueZ).

Port of smart-home-slint/src/bluetooth.rs.

BlueZ-version note (verified on-board, BlueZ 5.64):
  • `bluetoothctl show`            → controller status block
  • `bluetoothctl devices`         → "Device <MAC> <name>" lines
  • `bluetoothctl paired-devices`  → same shape, paired only
    (`bluetoothctl devices Paired` is REJECTED on 5.64 — do NOT use)
  • `bluetoothctl --timeout N scan on` → timed discovery
  • `bluetoothctl power on|off`    → radio toggle
  • `bluetoothctl pair|connect|disconnect <MAC>`

WS frame
--------
`{"type": "bluetooth_status_update", "status": {...}}` after a power
toggle / pair / connect / disconnect.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from typing import Optional

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_SCAN_SECS = 8


@dataclass
class BluetoothDevice:
    mac: str
    name: str = ""
    connected: bool = False
    paired: bool = False

    def to_dict(self) -> dict:
        return {
            "mac": self.mac,
            "name": self.name,
            "connected": self.connected,
            "paired": self.paired,
        }


@dataclass
class BluetoothStatus:
    powered: bool = False
    name: str = ""
    address: str = ""

    def to_dict(self) -> dict:
        return {"powered": self.powered, "name": self.name, "address": self.address}


class BluetoothError(RuntimeError):
    pass


class BluetoothDriver:
    def __init__(self, scan_secs: int = DEFAULT_SCAN_SECS):
        self._scan_secs = max(1, int(scan_secs))
        self._broadcast: Optional[Broadcast] = None

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast

    async def stop(self) -> None:
        pass

    # -- read methods ----------------------------------------------------

    async def scan(self) -> list[dict]:
        # Timed discovery — blocks scan_secs seconds.
        code, _, stderr = await _run(
            "bluetoothctl", "--timeout", str(self._scan_secs), "scan", "on",
        )
        if code != 0:
            log.warning("bluetoothctl scan on: %s", stderr.strip())
        # Enumerate every known device.
        code, stdout, stderr = await _run("bluetoothctl", "devices")
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl devices failed: {stderr.strip()}"
            )
        # Paired set, used to flag bonded devices.
        try:
            paired_list = await self.paired()
        except BluetoothError:
            paired_list = []
        paired_macs = {d["mac"] for d in paired_list}

        out: list[BluetoothDevice] = []
        for mac, name in _parse_devices(stdout):
            if any(d.mac == mac for d in out):
                continue
            is_paired = mac in paired_macs
            connected = await self._is_connected(mac) if is_paired else False
            out.append(BluetoothDevice(
                mac=mac, name=name, connected=connected, paired=is_paired,
            ))
        out.sort(
            key=lambda d: (not d.paired, d.name.lower()),
        )
        return [d.to_dict() for d in out]

    async def paired(self) -> list[dict]:
        code, stdout, stderr = await _run("bluetoothctl", "paired-devices")
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl paired-devices failed: {stderr.strip()}"
            )
        return [
            BluetoothDevice(mac=mac, name=name, paired=True).to_dict()
            for mac, name in _parse_devices(stdout)
        ]

    async def status(self) -> dict:
        code, stdout, stderr = await _run("bluetoothctl", "show")
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl show failed: {stderr.strip()}"
            )
        st = BluetoothStatus()
        for line in stdout.splitlines():
            t = line.strip()
            if t.startswith("Controller "):
                # "<MAC> (public)" — keep just MAC.
                tail = t[len("Controller "):]
                st.address = tail.split()[0] if tail.split() else ""
            elif t.startswith("Name: "):
                st.name = t[len("Name: "):].strip()
            elif t.startswith("Powered: "):
                st.powered = t[len("Powered: "):].strip() == "yes"
        return st.to_dict()

    # -- mutating methods ------------------------------------------------

    async def set_power(self, on: bool) -> None:
        arg = "on" if on else "off"
        log.info("bluetooth power: %s", arg)
        code, _, stderr = await _run("bluetoothctl", "power", arg)
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl power {arg} failed: {stderr.strip()}"
            )
        await self._push_status()

    async def pair(self, mac: str) -> None:
        log.info("bluetooth pair: %s", mac)
        code, _, stderr = await _run("bluetoothctl", "pair", mac)
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl pair {mac} failed: {stderr.strip()}"
            )
        await self._push_status()

    async def connect(self, mac: str) -> None:
        log.info("bluetooth connect: %s", mac)
        code, _, stderr = await _run("bluetoothctl", "connect", mac)
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl connect {mac} failed: {stderr.strip()}"
            )
        await self._push_status()

    async def disconnect(self, mac: str) -> None:
        log.info("bluetooth disconnect: %s", mac)
        code, _, stderr = await _run("bluetoothctl", "disconnect", mac)
        if code != 0:
            raise BluetoothError(
                f"bluetoothctl disconnect {mac} failed: {stderr.strip()}"
            )
        await self._push_status()

    # -- internals -------------------------------------------------------

    async def _is_connected(self, mac: str) -> bool:
        code, stdout, _ = await _run("bluetoothctl", "info", mac)
        if code != 0:
            return False
        for line in stdout.splitlines():
            if line.strip() == "Connected: yes":
                return True
        return False

    async def _push_status(self) -> None:
        if self._broadcast is None:
            return
        try:
            status = await self.status()
        except Exception as e:  # noqa: BLE001
            log.warning("bluetooth status for broadcast failed: %s", e)
            return
        try:
            await self._broadcast(
                json.dumps({"type": "bluetooth_status_update", "status": status})
            )
        except Exception as e:  # noqa: BLE001
            log.warning("bluetooth broadcast failed: %s", e)


def _parse_devices(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Device "):
            continue
        rest = line[len("Device "):]
        # rest = "<MAC> <name…>"; MAC is first whitespace token.
        parts = rest.split(" ", 1)
        mac = parts[0].strip() if parts else ""
        name = parts[1].strip() if len(parts) > 1 else ""
        if not mac:
            continue
        if not name:
            name = mac
        out.append((mac, name))
    return out


async def _run(*argv: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_b, stderr_b = await proc.communicate()
    return (
        proc.returncode or 0,
        stdout_b.decode("utf-8", errors="replace"),
        stderr_b.decode("utf-8", errors="replace"),
    )


def driver_from_env() -> BluetoothDriver:
    raw = os.environ.get("BT_SCAN_SECS", "")
    try:
        secs = int(raw.strip()) if raw else DEFAULT_SCAN_SECS
    except ValueError:
        secs = DEFAULT_SCAN_SECS
    log.info("Bluetooth scan window: %ds", secs)
    return BluetoothDriver(secs)
