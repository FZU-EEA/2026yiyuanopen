#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ar_radar BLE 外设 —— 发送真实 VLP-16 检测目标(由 edge_sender 经本机 UDP 推过来)。

沿用 ar_radar_ble_min.py 的 BLE 链路(广播名 ar_radar + Notify 特征),只把"假的绕圈目标"
换成"从 127.0.0.1:9099 收到的真实检测":每个目标转成一行
    RADAR:<帧号>,<方位角度>,<距离m>,<类型>\n
其中 方位角 = atan2(右, 前) 度(0=正前, 顺时针),距离 = sqrt(x^2+y^2) m,
类型: 0=车 1=电动车 2=行人 3=货车。没目标时仍发 RADAR_OK 心跳。
依赖: sudo pip install bluez-peripheral ;  运行需 root(BlueZ 适配器)。
"""
import asyncio, socket, json, math, time
from bluez_peripheral.gatt.service import Service
from bluez_peripheral.gatt.characteristic import characteristic, CharacteristicFlags as CF
from bluez_peripheral.advert import Advertisement, AdvertisingIncludes
from bluez_peripheral.agent import NoIoAgent
from bluez_peripheral.util import Adapter, get_message_bus
from dbus_next.service import dbus_property
from dbus_next.constants import PropertyAccess

SVC  = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005"
CHAR = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006"
RX_PORT = 9099                       # edge_sender 把检测目标 JSON 推到这个本机端口
CLSID = {'car':0, 'ebike':1, 'ped':2, 'truck':3}

class RadarAdvert(Advertisement):
    _txpower = 0
    @dbus_property(PropertyAccess.READWRITE)
    def TxPower(self) -> "n": return self._txpower
    @TxPower.setter
    def TxPower(self, val: "n"): self._txpower = val

class RadarService(Service):
    def __init__(self):
        super().__init__(SVC, True); self._last = b"RADAR_OK:1\n"
    @characteristic(CHAR, CF.NOTIFY | CF.READ)
    def line(self, options): return self._last
    def push(self, text: str):
        self._last = text.encode(); self.line.changed(self._last)

async def feeder(svc: RadarService):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); rx.bind(('127.0.0.1', RX_PORT)); rx.setblocking(False)
    fid = 0; objs = []; lasthb = 0.0; lastlog = 0.0; nsent = 0
    print("[ar_radar-real] advertising 'ar_radar' — waiting for detections on udp 127.0.0.1:%d"%RX_PORT, flush=True)
    while True:
        await asyncio.sleep(0.1)                       # 10 Hz
        while True:                                    # drain to the newest detection packet
            try: d, _ = rx.recvfrom(16384); objs = json.loads(d.decode())
            except BlockingIOError: break
            except Exception: break
        if objs:                                       # batch ALL targets into ONE notify/frame.
            # was: 1 notify per target -> up to 17 targets x10Hz = 170 notify/s, but a 50ms link only sends ~20/s,
            # so BlueZ's queue grew ~constantly and overflowed every ~37s -> local host dropped the link. Batching
            # caps it at ~10 notify/s (one per frame) which fits the link with margin.
            objs.sort(key=lambda o: math.hypot(float(o['x']), float(o['y'])))   # closest targets first
            payload = ""; cnt = 0
            for o in objs:
                sx = float(o['x']); sy = float(o['y'])
                line = "RADAR:%d,%.0f,%.1f,%d\n" % (fid, math.degrees(math.atan2(sx, sy)) % 360, math.hypot(sx, sy), CLSID.get(o.get('c'), 0))
                if len(payload) + len(line) > 240: break       # keep within the negotiated ATT MTU
                payload += line; fid = (fid + 1) & 0xFFFF; cnt += 1
            if payload: svc.push(payload); nsent += cnt
        now = time.time()
        if now - lasthb > 0.5:                         # ~2 Hz heartbeat (also keeps link alive when no targets)
            svc.push("RADAR_OK:1\n"); lasthb = now
        if now - lastlog > 3.0:
            print("[ar_radar-real] targets now=%d  lines sent(3s window)=%d" % (len(objs), nsent), flush=True); nsent = 0; lastlog = now

async def main():
    bus = await get_message_bus()
    svc = RadarService(); await svc.register(bus)
    agent = NoIoAgent(); await agent.register(bus)
    adapter = await Adapter.get_first(bus); await adapter.set_powered(True)
    adv = RadarAdvert("ar_radar", [], 0x0000, 0, includes=AdvertisingIncludes.NONE)
    await adv.register(bus, adapter)
    await feeder(svc)

if __name__ == "__main__":
    asyncio.run(main())
