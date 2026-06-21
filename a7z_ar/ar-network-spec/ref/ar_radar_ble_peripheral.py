#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ar_radar — RK3588 BLE 外设参考实现(全向雷达威胁源 / omni radar peripheral).

实现 ar-network-spec/23-ble-radar-protocol.md:
  * 广播 GAP 名 `ar_radar` + 成员 UUID …0000;
  * GATT 服务 …0005,Notify 特征 …0006 推 `RADAR:` / `RADAR_OK:` 行(帧文法见 40 §2);
  * 绑 UDP 6699 解 VLP-16 点云 → 去地面/近身 → bearing=(az-az0)%360 → 12 扇取最近。

部署在装有 VLP-16 的板子上(RK3588 / RK3568)。这是 **BLE 外设端**,用系统正常的 BlueZ
GATT server(与 A7Z 那种关 bluetoothd 走裸 L2CAP 的「中央」相反)——所以板上要跑 bluetoothd、
适配器 powered。

依赖:  sudo pip install bluez-peripheral numpy   (BlueZ >= 5.50,需 root / 相应 cap)
运行:  sudo AR_RADAR_AZ0=<前向安装方位> python3 ar_radar_ble_peripheral.py

是头盔测试夹具(20 §6)的姊妹件。closing 暂填 0(VLP-16 无多普勒);需要时按 40 §4 逐圈差分。
"""
import asyncio
import os
import socket
import threading
import time

import numpy as np

# ---- UUID / 标识(00 注册表 / 23 §3)----
MEMBERSHIP = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000"   # 成员标记(广播带上,让 A7Z filter 看到)
SVC        = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005"   # 雷达服务
CHAR       = "5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006"   # 威胁行特征(Notify + Read 兜底)
GAP_NAME   = "ar_radar"

# ---- 配置(环境变量)----
UDP_PORT = int(os.environ.get("LIDAR_UDP", "6699"))      # VLP-16 广播端口
AZ0      = float(os.environ.get("AR_RADAR_AZ0", "0"))    # LiDAR 前向安装方位(度);台架朝前=0
ZMIN     = float(os.environ.get("AR_RADAR_ZMIN", "-1.0"))# 地面门(传感器系 z,米;低于则丢)——需按安装高度调
MINR     = 0.5                                            # 近身丢弃(米)
MAXR     = 200.0                                          # 超距丢弃(米,同 helmet RADAR)
SECTORS  = 12                                             # 扇区数(30° 每扇,40/23 默认)
CHUNK    = int(os.environ.get("AR_RADAR_CHUNK", "180"))   # Notify 分片字节;若中央未抬 MTU 设 20
CHECKSUM = os.environ.get("AR_RADAR_CHECKSUM", "0") == "1"# 是否加 *HH 校验(20 §2.2.5)
HZ       = 10.0                                           # RADAR: 节流
FAIL_S   = 0.5                                            # 这么久没有新圈 → RADAR_OK:0

# ---- VLP-16 解码(镜像 lidar-bev-server.py)----
OMEGA = np.radians(np.array([-15, 1, -13, 3, -11, 5, -9, 7,
                             -7, 9, -5, 11, -3, 13, -1, 15], np.float64))  # 16 线俯仰角
_chan   = np.dtype([("dist", "<u2"), ("refl", "u1")])
_block  = np.dtype([("flag", "<u2"), ("az", "<u2"), ("chans", _chan, (32,))])
_packet = np.dtype([("blocks", _block, (12,)), ("ts", "<u4"), ("factory", "<u2")])  # 1206 B

# ---- 共享态:UDP 线程写,asyncio 通知循环读 ----
STATE = {"sectors": [-1.0] * SECTORS, "fresh": 0.0}
LK = threading.Lock()


def decode_packet(buf):
    """一帧 1206B → (bearing[度] 数组, range[米] 数组, 本包首方位角[度])。"""
    pkt = np.frombuffer(buf, dtype=_packet, count=1)[0]
    az = pkt["blocks"]["az"].astype(np.float64) / 100.0           # (12,) 每 block 方位 0.01° 单位
    d = (pkt["blocks"]["chans"]["dist"].astype(np.float64) * 0.002).reshape(12, 2, 16)  # 距离 2mm 单位
    daz = np.empty(12)
    daz[:-1] = (az[1:] - az[:-1]) % 360
    daz[-1] = daz[-2]
    az2 = np.stack([az, (az + daz / 2) % 360], 1)                 # (12,2) 第 2 firing 用插值半角
    bearing = (az2[:, :, None] - AZ0) % 360                        # (12,2,1) → 相对车头
    bearing = np.broadcast_to(bearing, d.shape)
    z = d * np.sin(OMEGA)[None, None, :]                          # 高度(去地面用)
    m = (d > MINR) & (d < MAXR) & (z > ZMIN)                      # 过滤近身/超距/地面
    return bearing[m], d[m], float(az[0])


def udp_worker():
    """绑 6699,逐包累积「每扇最近」,一圈(方位回绕)发布一次到 STATE。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    except OSError:
        pass
    s.bind(("0.0.0.0", UDP_PORT))
    s.settimeout(1.0)
    cur = np.full(SECTORS, np.inf)
    last_az = -1.0
    while True:
        try:
            buf, _ = s.recvfrom(2048)
        except socket.timeout:
            continue
        if len(buf) < 1206 or buf[0] != 0xFF or buf[1] != 0xEE:
            continue
        b, r, az0 = decode_packet(buf[:1206])
        if az0 < last_az - 180:                                   # 一圈结束 → 发布
            secs = [(-1.0 if not np.isfinite(v) else round(float(v), 1)) for v in cur]
            with LK:
                STATE["sectors"] = secs
                STATE["fresh"] = time.monotonic()
            cur = np.full(SECTORS, np.inf)
        last_az = az0
        if len(r):
            idx = (((b + 15.0) / 30.0).astype(np.int64)) % SECTORS  # 扇区 0 居中于 0°(同消费端)
            np.minimum.at(cur, idx, r)                              # 每扇取最近


