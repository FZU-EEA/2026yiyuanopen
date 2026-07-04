"""Xiaomi (米家 / MIoT) driver — REAL cloud control.

Logs in to Xiaomi cloud via `miservice` using a cached token
(`MI_TOKEN_PATH`, default /opt/smart-home-backend/.mi_token.json) that
holds a browser-extracted `passToken` (+ auto-fetched serviceToken).
That bypasses Xiaomi's headless-login risk control / 2FA entirely.

It then lists the account's real devices and controls the ones whose
on/off MIoT property is known (`POWER_SPEC`). Everything keeps the same
surface the UI expects (`list_devices`, `get_prop`, `set_prop`,
`action`) — the 米家 tab and REST endpoints are unchanged.

If no token is present or login fails, the driver stays idle with an
empty device list (it never invents fake devices).

WS frame: `{"type": "xiaomi_update", "devices": [...]}` on any change.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from dataclasses import dataclass
from typing import Any, Optional

from . import Broadcast

log = logging.getLogger(__name__)


def _mac_for_ip(ip: str) -> Optional[str]:
    """Look up an IP's MAC in the kernel ARP table (device must be online)."""
    try:
        with open("/proc/net/arp") as f:
            for line in f.readlines()[1:]:
                cols = line.split()
                if len(cols) >= 4 and cols[0] == ip and cols[3] != "00:00:00:00:00:00":
                    return cols[3].lower()
    except Exception:  # noqa: BLE001
        pass
    return None


def _send_wol(mac: str, subnet: str) -> bool:
    """Broadcast a Wake-on-LAN magic packet for `mac` on the LAN."""
    try:
        packet = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "").replace("-", "")) * 16
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for bcast in ("255.255.255.255", f"{subnet}.255"):
            for port in (9, 7):
                s.sendto(packet, (bcast, port))
        s.close()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("WoL send failed for %s: %s", mac, e)
        return False

# model -> (siid, piid) for the boolean on/off property.
# Verified live against the account before shipping; extend as more
# device models are confirmed controllable.
POWER_SPEC: dict[str, tuple[int, int]] = {
    "cuco.plug.v3": (2, 1),          # 米家智能插座3 — 开关(已实测)
}

# Remote-key -> Xiaomi TV 6095 LAN keycode (short lowercase names).
KEY6095 = {
    "key_up": "up", "key_down": "down", "key_left": "left", "key_right": "right",
    "key_ok": "enter", "key_back": "back", "key_power": "power",
    "key_vol_up": "volumeup", "key_vol_down": "volumedown",
    "key_menu": "menu", "key_home": "home",
}
REMOTE_KEYS = set(KEY6095)

# LAN subnet to scan for Xiaomi TV/monitor control port 6095.
TV_SUBNET = os.environ.get("MI_TV_SUBNET", "192.168.3")
TV_PORT = 6095


def _kind_of(model: str) -> str:
    m = model.lower()
    if "plug" in m:
        return "plug"
    if "tv" in m or "display" in m or "monitor" in m:
        return "tv"
    if "speaker" in m:
        return "speaker"
    if "aircond" in m or "aircon" in m:
        return "ac"
    if "router" in m or "miwifi" in m:
        return "router"
    if "phone" in m:
        return "phone"
    if "bracelet" in m or "band" in m or "watch" in m:
        return "band"
    if "light" in m:
        return "light"
    if "fan" in m:
        return "fan"
    return "other"


@dataclass
class XiaomiDevice:
    did: str
    name: str = ""
    kind: str = ""  # serialised as "type"
    on: bool = False
    value: float = 0.0
    value_label: str = ""
    remote: bool = False
    model: str = ""            # MIoT model (for control mapping)
    controllable: bool = False  # has a known on/off spec

    def to_dict(self) -> dict:
        return {
            "did": self.did,
            "name": self.name,
            "type": self.kind,
            "on": self.on,
            "value": self.value,
            "valueLabel": self.value_label,
            "remote": self.remote,
            "controllable": self.controllable,
        }


