# -*- coding: utf-8 -*-
"""PC-side BLE probe using bleak: scan for FCM360W_TEST, connect, try pair, list services."""
import asyncio
import sys

from bleak import BleakScanner, BleakClient

TARGET = 'FCM360W_TEST'


async def main():
    found = {}

    def det(d, ad):
        if d.address not in found:
            name = ad.local_name or d.name or ''
            found[d.address] = name
            print('[PC-SCAN]', d.address, 'rssi', ad.rssi, repr(name), flush=True)

    scanner = BleakScanner(detection_callback=det)
    await scanner.start()
    await asyncio.sleep(12.0)
    await scanner.stop()

    target = None
    for addr, name in found.items():
        if name == TARGET:
            target = addr
    print('[PC] total devices:', len(found), 'target:', target, flush=True)

    if not target:
        print('[PC] TARGET NOT FOUND', flush=True)
        return

    try:
        async with BleakClient(target, timeout=15.0) as c:
            print('[PC] connected:', c.is_connected, flush=True)
            try:
                svcs = c.services
                n = 0
                for s in svcs:
                    n += 1
                    print('[PC] svc', s.uuid, flush=True)
                print('[PC] service count:', n, flush=True)
            except Exception as e:
                print('[PC] svc exc:', repr(e), flush=True)
            try:
                paired = await c.pair()
                print('[PC] pair result:', paired, flush=True)
            except Exception as e:
                print('[PC] pair exc:', repr(e), flush=True)
            await asyncio.sleep(8.0)
        print('[PC] disconnected', flush=True)
    except Exception as e:
        print('[PC] connect exc:', repr(e), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
