"""WiFi driver — async wrapper over `nmcli` (NetworkManager).

Port of smart-home-slint/src/wifi.rs.  Every method shells out to one
`nmcli` invocation via `asyncio.create_subprocess_exec`, parses the
terse colon-separated output, and returns plain dicts.

Default interface is `wlan0`; override with the `WIFI_IFACE` env var.

WS frame
--------
After any state mutation (`set_radio`, `connect`, `disconnect`) the
driver pushes a `{"type": "wifi_status_update", "status": {...}}`
frame.  Continuous polling is intentionally NOT done here — the UI
calls `/api/wifi/status` on demand.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Optional

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_IFACE = "wlan0"


@dataclass
class Network:
    ssid: str
    signal: int = 0       # 0..=100
    secured: bool = False
    active: bool = False

    def to_dict(self) -> dict:
        return {
            "ssid": self.ssid,
            "signal": self.signal,
            "secured": self.secured,
            "active": self.active,
        }


@dataclass
class WifiStatus:
    radio_on: bool = False
    ssid: str = ""
    ip: str = ""

    def to_dict(self) -> dict:
        return {"radio_on": self.radio_on, "ssid": self.ssid, "ip": self.ip}


class WifiError(RuntimeError):
    pass


class WifiDriver:
    def __init__(self, iface: str = DEFAULT_IFACE):
        self._iface = iface.strip() or DEFAULT_IFACE
        self._broadcast: Optional[Broadcast] = None

    @property
    def iface(self) -> str:
        return self._iface

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast

    async def stop(self) -> None:
        pass

    # -- read methods ----------------------------------------------------

    async def scan(self) -> list[dict]:
        """Run `nmcli dev wifi list`, parse terse output."""
        code, stdout, stderr = await _run(
            "nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID",
            "dev", "wifi", "list",
        )
        if code != 0:
            raise WifiError(f"nmcli wifi list failed: {stderr.strip()}")
        nets: list[Network] = []
        for line in stdout.splitlines():
            line = line.rstrip()
            if not line:
                continue
            # SSID is last because it can contain ':' — splitn(4)
            parts = line.split(":", 3)
            while len(parts) < 4:
                parts.append("")
            in_use, signal, security, ssid = (p.strip() for p in parts)
            if not ssid:
                continue
            try:
                sig = max(0, min(100, int(signal)))
            except ValueError:
                sig = 0
            secured = bool(security) and security != "--"
            active = in_use == "*"
            existing = next((n for n in nets if n.ssid == ssid), None)
            if existing is None:
                nets.append(Network(ssid=ssid, signal=sig, secured=secured, active=active))
            else:
                if sig > existing.signal:
                    existing.signal = sig
                    existing.secured = secured
                existing.active = existing.active or active
        nets.sort(key=lambda n: n.signal, reverse=True)
        log.debug("wifi scan: %d network(s)", len(nets))
        return [n.to_dict() for n in nets]

    async def status(self) -> dict:
        status = WifiStatus()
        # Radio on/off — `nmcli radio wifi` prints "enabled"/"disabled".
        code, stdout, _ = await _run("nmcli", "radio", "wifi")
        if code == 0:
            status.radio_on = stdout.strip() == "enabled"

        code, stdout, _ = await _run(
            "nmcli", "-t", "-f", "GENERAL.CONNECTION,IP4.ADDRESS",
            "dev", "show", self._iface,
        )
        if code == 0:
            for line in stdout.splitlines():
                if ":" not in line:
                    continue
                key, _, val = line.partition(":")
                val = val.strip()
                if key == "GENERAL.CONNECTION" and val != "--":
                    status.ssid = val
                elif key.startswith("IP4.ADDRESS") and val:
                    status.ip = val.split("/", 1)[0]
        return status.to_dict()

    # -- mutating methods ------------------------------------------------

    async def connect(self, ssid: str, password: str) -> None:
        log.info("wifi connect: %s", ssid)
        if password:
            args = [
                "nmcli", "dev", "wifi", "connect", ssid,
                "password", password, "ifname", self._iface,
            ]
        else:
            args = [
                "nmcli", "dev", "wifi", "connect", ssid,
                "ifname", self._iface,
            ]
        code, _, stderr = await _run(*args)
        if code != 0:
            raise WifiError(f"nmcli connect {ssid} failed: {stderr.strip()}")
        await self._push_status()

    async def disconnect(self) -> None:
        log.info("wifi disconnect: %s", self._iface)
        code, _, stderr = await _run("nmcli", "dev", "disconnect", self._iface)
        if code != 0:
            raise WifiError(f"nmcli disconnect failed: {stderr.strip()}")
        await self._push_status()

    async def set_radio(self, on: bool) -> None:
        arg = "on" if on else "off"
        log.info("wifi radio: %s", arg)
        code, _, stderr = await _run("nmcli", "radio", "wifi", arg)
        if code != 0:
            raise WifiError(f"nmcli radio wifi {arg} failed: {stderr.strip()}")
        await self._push_status()

    # -- internals -------------------------------------------------------

    async def _push_status(self) -> None:
        if self._broadcast is None:
            return
        try:
            status = await self.status()
        except Exception as e:  # noqa: BLE001
            log.warning("wifi status fetch for broadcast failed: %s", e)
            return
        try:
            await self._broadcast(
                json.dumps({"type": "wifi_status_update", "status": status})
            )
        except Exception as e:  # noqa: BLE001
            log.warning("wifi broadcast failed: %s", e)


async def _run(*argv: str) -> tuple[int, str, str]:
    """Run a subprocess, return (returncode, stdout_text, stderr_text)."""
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


def driver_from_env() -> WifiDriver:
    iface = os.environ.get("WIFI_IFACE", DEFAULT_IFACE)
    log.info("WiFi interface: %s", iface)
    return WifiDriver(iface)
