# EXP4: stop the system-started stack FIRST, commit while stopped, then start
import ble
import utime

def cb(a):
    print('[EV]', a[0], a[1])

ul = bytearray(16)
print('[S] serverInit:', ble.serverInit(cb))
print('[S] status:', ble.getStatus())
print('[S] gattStop:', ble.gattStop())
utime.sleep(2)
print('[S] status after stop:', ble.getStatus())
print('[S] addService:', ble.addService(1, 1, 1, 0xFFE0, ul))
print('[S] addChara:', ble.addChara(1, 1, 0x02 | 0x10, 1, 0xFFE1, ul))
print('[S] addCharaValue:', ble.addCharaValue(1, 1, 0x0001 | 0x0002, 1, 0xFFE1, ul, bytearray([0x00])))
print('[S] commit while stopped (1,1):', ble.addOrClearService(1, 1))
print('[S] gattStart:', ble.gattStart())
utime.sleep(2)
print('[S] status:', ble.getStatus())
print('[S] commit after start (1,1):', ble.addOrClearService(1, 1))
print('[Z] gattStop:', ble.gattStop())
utime.sleep(2)
print('[Z] serverRelease:', ble.serverRelease())
print('[MARK] DONE')
