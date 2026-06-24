#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ar_radar 极简冒烟版 —— 只验证 BLE 链路通不通(无 VLP-16、无 numpy、无分片、无校验)。

广播 GAP 名 `ar_radar` + 一个 Notify 特征,循环推一个**绕圈的假威胁** + `RADAR_OK` 心跳。
A7Z 连上后,眼镜的全向环应出现一段弧、绕圈移动、距离来回扫过 红(<40)→琥珀(40-89)→绿(≥90)。
看到这个 = BLE 端到端通了。然后换 `ar_radar_ble_peripheral.py` 接真 VLP-16。

依赖:  sudo pip install bluez-peripheral
运行:  sudo python3 ar_radar_ble_min.py      (板上要跑 bluetoothd、适配器 powered)

注:极简版每行一个 Notify、不分片(假威胁行很短,~30 字节,A7Z 协商 MTU 247 后够放)。
满版(ar_radar_ble_peripheral.py)才有分片/校验/真解码。协议细节见 rk3588-radar-ble-spec.md。
"""
import asyncio
import math

from bluez_peripheral.gatt.service import Service
from bluez_peripheral.gatt.characteristic import characteristic, CharacteristicFlags as CF
from bluez_peripheral.advert import Advertisement, AdvertisingIncludes
from bluez_peripheral.agent import NoIoAgent
from bluez_peripheral.util import Adapter, get_message_bus
from dbus_next.service import dbus_property
from dbus_next.constants import PropertyAccess

MEMBERSHIP = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000"   # 广播带上,A7Z 认成员
SVC        = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005"   # 雷达服务
CHAR       = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006"   # 威胁行特征(Notify)


class RadarAdvert(Advertisement):
    # bluez-peripheral 0.1.7's Advertisement has no `TxPower` property, but BlueZ
    # (>=5.66, Debian 12 bookworm) both Get()s AND Set()s it when registering an
    # advertisement (the Set writes back the controller's assigned power under the
    # TX_POWER include) and FAILS the registration if it's absent or read-only.
    # Expose it READ-WRITE (int16 dBm). dbus_next collects inherited + new
    # @dbus_property members at instance init, so the base advert props survive.
    _txpower = 0

    @dbus_property(PropertyAccess.READWRITE)
    def TxPower(self) -> "n":  # int16 dBm
        return self._txpower

    @TxPower.setter
    def TxPower(self, val: "n"):
        self._txpower = val


class RadarService(Service):
    def __init__(self):
        super().__init__(SVC, True)
        self._last = b"RADAR_OK:1\n"

    @characteristic(CHAR, CF.NOTIFY | CF.READ)
    def line(self, options):
        return self._last

    def push(self, text: str):
        self._last = text.encode()
        self.line.changed(self._last)          # 一个 Notify 发整行


async def feeder(svc: RadarService):
    fid = 0
    while True:
        await asyncio.sleep(0.1)               # 10 Hz
        bearing = (fid * 3) % 360              # 一个目标绕圈(~12s 转一圈)
        dist = 20.0 + (math.sin(fid / 12.0) + 1.0) * 55.0   # 20..130m 来回扫颜色带
        svc.push(f"RADAR:{fid},{bearing:.0f},{dist:.1f},0\n")
        if fid % 5 == 0:                       # ~2 Hz 心跳(没目标时也得发)
            svc.push("RADAR_OK:1\n")
        fid = (fid + 1) & 0xFFFF               # u16 回绕,每行递增(A7Z 按序号丢旧帧)


async def main():
    bus = await get_message_bus()
    svc = RadarService()
    await svc.register(bus)
    agent = NoIoAgent()
    await agent.register(bus)                  # just-works,不配对
    adapter = await Adapter.get_first(bus)
    await adapter.set_powered(True)
    # Legacy LE advert = 31 bytes max. Two 128-bit UUIDs (32 B) + the name overflow
    # it ("Advertising data too long"), so advertise the NAME ONLY — the A7Z hub
    # discovers `ar_radar` by GAP name (btmgmt find), and the membership/service
    # UUIDs are found via GATT after connecting (not needed in the advert).
    # includes=NONE keeps the packet tiny; RadarAdvert.TxPower satisfies BlueZ's probe.
    adv = RadarAdvert("ar_radar", [], 0x0000, 0, includes=AdvertisingIncludes.NONE)
    await adv.register(bus, adapter)
    print("[ar_radar-min] advertising 'ar_radar' — pushing a fake orbiting threat", flush=True)
    await feeder(svc)


if __name__ == "__main__":
    asyncio.run(main())