class XiaomiDriver:
    def __init__(self) -> None:
        self._devices: dict[str, XiaomiDevice] = {}
        self._tv_ips: dict[str, str] = {}   # did -> "ip:6095" for reachable TVs
        self._macs_path = os.environ.get(
            "MI_TV_MACS_PATH", "/opt/smart-home-backend/.mi_tv_macs.json"
        )
        self._tv_macs: dict[str, str] = self._load_macs()  # did -> mac (persisted)
        self._lock = asyncio.Lock()
        self._broadcast: Optional[Broadcast] = None
        self._session: Any = None
        self._svc: Any = None
        self._task: Optional[asyncio.Task] = None
        self._user = os.environ.get("MI_USER", "")
        self._pass = os.environ.get("MI_PASS", "")
        self._region = os.environ.get("MI_REGION", "cn")
        self._token_path = os.environ.get(
            "MI_TOKEN_PATH", "/opt/smart-home-backend/.mi_token.json"
        )

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        if not os.path.exists(self._token_path):
            log.warning("xiaomi: no token at %s — driver idle (extract passToken to enable)", self._token_path)
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._session:
            try:
                await self._session.close()
            except Exception:  # noqa: BLE001
                pass

    async def _run(self) -> None:
        try:
            import aiohttp
            from miservice import MiAccount, MiIOService
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi: miservice/aiohttp unavailable: %s", e)
            return
        self._session = aiohttp.ClientSession()
        acc = MiAccount(self._session, self._user or "x", self._pass or "x", self._token_path)
        self._svc = MiIOService(acc, self._region)
        first = True
        while True:
            try:
                await self._refresh()
                if first:
                    log.info("xiaomi: %d real devices online", len(self._devices))
                    first = False
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("xiaomi refresh failed: %s", e)
            await asyncio.sleep(30)

    # -- cloud sync ------------------------------------------------------

    async def _refresh(self) -> None:
        devs = await self._svc.device_list()
        async with self._lock:
            newmap: dict[str, XiaomiDevice] = {}
            for d in (devs or []):
                did = str(d.get("did"))
                model = str(d.get("model", ""))
                spec = POWER_SPEC.get(model)
                prev = self._devices.get(did)
                newmap[did] = XiaomiDevice(
                    did=did,
                    name=str(d.get("name", "")) or did,
                    kind=_kind_of(model),
                    on=prev.on if prev else False,
                    value=prev.value if prev else 0.0,
                    value_label=prev.value_label if prev else "",
                    remote=_kind_of(model) == "tv",
                    model=model,
                    controllable=bool(spec),
                )
            self._devices = newmap
        # Read live on/off for MIoT-controllable devices (plug etc.).
        for did, dev in list(self._devices.items()):
            spec = POWER_SPEC.get(dev.model)
            if not spec:
                continue
            try:
                vals = await self._svc.miot_get_props(did, [spec])
                if vals and vals[0] is not None:
                    dev.on = bool(vals[0])
            except Exception as e:  # noqa: BLE001
                log.debug("xiaomi read %s failed: %s", did, e)
        # Discover TVs/monitors reachable on the LAN via the 6095 remote API,
        # match them to cloud devices by name → makes them controllable +
        # `on` reflects LAN reachability (6095 is only up while the TV is on).
        await self._scan_tvs()
        await self._push_update()

    async def _scan_tvs(self) -> None:
        """Scan the LAN for Xiaomi TV/monitor 6095 control ports, match to
        cloud TV devices by device name, cache their IPs and mark them on."""
        tv_devs = [d for d in self._devices.values() if d.kind == "tv"]
        if not tv_devs:
            return
        found: dict[str, str] = {}  # devicename -> ip:port

        async def probe(ip: str) -> None:
            try:
                fut = asyncio.open_connection(ip, TV_PORT)
                r, w = await asyncio.wait_for(fut, timeout=1.0)
                w.close()
            except Exception:  # noqa: BLE001
                return
            try:
                async with self._session.get(
                    f"http://{ip}:{TV_PORT}/request?action=isalive", timeout=3
                ) as resp:
                    j = json.loads(await resp.text())
                name = (j.get("data") or {}).get("devicename")
                if name:
                    found[name] = f"{ip}:{TV_PORT}"
            except Exception:  # noqa: BLE001
                return

        await asyncio.gather(*(probe(f"{TV_SUBNET}.{i}") for i in range(1, 255)))
        tv_ips: dict[str, str] = {}
        macs_changed = False
        for dev in tv_devs:
            addr = found.get(dev.name)
            dev.on = addr is not None      # reachable via 6095 == powered on
            # controllable if reachable now, OR we know its MAC (can WoL on)
            dev.controllable = addr is not None or dev.did in self._tv_macs
            if addr:
                tv_ips[dev.did] = addr
                mac = _mac_for_ip(addr.split(":")[0])   # capture MAC while online
                if mac and self._tv_macs.get(dev.did) != mac:
                    self._tv_macs[dev.did] = mac
                    macs_changed = True
        self._tv_ips = tv_ips
        if macs_changed:
            self._save_macs()

    async def _tv_key(self, did: str, keycode: str) -> bool:
        addr = self._tv_ips.get(did)
        if not addr:
            return False
        try:
            async with self._session.get(
                f"http://{addr}/controller?action=keyevent&keycode={keycode}", timeout=3
            ) as resp:
                j = json.loads(await resp.text())
            return j.get("msg") == "success"
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi tv key %s %s failed: %s", did, keycode, e)
            return False

    # -- read surface ----------------------------------------------------

    def list_devices(self) -> list[dict]:
        return [d.to_dict() for d in self._devices.values()]

    def get_prop(self, did: str, prop: str) -> Any:
        dev = self._devices.get(did)
        if dev is None:
            return None
        return {
            "power": dev.on,
            "value": dev.value,
            "valueLabel": dev.value_label,
            "value_label": dev.value_label,
            "name": dev.name,
            "type": dev.kind,
        }.get(prop)

    # -- write surface ---------------------------------------------------

    async def set_prop(self, did: str, prop: str, value: Any) -> bool:
        dev = self._devices.get(did)
        if dev is None:
            return False
        if prop != "power":
            log.info("xiaomi: prop %r not yet writable on real device %s", prop, did)
            return False
        want = bool(value)
        # TV / monitor: control over the 6095 LAN remote API.
        if dev.kind == "tv":
            if did in self._tv_ips:            # currently on / reachable
                if want:
                    return True                # already on — nothing to do
                if await self._tv_key(did, "power"):   # power keyevent -> off
                    async with self._lock:
                        dev.on = False
                    self._tv_ips.pop(did, None)
                    await self._push_update()
                    return True
                return False
            # not reachable (off)
            if want:                            # power ON via Wake-on-LAN
                mac = self._tv_macs.get(did)
                if mac and _send_wol(mac, TV_SUBNET):
                    log.info("xiaomi: WoL magic packet sent to TV %s (%s)", did, mac)
                    return True                 # wakes in a few s; on-state refreshes next scan
                log.info("xiaomi: TV %s off, no known MAC for WoL", did)
                return False
            return False                        # want off, already off
        # MIoT-controllable devices (plug etc.).
        spec = POWER_SPEC.get(dev.model)
        if spec is None:
            log.info("xiaomi: %s (%s) has no known on/off spec — not controllable", did, dev.model)
            return False
        if self._svc is None:
            return False
        siid, piid = spec
        try:
            await self._svc.miot_set_props(did, [(siid, piid, want)])
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi set power %s failed: %s", did, e)
            return False
        async with self._lock:
            dev.on = want
        await self._push_update()
        return True

    async def toggle(self, did: str, on: bool) -> bool:
        return await self.set_prop(did, "power", bool(on))

    async def set_value(self, did: str, value: float) -> bool:
        return await self.set_prop(did, "value", value)

    async def action(self, did: str, key: str) -> bool:
        dev = self._devices.get(did)
        if dev is None or key not in REMOTE_KEYS:
            return False
        # TV / monitor: forward the remote key over the 6095 LAN API.
        if did in self._tv_ips:
            keycode = KEY6095.get(key)
            if keycode and await self._tv_key(did, keycode):
                if key == "key_power":            # power toggles it off
                    async with self._lock:
                        dev.on = False
                    self._tv_ips.pop(did, None)
                await self._push_update()
                return True
            return False
        log.info("xiaomi remote %s %s — device not reachable on LAN", did, key)
        return False

    # -- internals -------------------------------------------------------

    def _load_macs(self) -> dict[str, str]:
        try:
            with open(self._macs_path) as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return {}

    def _save_macs(self) -> None:
        try:
            with open(self._macs_path, "w") as f:
                json.dump(self._tv_macs, f)
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi: save tv macs failed: %s", e)

    async def _push_update(self) -> None:
        if self._broadcast is None:
            return
        payload = {"type": "xiaomi_update", "devices": self.list_devices()}
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("xiaomi broadcast failed: %s", e)
