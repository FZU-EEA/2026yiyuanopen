#!/usr/bin/env python3
# Quick check: bind a UDP port and see if VLP-16 packets arrive.
import socket, time, sys
PORT=int(sys.argv[1]) if len(sys.argv)>1 else 6699
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
try: s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
except Exception: pass
s.bind(('0.0.0.0',PORT)); s.settimeout(6)
n=0; sz=0; hdr=0; src=None; t=time.time()
while time.time()-t<6:
    try: d,a=s.recvfrom(2048)
    except socket.timeout: break
    n+=1; sz=len(d); src=a
    if len(d)>=2 and d[0]==0xFF and d[1]==0xEE: hdr+=1
print('port %d: %d packets/~6s, last_size=%d, vlp(0xFFEE)=%d, src=%s'%(PORT,n,sz,hdr,src))
