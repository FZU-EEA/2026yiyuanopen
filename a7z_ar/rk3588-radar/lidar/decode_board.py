#!/usr/bin/env python3
# Decode VLP-16 pcap -> point clouds ON THE RK3588 itself. Decodes through END,
# keeps [START,END), saves to clip_all/clip_off (so the sim runs on board-decoded data).
import struct, numpy as np, sys, time
PCAP=sys.argv[1]; START=int(sys.argv[2]); END=int(sys.argv[3])
OMEGA=np.radians(np.array([-15,1,-13,3,-11,5,-9,7,-7,9,-5,11,-3,13,-1,15],np.float64))
COSW,SINW=np.cos(OMEGA),np.sin(OMEGA)
chan_dt=np.dtype([('dist','<u2'),('refl','u1')]); block_dt=np.dtype([('flag','<u2'),('az','<u2'),('chans',chan_dt,(32,))])
packet_dt=np.dtype([('blocks',block_dt,(12,)),('ts','<u4'),('factory','<u2')])
def frames(path):
    f=open(path,'rb'); gh=f.read(24)
    en='<' if gh[:4] in (b'\xd4\xc3\xb2\xa1',b'\x4d\x3c\xb2\xa1') else '>'
    cx=[]; last=-1.0; prev=None
    while True:
        rh=f.read(16)
        if len(rh)<16: break
        incl=struct.unpack(en+'IIII',rh)[2]; pkt=bytearray(f.read(incl))
        if len(pkt)<42 or pkt[12]!=0x08 or pkt[13]!=0x00 or pkt[23]!=17: continue
        ihl=(pkt[14]&0x0F)*4; pl=pkt[14+ihl+8:]
        if len(pl)<1206 or pl[0]!=0xFF or pl[1]!=0xEE: continue
        body=bytes(pl[:1206])
        if body==prev: continue
        prev=body
        p=np.frombuffer(body,dtype=packet_dt,count=1)[0]
        az=p['blocks']['az'].astype(np.float64)/100.0
        dist=p['blocks']['chans']['dist'].astype(np.float64)*0.002
        refl=p['blocks']['chans']['refl'].astype(np.float32).reshape(12,2,16)
        if az[0]<last-180 and cx:
            yield np.concatenate(cx); cx=[]
        last=az[0]
        daz=np.empty(12); daz[:-1]=(az[1:]-az[:-1])%360; daz[-1]=daz[-2]
        azs=np.stack([az,(az+daz/2.0)%360],1); d=dist.reshape(12,2,16); azr=np.radians(azs)
        azb=np.broadcast_to(azr[:,:,None],(12,2,16)); cw=np.broadcast_to(COSW[None,None,:],(12,2,16)); sw=np.broadcast_to(SINW[None,None,:],(12,2,16))
        x=d*cw*np.sin(azb); y=d*cw*np.cos(azb); z=d*sw; m=d>0.0
        cx.append(np.stack([x[m],y[m],z[m],refl[m]],1).astype(np.float32))
    if cx: yield np.concatenate(cx)
fi=0; offs=[0]; chunks=[]; t=time.time()
for X in frames(PCAP):
    if START<=fi<END: chunks.append(X); offs.append(offs[-1]+len(X))
    fi+=1
    if fi>=END: break
el=time.time()-t
np.save('/home/cat/clip_all.npy',np.concatenate(chunks)); np.save('/home/cat/clip_off.npy',np.array(offs,dtype=np.int64))
print("DECODED ON RK3588: %d frames in %.1fs -> %.1f frames/s (LiDAR is 10 fps, so x%.1f real-time)"%(fi,el,fi/el,(fi/el)/10))
print("saved %d-frame segment [%d,%d)"%(END-START,START,END))
print("BOARD_DECODE_DONE")