def _cks(body: str) -> str:
    x = 0
    for ch in body.encode():
        x ^= ch
    return f"*{x:02X}"


def build_radar_line(fid: int, sectors) -> str:
    """稀疏 RADAR: 行 —— 只列非空扇区,bearing 用扇区中心(i*30),consumer 再分桶回同一扇。"""
    parts = [f"{i*30}.0,{dist:.1f},0.0" for i, dist in enumerate(sectors) if dist is not None and dist >= 0]
    if not parts:
        return ""
    body = f"RADAR:{fid}," + "|".join(parts)
    return body + (_cks(body) if CHECKSUM else "") + "\n"


def radar_ok_line(ok: bool) -> str:
    body = f"RADAR_OK:{1 if ok else 0}"
    return body + (_cks(body) if CHECKSUM else "") + "\n"


# ---- BLE GATT(bluez-peripheral)----
from bluez_peripheral.gatt.service import Service                         # noqa: E402
from bluez_peripheral.gatt.characteristic import (                       # noqa: E402
    characteristic, CharacteristicFlags as CF)
from bluez_peripheral.advert import Advertisement                         # noqa: E402
from bluez_peripheral.agent import NoIoAgent                              # noqa: E402
from bluez_peripheral.util import Adapter, get_message_bus                # noqa: E402


class RadarService(Service):
    def __init__(self):
        super().__init__(SVC, True)
        self._last = b"RADAR_OK:1\n"   # Read 兜底返回最近整行

    @characteristic(CHAR, CF.NOTIFY | CF.READ)
    def line(self, options):
        return self._last

    def emit(self, data: bytes):
        """按 CHUNK 分片逐个 Notify;消费端按 '\\n' 重组(23 §4.1)。"""
        self._last = data
        for i in range(0, len(data), CHUNK):
            self.line.changed(data[i:i + CHUNK])


async def notifier(svc: RadarService):
    period = 1.0 / HZ
    fid, tick = 0, 0
    while True:
        await asyncio.sleep(period)
        tick += 1
        with LK:
            secs = list(STATE["sectors"])
            fresh = STATE["fresh"]
        ok = (time.monotonic() - fresh) < FAIL_S
        if ok:
            line = build_radar_line(fid, secs)
            if line:
                svc.emit(line.encode())
                fid = (fid + 1) & 0xFFFF
        if tick % int(HZ / 2) == 0:        # ~2 Hz RADAR_OK 心跳(在线/离线都发)
            svc.emit(radar_ok_line(ok).encode())


async def main():
    threading.Thread(target=udp_worker, name="vlp16-udp", daemon=True).start()
    bus = await get_message_bus()
    svc = RadarService()
    await svc.register(bus)
    agent = NoIoAgent()
    await agent.register(bus)                # just-works,无需配对/绑定
    adapter = await Adapter.get_first(bus)
    await adapter.set_powered(True)
    adv = Advertisement(GAP_NAME, [MEMBERSHIP, SVC], 0x0000, 0)   # appearance=0, timeout=0(常驻)
    await adv.register(bus, adapter)
    print(f"[ar_radar] adv='{GAP_NAME}' svc={SVC} char={CHAR} udp={UDP_PORT} az0={AZ0} "
          f"chunk={CHUNK} checksum={CHECKSUM}", flush=True)
    await notifier(svc)


if __name__ == "__main__":
    asyncio.run(main())
