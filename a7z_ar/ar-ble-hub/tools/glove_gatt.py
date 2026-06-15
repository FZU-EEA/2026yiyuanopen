#!/usr/bin/env python3
# Raw L2CAP ATT GATT client for the FCM360W glove — the reference probe that
# proved the A7Z (AIC8800D80) CAN hold a BLE-central GATT link and stream the
# glove's 40-byte notify frames, WITHOUT bluetoothd. ar-ble-hub's src/l2cap.rs
# is the production port of this; keep this as the standalone diagnostic.
#
# Prereq — put the controller in the only state that lets the central connect
# (bluetoothd jams the LE-initiator slot; HCI_ADVERTISING makes the connect
# return EINVAL):
#     sudo systemctl stop bluetooth ar-mode-switcher
#     sudo hciconfig hci0 down; sudo hciconfig hci0 up
#     sudo btmgmt -i hci0 power off
#     sudo btmgmt -i hci0 le on
#     sudo btmgmt -i hci0 connectable off
#     sudo btmgmt -i hci0 advertising off    # <-- the key
#     sudo btmgmt -i hci0 power on
#     sudo python3 glove_gatt.py
import socket, ctypes, struct, os, sys, time

AF_BLUETOOTH=31; BTPROTO_L2CAP=0
SOL_BLUETOOTH=274; BT_SECURITY=4; BT_SECURITY_LOW=1
ATT_CID=4; LE_PUBLIC=1; LE_RANDOM=2
DST="00:9C:17:26:50:D0"
# notify input char UUID 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002  (wire = little-endian)
NOTIFY_LE=bytes.fromhex("5c8e7a009b214c3e9a109d6f5b3a0002")[::-1]

def ba(a): return bytes(int(x,16) for x in reversed(a.split(':')))
class SL2(ctypes.Structure):
    _fields_=[('fam',ctypes.c_ushort),('psm',ctypes.c_ushort),
              ('bdaddr',ctypes.c_ubyte*6),('cid',ctypes.c_ushort),('atype',ctypes.c_ubyte)]
libc=ctypes.CDLL('libc.so.6',use_errno=True)

def adapter_addr():
    try:
        return open('/sys/class/bluetooth/hci0/address').read().strip().upper()
    except Exception:
        return "00:00:00:00:00:00"

SRC=adapter_addr()

def mksock(dtype, scid):
    fd=libc.socket(AF_BLUETOOTH,socket.SOCK_SEQPACKET,BTPROTO_L2CAP)
    if fd<0: raise OSError(ctypes.get_errno(),'socket')
    libc.setsockopt(fd,SOL_BLUETOOTH,BT_SECURITY,struct.pack('BB',BT_SECURITY_LOW,0),2)
    src=SL2(); src.fam=AF_BLUETOOTH; src.psm=0
    src.bdaddr=(ctypes.c_ubyte*6)(*ba(SRC)); src.cid=scid; src.atype=LE_PUBLIC
    if libc.bind(fd,ctypes.byref(src),ctypes.sizeof(src))<0:
        e=ctypes.get_errno(); libc.close(fd); raise OSError(e,'bind '+os.strerror(e))
    dst=SL2(); dst.fam=AF_BLUETOOTH; dst.psm=0
    dst.bdaddr=(ctypes.c_ubyte*6)(*ba(DST)); dst.cid=ATT_CID; dst.atype=dtype
    if libc.connect(fd,ctypes.byref(dst),ctypes.sizeof(dst))<0:
        e=ctypes.get_errno(); libc.close(fd); raise OSError(e,'connect '+os.strerror(e))
    return socket.socket(AF_BLUETOOTH,socket.SOCK_SEQPACKET,BTPROTO_L2CAP,fileno=fd)

def rq(s,pdu,t=3.0):
    s.send(pdu); s.settimeout(t)
    try: return s.recv(512)
    except socket.timeout: return b''

def connect_any():
    for dtype in (LE_PUBLIC, LE_RANDOM):
        for scid in (ATT_CID, 0):
            try:
                s=mksock(dtype,scid); print("CONNECTED  dst_type=%d src_cid=%d"%(dtype,scid)); return s
            except OSError as e:
                print("  try dst_type=%d src_cid=%d -> %s"%(dtype,scid,e))
    return None

def main():
    print("adapter(src)=%s  glove(dst)=%s"%(SRC,DST))
    s=connect_any()
    if not s: print("ALL CONNECT ATTEMPTS FAILED"); return
    print("MTU:",rq(s,struct.pack('<BH',0x02,247)).hex())
    handles={}; start=1
    while start<=0xffff:
        r=rq(s,struct.pack('<BHH',0x04,start,0xffff))
        if not r or r[0]!=0x05: break
        fmt=r[1]; data=r[2:]; step=4 if fmt==1 else 18; last=start
        for i in range(0,len(data),step):
            if i+step>len(data): break
            h=struct.unpack('<H',data[i:i+2])[0]; handles[h]=data[i+2:i+step]; last=h
        start=last+1
    print("discovered %d attribute handles"%len(handles))
    nv=[h for h in sorted(handles) if handles[h]==NOTIFY_LE]
    print("notify char value handle:", [hex(h) for h in nv])
    cccd=None
    if nv:
        for h in sorted(handles):
            if h>nv[0] and handles[h]==b'\x02\x29': cccd=h; break
    print("CCCD handle:", hex(cccd) if cccd else None)
    if not cccd:
        for h in sorted(handles): print("  h=0x%04x %s"%(h,handles[h][::-1].hex()))
        return
    print("CCCD write resp:",rq(s,struct.pack('<BH',0x12,cccd)+b'\x01\x00').hex())
    print("listening 12s for notifications...")
    s.settimeout(12); t0=time.time(); n=0
    while time.time()-t0<12:
        try: p=s.recv(64)
        except socket.timeout: break
        if p and p[0]==0x1b:
            n+=1
            if n<=6: print("  NOTIFY h=0x%04x len=%d %s"%(struct.unpack('<H',p[1:3])[0],len(p)-3,p[3:].hex()))
    print("TOTAL notifications in 12s: %d  (rate ~%.1f Hz)"%(n,n/12.0))
    s.close()

if __name__ == "__main__":
    main()
