# EXP1: GATT commit with untested orderings
# A) build table BEFORE gattStart, commit BEFORE gattStart
# B) commit again AFTER gattStart
# C) clear-then-rebuild-then-commit
import ble
import utime

def cb(a):
    print('[EV]', a[0], a[1])

ul = bytearray(16)

def build(tag):
    print(tag, 'addService:', ble.addService(1, 1, 1, 0xFFE0, ul))
    print(tag, 'addChara:', ble.addChara(1, 1, 0x02 | 0x10, 1, 0xFFE1, ul))
    print(tag, 'addCharaValue:', ble.addCharaValue(1, 1, 0x0001 | 0x0002, 1, 0xFFE1, ul, bytearray([0x00])))

print('[A] serverInit:', ble.serverInit(cb))
print('[A] status:', ble.getStatus())
build('[A]')
print('[A] commit BEFORE gattStart (1,1):', ble.addOrClearService(1, 1))
print('[A] gattStart:', ble.gattStart())
utime.sleep(2)
print('[B] commit AFTER gattStart (1,1):', ble.addOrClearService(1, 1))

print('[C] clear (0,1):', ble.addOrClearService(0, 1))
build('[C]')
print('[C] commit (1,1):', ble.addOrClearService(1, 1))
print('[C] clear (0,0):', ble.addOrClearService(0, 0))
build('[C2]')
print('[C2] commit (1,0):', ble.addOrClearService(1, 0))

print('[Z] gattStop:', ble.gattStop())
utime.sleep(2)
print('[Z] serverRelease:', ble.serverRelease())
print('[MARK] DONE')
