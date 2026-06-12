# EXP2 step2: minimal GATT commit test after ble_switch_mode ecr_ble_cmd
import ble
import utime

def cb(a):
    print('[EV]', a[0], a[1])

ul = bytearray(16)
print('[S] serverInit:', ble.serverInit(cb))
print('[S] status:', ble.getStatus())
print('[S] gattStart:', ble.gattStart())
utime.sleep(2)
print('[S] addService:', ble.addService(1, 1, 1, 0xFFE0, ul))
print('[S] addChara:', ble.addChara(1, 1, 0x02 | 0x10, 1, 0xFFE1, ul))
print('[S] addCharaValue:', ble.addCharaValue(1, 1, 0x0001 | 0x0002, 1, 0xFFE1, ul, bytearray([0x00])))
try:
    print('[S] addCharaDesc:', ble.addCharaDesc(1, 1, 0x0001 | 0x0002, 1, 0x2902, ul, bytearray([0x00, 0x00])))
except Exception as e:
    print('[S] addCharaDesc EXC:', repr(e))
print('[S] commit (1,1):', ble.addOrClearService(1, 1))
print('[S] commit (1,0):', ble.addOrClearService(1, 0))
print('[Z] gattStop:', ble.gattStop())
utime.sleep(2)
print('[Z] serverRelease:', ble.serverRelease())
print('[MARK] DONE')
