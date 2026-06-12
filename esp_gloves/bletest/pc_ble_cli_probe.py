# -*- coding: utf-8 -*-
"""PC probe for CLI BLE server: scan by name OR known MAC, connect, subscribe, write."""
import asyncio
import sys

from bleak import BleakScanner, BleakClient

TARGET_NAME = sys.argv[1] if len(sys.argv) > 1 else 'FCM360W_CLI'
TARGET_MAC = '00:9C:17:26:48:59'


async def main():
    target = {'addr': None}
    stop_evt = asyncio.Event()

    def det(d, ad):
        name = ad.local_name or d.name or ''
        if d.address.upper() == TARGET_MAC or name == TARGET_NAME:
            if target['addr'] is None:
                target['addr'] = d.address
                print('[PC-SCAN] TARGET FOUND', d.address, 'rssi', ad.rssi, repr(name), flush=True)
                stop_evt.set()

    scanner = BleakScanner(detection_callback=det)
    await scanner.start()
    try:
        await asyncio.wait_for(stop_evt.wait(), timeout=15.0)
    except asyncio.TimeoutError:
        pass
    await scanner.stop()

    if not target['addr']:
        print('[PC] TARGET NOT FOUND', flush=True)
        return

    try:
        tmp = BleakClient(target['addr'])
        unp = await tmp.unpair()
        print('[PC] unpair result:', unp, flush=True)
    except Exception as e:
        print('[PC] unpair exc:', repr(e), flush=True)

    def on_notify(handle, data):
        print('[PC][NOTIFY] handle=%s data=%r' % (handle, bytes(data)), flush=True)

    for attempt in range(2):
      try:
        async with BleakClient(target['addr'], timeout=15.0,
                               services=['0000180b-0000-1000-8000-00805f9b34fb'],
                               winrt=dict(use_cached_services=False)) as c:
            print('[PC] connected:', c.is_connected, '(attempt %d)' % attempt, flush=True)
            write_char = None
            for s in c.services:
                print('[PC] svc', s.uuid, flush=True)
                for ch in s.characteristics:
                    print('[PC]   char', ch.uuid, 'handle', ch.handle, 'props', ch.properties, flush=True)
                    if 'notify' in ch.properties or 'indicate' in ch.properties:
                        try:
                            await c.start_notify(ch, on_notify)
                            print('[PC] subscribed', ch.uuid, 'handle', ch.handle, flush=True)
                        except Exception as e:
                            print('[PC] subscribe fail', ch.uuid, repr(e), flush=True)
                    if '2a2d' in str(ch.uuid) and write_char is None:
                        write_char = ch
            if write_char is not None:
                try:
                    await c.write_gatt_char(write_char, b'PING_FROM_PC', response=False)
                    print('[PC] wrote PING_FROM_PC to', write_char.uuid, flush=True)
                except Exception as e:
                    print('[PC] write fail:', repr(e), flush=True)
            await asyncio.sleep(30.0)
        print('[PC] disconnected', flush=True)
        break
      except Exception as e:
        print('[PC] connect exc:', repr(e), flush=True)
        await asyncio.sleep(2.0)


if __name__ == '__main__':
    asyncio.run(main())
