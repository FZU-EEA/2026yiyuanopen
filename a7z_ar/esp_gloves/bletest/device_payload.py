# QuecPython device-side BLE full test payload (pasted into COM89 REPL)
# ASCII only, no f-strings, QuecPython v1.12 compatible
import ble
import utime

def fmtaddr(a):
    try:
        return ':'.join(['%02x' % x for x in a])
    except:
        return str(a)

EV = []
CONN = {'id': -1}

def cb(a):
    try:
        eid = a[0]
        st = a[1]
        print('[EV]', eid, st)
        EV.append((eid, st))
        if eid == 16 and st == 0:  # BLE_CONNECT_IND
            CONN['id'] = a[2]
            print('[EV] CONNECT id=', a[2], 'addr=', fmtaddr(a[3]))
            r = ble.smpSetConfig(4, 9, 123456, 600)
            print('[EV] smpSetConfig:', r)
        elif eid == 17:  # disconnect
            print('[EV] DISCONNECT')
        elif eid == 20 and st == 0:
            print('[EV] MTU handle=', a[2], 'mtu=', a[3])
        elif eid == 63:
            print('[EV] SMP_COMPLETE status=', st)
        elif eid == 64 and st == 0:
            print('[EV] SMP_USER_CONFIRM mode=', a[3], 'pin=', a[4])
            try:
                r = ble.smpUserConfirm(a[2], 1, 0)
                print('[EV] smpUserConfirm:', r)
            except Exception as e:
                print('[EV] smpUserConfirm EXC:', e)
    except Exception as e:
        print('[EV][ERR]', e)

print('[T0] BEGIN')
print('[T0] dir(ble):', dir(ble))
try:
    print('[T0] status:', ble.getStatus())
except Exception as e:
    print('[T0] status EXC:', e)

# ---------- T1: Server GAP (no custom GATT) ----------
print('[T1] serverInit:', ble.serverInit(cb))
print('[T1] gattStart:', ble.gattStart())
utime.sleep(2)
try:
    m = ble.getPublicAddr()
    print('[T1] pubaddr:', fmtaddr(m) if m != -1 else m)
except Exception as e:
    print('[T1] pubaddr EXC:', e)
NAME = 'FCM360W_TEST'
print('[T1] setLocalName:', ble.setLocalName(0, NAME))
print('[T1] setAdvParam:', ble.setAdvParam(0x30, 0x30, 0, 1, 0x07, 0, 2, 1, 1))
ad = [0x02, 0x01, 0x06, len(NAME) + 1, 0x09]
for c in NAME:
    ad.append(ord(c))
print('[T1] setAdvData:', ble.setAdvData(bytearray(ad)))
rd = [len(NAME) + 1, 0x09]
for c in NAME:
    rd.append(ord(c))
print('[T1] setAdvRspData:', ble.setAdvRspData(bytearray(rd)))
print('[T1] advStart:', ble.advStart())
print('[MARK] ADV_WINDOW_BEGIN')
i = 0
while i < 40:
    utime.sleep(1)
    i += 1
    if i % 5 == 0:
        print('[T1] adv tick', i)
print('[MARK] ADV_WINDOW_END')

# ---------- T2: GATT table commit re-verify ----------
ul = bytearray(16)
try:
    print('[T2] addService(1,1,1,0xFFE0):', ble.addService(1, 1, 1, 0xFFE0, ul))
    print('[T2] addChara(1,1,r|n,0xFFE1):', ble.addChara(1, 1, 0x02 | 0x10, 1, 0xFFE1, ul))
    print('[T2] addCharaValue:', ble.addCharaValue(1, 1, 0x0001 | 0x0002, 1, 0xFFE1, ul, bytearray([0x00])))
    try:
        print('[T2] addCharaDesc(0x2902):', ble.addCharaDesc(1, 1, 0x0001 | 0x0002, 1, 0x2902, ul, bytearray([0x00, 0x00])))
    except Exception as e:
        print('[T2] addCharaDesc EXC:', e)
    print('[T2] commit addOrClearService(1,1):', ble.addOrClearService(1, 1))
    print('[T2] commit addOrClearService(1,0):', ble.addOrClearService(1, 0))
except Exception as e:
    print('[T2] EXC:', e)

# ---------- T3: server teardown ----------
print('[T3] gattStop:', ble.gattStop())
utime.sleep(2)
print('[T3] serverRelease:', ble.serverRelease())
utime.sleep(1)

# ---------- T4: Client scan ----------
SEEN = {}

def cb2(a):
    try:
        if a[0] == 19 and a[1] == 0:
            k = fmtaddr(a[5])
            if k not in SEEN and len(SEEN) < 40:
                SEEN[k] = 1
                print('[SCAN]', k, 'rssi', a[6], 'name', repr(a[3]))
        else:
            print('[EV2]', a[0], a[1])
    except Exception as e:
        print('[EV2][ERR]', e)

try:
    print('[T4] clientInit:', ble.clientInit(cb2))
    print('[T4] gattStart:', ble.gattStart())
    utime.sleep(2)
    print('[T4] setScanParam:', ble.setScanParam(1, 0x100, 0x50, 0, 0))
    print('[T4] scanStart:', ble.scanStart())
    utime.sleep(15)
    print('[T4] scanStop:', ble.scanStop())
    print('[T4] total scanned:', len(SEEN))
except Exception as e:
    print('[T4] EXC:', e)

# ---------- T5: cleanup ----------
try:
    print('[T5] gattStop:', ble.gattStop())
    utime.sleep(2)
    print('[T5] clientRelease:', ble.clientRelease())
except Exception as e:
    print('[T5] EXC:', e)
print('[MARK] ALL_DONE')
