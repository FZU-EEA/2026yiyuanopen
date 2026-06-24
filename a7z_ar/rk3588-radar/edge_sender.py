#!/usr/bin/env python3
# Board edge sender: replay pcap -> run cropped-FP16 PointPillars (cars) + geometric (e-bike/truck/person)
# -> stream RAW packet blob + detection results to the cloud server.
import socket, struct, time, json, threading, sys, zlib, os, urllib.request, queue, ctypes
import numpy as np
from rknn.api import RKNN
from scipy import ndimage
import concurrent.futures as cf
SERVER=sys.argv[1] if len(sys.argv)>1 else '114.66.31.212'; PORT=8096; MODE=sys.argv[2] if len(sys.argv)>2 else 'replay'; LPORT=6699
PCAP='/home/cat/road1.pcap'
P=np.load('/home/cat/pp_crop_params.npz'); Wf=P['pfn_W'].astype(np.float32); bf=P['pfn_b'].astype(np.float32); anchors=P['anchors']
PCR=P['pcr'].astype(float); NX=int(P['nx']); NY=int(P['ny']); Hd=int(P['Hd']); Wd=int(P['Wd'])
vx=vy=0.16; xoff=PCR[0]+vx/2; yoff=PCR[1]+vy/2; zoff=-1.0; MAXP=32; SCORE=0.20  # lower floor; geometry filter (car_ok) removes the resulting clutter
OMEGA=np.radians(np.array([-15,1,-13,3,-11,5,-9,7,-7,9,-5,11,-3,13,-1,15],np.float64)); COSW,SINW=np.cos(OMEGA),np.sin(OMEGA)
chan_dt=np.dtype([('dist','<u2'),('refl','u1')]); block_dt=np.dtype([('flag','<u2'),('az','<u2'),('chans',chan_dt,(32,))]); packet_dt=np.dtype([('blocks',block_dt,(12,)),('ts','<u4'),('factory','<u2')])
def decode_xyzr(blob):
    n=len(blob)//1206; arr=np.frombuffer(blob[:n*1206],dtype=packet_dt)
    az=arr['blocks']['az'].astype(np.float64)/100.0; d=(arr['blocks']['chans']['dist'].astype(np.float64)*0.002).reshape(n,12,2,16)
    refl=arr['blocks']['chans']['refl'].astype(np.float32).reshape(n,12,2,16)
    daz=np.empty((n,12)); daz[:,:-1]=(az[:,1:]-az[:,:-1])%360; daz[:,-1]=daz[:,-2]
    azr=np.radians(np.stack([az,(az+daz/2.0)%360],2)); azb=azr[:,:,:,None]; cw=COSW[None,None,None,:]; sw=SINW[None,None,None,:]
    x=d*cw*np.sin(azb); y=d*cw*np.cos(azb); z=d*sw; m=d>0.5
    return np.stack([x[m],y[m],z[m],refl[m]],1).astype(np.float32)
def voxelize(k):   # PFN computed on REAL points only (not the 32-padded array) + reduceat maxpool -> ~7x faster, bit-identical
    m=(k[:,0]>=PCR[0])&(k[:,0]<PCR[3])&(k[:,1]>=PCR[1])&(k[:,1]<PCR[4])&(k[:,2]>=PCR[2])&(k[:,2]<PCR[5]); k=k[m]
    if len(k)<10: return np.zeros((1,64,NY,NX),np.float32)
    xi=np.floor((k[:,0]-PCR[0])/vx).astype(np.int64); yi=np.floor((k[:,1]-PCR[1])/vy).astype(np.int64)
    key=yi*NX+xi; order=np.argsort(key,kind='stable'); ks=key[order]; kp=k[order]
    uniq,start,counts=np.unique(ks,return_index=True,return_counts=True); Pn=len(uniq)
    within=np.arange(len(ks))-start[np.repeat(np.arange(Pn),counts)]; keep=within<MAXP
    kp=kp[keep]; nump=np.minimum(counts,MAXP); start2=np.empty(Pn,np.int64); start2[0]=0; np.cumsum(nump[:-1],out=start2[1:])
    vidx=np.repeat(np.arange(Pn),nump); cy=(uniq//NX).astype(np.int64); cx=(uniq%NX).astype(np.int64)
    rel=kp[:,:3].copy(); rel[:,0]-=(cx[vidx]*vx+xoff); rel[:,1]-=(cy[vidx]*vy+yoff); rel[:,2]-=zoff
    relmean=np.add.reduceat(rel,start2,axis=0)/nump[:,None]; cluster=rel-relmean[vidx]
    dec=np.concatenate([rel,kp[:,3:4],cluster,rel],1)
    y=np.maximum(dec@Wf.T+bf,0); pf=np.maximum.reduceat(y,start2,axis=0)
    bev=np.zeros((64,NY,NX),np.float32); bev[:,cy,cx]=pf.T; return bev[None]
def decode_cars(cls,box):
    A=anchors.reshape(Hd,Wd,6,7); cs=cls.transpose(1,2,0).reshape(Hd,Wd,6,3); bx=box.transpose(1,2,0).reshape(Hd,Wd,6,7)
    xa,ya,za,la,wa,ha,ra=[A[...,i] for i in range(7)]; sc=1/(1+np.exp(-cs)); smax=sc.max(-1); slab=sc.argmax(-1); diag=np.sqrt(la**2+wa**2)
    x=bx[...,0]*diag+xa; y=bx[...,1]*diag+ya; kk=(smax>=SCORE)&(slab==2); B=np.stack([x[kk],y[kk],smax[kk]],1); B=B[np.argsort(-B[:,2])]; keep=[]
    for b in B:
        if all(np.hypot(b[0]-c[0],b[1]-c[1])>2.0 for c in keep): keep.append(b)
    return keep
def car_ok(sx,sy,P3):  # de-ghost + tree-reject: a real car has enough points near the center and is not tall
    d2=(P3[:,0]-sx)**2+(P3[:,1]-sy)**2
    if int((d2<1.8*1.8).sum())<5: return False              # too few points -> phantom/clutter (tracking removes residual)
    near=P3[d2<2.6*2.6]; g=np.percentile(near[:,2],10); zr=near[:,2]-g
    if zr.max()>3.0 or np.mean(zr>2.2)>0.2: return False     # points extend tall -> tree/pole/wall, not a car
    return True
# --- 360-degree coverage: the cropped model only sees model_x>=0 (one forward half-plane). Run it on
#     NROT rotations and merge so cars in every direction (front/side/rear) are detected. ---
ROTS=(0,2)   # 0=as-is(rear) + 2=180deg(front) -> covers front+rear + sides to ~30m at ~2x fps. Full 360 = (0,1,2,3).
def decode_raw(cls,box):   # like decode_cars but threshold-only (NMS done once after merging rotations)
    A=anchors.reshape(Hd,Wd,6,7); cs=cls.transpose(1,2,0).reshape(Hd,Wd,6,3); bx=box.transpose(1,2,0).reshape(Hd,Wd,6,7)
    xa,ya,za,la,wa,ha,ra=[A[...,i] for i in range(7)]; sc=1/(1+np.exp(-cs)); smax=sc.max(-1); slab=sc.argmax(-1); diag=np.sqrt(la**2+wa**2)
    x=bx[...,0]*diag+xa; y=bx[...,1]*diag+ya; kk=(smax>=SCORE)&(slab==2)
    return np.stack([x[kk],y[kk],smax[kk]],1)
def rot_k(k,r):            # rotate model-frame points by r*90 deg (exact)
    if r==0: return k
    kr=k.copy()
    if r==1: kr[:,0]=-k[:,1]; kr[:,1]=k[:,0]
    elif r==2: kr[:,0]=-k[:,0]; kr[:,1]=-k[:,1]
    elif r==3: kr[:,0]=k[:,1]; kr[:,1]=-k[:,0]
    return kr
def unrot(mx,my,r):        # map a detection in the rotated frame back to the original model frame
    if r==0: return mx,my
    if r==1: return my,-mx
    if r==2: return -mx,-my
    return -my,mx
def merge_cars(cand):      # greedy NMS by centre distance >2m (highest score first)
    cand=sorted(cand,key=lambda c:-c[2]); keep=[]
    for c in cand:
        if all(np.hypot(c[0]-k[0],c[1]-k[1])>2.0 for k in keep): keep.append(c)
    return keep
def cls_geo(ln,wd,H,zb,zt,fl,n,can,dens):
    if can>1.3 or zb>1.0 or (zt>4.2 and fl<0.5) or H>4.6: return None
    if 5.0<ln<18 and 1.6<wd<3.5 and 1.7<H<4.6 and n>=25: return 'truck'
    if 0.85<ln<2.5 and 0.40<wd<1.05 and 1.15<H<2.05 and n>=10 and dens>=0.9: return 'ebike'  # wd>=.4 + density excludes thin posts
    if ln<1.05 and 0.25<wd<1.0 and 1.0<H<2.0 and n>=5: return 'ped'
    return None
def detect_geo(P3, R=35, vox=0.45):
    r=np.hypot(P3[:,0],P3[:,1]); P3=P3[(r>2)&(r<R)]
    if len(P3)<30: return []
    res=3.0; gx=np.floor(P3[:,0]/res).astype(np.int64); gy=np.floor(P3[:,1]/res).astype(np.int64)
    key=(gx+1000)*4000+(gy+1000); u,inv=np.unique(key,return_inverse=True); cmin=np.full(len(u),1e9); np.minimum.at(cmin,inv,P3[:,2]); glz=cmin[inv]
    isg=P3[:,2]<glz+0.3; obj=P3[~isg]; og=glz[~isg]
    if len(obj)<10: return []
    cg=(np.floor(P3[:,0]).astype(np.int64)+200)*600+(np.floor(P3[:,1]).astype(np.int64)+200); cu,ci=np.unique(cg,return_inverse=True); cmax=np.full(len(cu),-1e9); np.maximum.at(cmax,ci,P3[:,2]); colmap=dict(zip(cu.tolist(),cmax.tolist()))
    G=int(2*R/vox)+2; GZ=int(13/vox)+2
    vxi=np.clip(((obj[:,0]+R)/vox).astype(np.int32),0,G-1); vyi=np.clip(((obj[:,1]+R)/vox).astype(np.int32),0,G-1); vzi=np.clip(((obj[:,2]+3)/vox).astype(np.int32),0,GZ-1)
    occ=np.zeros((G,G,GZ),bool); occ[vxi,vyi,vzi]=True; lab,n=ndimage.label(occ,structure=np.ones((3,3,3))); cid=lab[vxi,vyi,vzi]
    order=np.argsort(cid); cids=cid[order]; b=np.searchsorted(cids,np.arange(1,n+1)); b=np.append(b,len(cids)); out=[]
    for L in range(n):
        idx=order[b[L]:b[L+1]]
        if len(idx)<5: continue
        C=obj[idx]; gb=np.median(og[idx]); ln=max(np.ptp(C[:,0]),np.ptp(C[:,1])); wd=min(np.ptp(C[:,0]),np.ptp(C[:,1])); zb=C[:,2].min()-gb; zt=C[:,2].max()-gb; H=zt-zb
        nz=len(np.unique(np.round((C[:,2]-gb)/0.2))); dens=nz/max(H/0.2,1)   # vertical fill fraction (thin pole=low, real body=high)
        fk=int((np.floor(C[:,0].mean())+200)*600+(np.floor(C[:,1].mean())+200)); can=colmap.get(fk,-1e9)-C[:,2].max(); fl=np.mean((C[:,2]-gb)<1.5)
        c=cls_geo(ln,wd,H,zb,zt,fl,len(C),can,dens)
        if c: out.append({'c':c,'x':float(C[:,0].mean()),'y':float(C[:,1].mean())})
    return out
_lib=ctypes.CDLL("/home/cat/libvoxelize.so"); _lib.voxelize_c.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p]
_Wfc=np.ascontiguousarray(Wf,np.float32); _bfc=np.ascontiguousarray(bf,np.float32); _PCRc=np.ascontiguousarray(PCR,np.float64)
def voxelize(k):
    k=np.ascontiguousarray(k[:,:4],np.float32); bev=np.zeros((64,NY,NX),np.float32)
    _lib.voxelize_c(k.ctypes.data,len(k),_Wfc.ctypes.data,_bfc.ctypes.data,_PCRc.ctypes.data,bev.ctypes.data)
    return bev[None]
insts=[]; npulocks=[threading.Lock(),threading.Lock(),threading.Lock()]
for c in [1,2,4]:
    rk=RKNN(verbose=False); rk.load_rknn('/home/cat/pp_crop_fp16.rknn'); rk.init_runtime(target='rk3588',core_mask=c); insts.append(rk)
sock=socket.socket(); sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1); sock.settimeout(15); sock.connect((SERVER,PORT))
sent=[0]; npucnt=[0]; t0=time.time(); latest={'seq':-1,'raw':None,'objs':None}; lk=threading.Lock(); stop=[False]; upflag=[True]
rawdet={'seq':-1,'dets':None,'raw':None}; rdlk=threading.Lock(); tracks=[]; nid=[0]; fc=[0]; pdone=[0]; georaw=[None]; geoslot=[[]]
ble_sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)  # publish tracked objects to the BLE peripheral (ar_radar)
infex=cf.ThreadPoolExecutor(max_workers=4); cntlk=threading.Lock()   # 4 workers: enough to keep 3 cores fed + 1 pre-voxelizing, without GIL thrashing
corepool=queue.Queue()              # free-core pool: a task claims ANY idle core (not round-robin) -> no core sits idle while work is queued
for _i in range(3): corepool.put(_i)
def _rot_infer(k0,r):
    bev=voxelize(rot_k(k0,r)).astype(np.float32)   # voxelize first, no core claimed yet
    s=corepool.get()                # blocks until a core is actually free
    try: o=insts[s].inference(inputs=[bev],data_format=['nchw'])
    finally: corepool.put(s)
    out=[]
    for c in decode_raw(o[0][0],o[1][0]):
        mx,my=unrot(c[0],c[1],r); out.append((mx,my,float(c[2])))
    return out
def process(seq, raw_blob):  # NPU detect -> raw per-frame detections into the newest slot
    P4=decode_xyzr(raw_blob); P3=P4[:,:3]
    k0=np.stack([P4[:,1],-P4[:,0],P4[:,2],np.clip(P4[:,3]/255,0,1)],1).astype(np.float32)
    cand=[]                          # full quality: BOTH rotations every frame (front+rear), parallel across the 3 NPU cores
    for out in infex.map(lambda r:_rot_infer(k0,r),ROTS): cand+=out
    cars=[('car',float(-c[1]),float(c[0])) for c in merge_cars(cand) if car_ok(-c[1],c[0],P3)]
    georaw[0]=raw_blob               # hand the freshest raw to the geo thread; detect_geo runs OFF this path (no GIL stall here)
    geo=geoslot[0]                   # latest 360 geometric dets (e-bike/truck/ped) from geo_worker, computed in parallel
    pdone[0]+=1                      # detection-throughput counter (true fps, independent of upload)
    with rdlk:
        if seq>rawdet['seq']: rawdet.update(seq=seq,dets=cars+geo,raw=raw_blob)
def geo_worker():   # 360 geometric detector in its own thread: keeps the GIL-heavy clustering OFF the car/NPU path
    last=None
    while not stop[0]:
        raw=georaw[0]
        if raw is None or raw is last: time.sleep(0.004); continue   # only recompute on a NEW frame (else it busy-loops and steals the GIL)
        last=raw
        try: P3=decode_xyzr(raw)[:,:3].astype(np.float64); geoslot[0]=[(d['c'],d['x'],d['y']) for d in detect_geo(P3)]
        except Exception: pass
def upd(dets):  # greedy nearest-neighbour tracker (gate expands with age)
    i=fc[0]
    for t in tracks: t['age']=i-t['lf']
    tracks[:]=[t for t in tracks if t['age']<=4]; used=set()
    for t in sorted(tracks,key=lambda t:t['n'],reverse=True):
        bd=2.5+0.3*t['age']; best=None
        for j,d in enumerate(dets):
            if j in used: continue
            dd=np.hypot(d[1]-t['x'],d[2]-t['y'])
            if dd<bd: bd=dd; best=(j,d)
        if best: j,d=best; used.add(j); t.update(x=d[1],y=d[2],lf=i); t['n']+=1; t['v'][d[0]]=t['v'].get(d[0],0)+1
    for j,d in enumerate(dets):
        if j in used: continue
        tracks.append({'id':nid[0],'x':d[1],'y':d[2],'lf':i,'n':1,'v':{d[0]:1},'age':0}); nid[0]+=1
def tracker():  # sequential: consume newest raw dets -> track -> output only confirmed objects (n>=3, age<=2)
    last=-1
    while not stop[0]:
        with rdlk: s=rawdet['seq']; dets=rawdet['dets']; raw=rawdet['raw']
        if s>last and dets is not None:
            last=s; fc[0]+=1; upd(dets)
            objs=[{'c':max(t['v'],key=t['v'].get),'x':float(t['x']),'y':float(t['y'])} for t in tracks if t['n']>=3 and t['age']<=2]
            with lk: latest.update(seq=s,raw=raw,objs=objs)
            try: ble_sock.sendto(json.dumps(objs).encode(),('127.0.0.1',9099))  # -> ar_radar BLE peripheral
            except Exception: pass
        else: time.sleep(0.01)  # forward-only, drop stale
def sender():  # single ordered sender: always sends the newest processed frame, drops backlog
    last=-1; lhb=0.0
    while not stop[0]:
        if not upflag[0]:   # upload paused: only a tiny heartbeat keeps the connection alive (saves 4G data)
            now=time.time()
            if now-lhb>4:
                try: sock.sendall(struct.pack('>II',0,0)); lhb=now
                except Exception as e: print('hb fail -> exit:',e,flush=True); os._exit(1)
            time.sleep(0.1); continue
        with lk: s=latest['seq']; raw=latest['raw']; objs=latest['objs']
        if s>last and raw is not None:
            cb=zlib.compress(raw,1); j=json.dumps(objs).encode()
            try: sock.sendall(struct.pack('>II',len(cb),len(j))+cb+j); last=s; sent[0]+=1
            except Exception as e: print('send fail -> exit for systemd restart:',e,flush=True); os._exit(1)
        else: time.sleep(0.004)
def replay(path):
    f=open(path,'rb'); gh=f.read(24); en='<' if gh[:4] in (b'\xd4\xc3\xb2\xa1',b'\x4d\x3c\xb2\xa1') else '>'
    pl_list=[]; last=-1.0; prev=None
    while True:
        rh=f.read(16)
        if len(rh)<16: break
        incl=struct.unpack(en+'IIII',rh)[2]; pkt=f.read(incl)
        if len(pkt)<42 or pkt[12]!=0x08 or pkt[13]!=0x00 or pkt[23]!=17: continue
        ihl=(pkt[14]&0x0F)*4; pl=pkt[14+ihl+8:]
        if len(pl)<1206 or pl[0]!=0xFF or pl[1]!=0xEE: continue
        body=bytes(pl[:1206])
        if body==prev: continue
        prev=body; az0=struct.unpack('<H',body[2:4])[0]/100.0
        if az0<last-180 and pl_list:
            yield b''.join(pl_list); pl_list=[]
        last=az0; pl_list.append(body)
    if pl_list: yield b''.join(pl_list)
def live_recv():  # receive live VLP-16 UDP on LPORT, group into revolutions by azimuth wrap
    rs=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); rs.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try: rs.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,16*1024*1024)  # big rx buffer absorbs brief stalls -> no kernel drops
    except Exception: pass
    try: rs.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
    except Exception: pass
    rs.bind(('0.0.0.0',LPORT)); pl=[]; last=-1.0
    while True:
        d,a=rs.recvfrom(2048)
        if len(d)<1206 or d[0]!=0xFF or d[1]!=0xEE: continue
        body=d[:1206]; az0=struct.unpack('<H',body[2:4])[0]/100.0
        if az0<last-180 and pl:
            yield b''.join(pl); pl=[]   # yield raw revolution only; decode happens in the detector, off the recv path
        last=az0; pl.append(body)
def feed():
    if MODE=='live':
        for x in live_recv(): yield x
    else:
        while True:
            for x in replay(PCAP): yield x
def pcap_gh(): return struct.pack('<IHHiIII',0xa1b2c3d4,2,4,0,0,65535,1)
def frame_of(p):  # wrap a 1206B VLP payload in eth/ip/udp so the pcap is standard + replayable
    eth=b'\xff\xff\xff\xff\xff\xff'+b'\x60\x76\x88\x00\x00\x01'+b'\x08\x00'
    ip=b'\x45\x00'+struct.pack('>H',20+8+len(p))+b'\x00\x00\x00\x00\x40\x11\x00\x00'+bytes([192,168,1,201])+b'\xff\xff\xff\xff'
    return eth+ip+struct.pack('>HHHH',2368,6699,8+len(p),0)+p
rec={'on':False,'f':None,'file':'','path':''}; reclk=threading.Lock()
def rec_ctl():  # poll server for record state; open/close pcap; report status back
    while True:
        try: st=json.loads(urllib.request.urlopen('http://%s:8095/rec/state'%SERVER,timeout=3).read())
        except Exception: time.sleep(1); continue
        upflag[0]=bool(st.get('up',True))   # web upload on/off toggle
        with reclk:
            if st.get('on') and rec['f'] is None:
                os.makedirs('/home/cat/rec',exist_ok=True); rec['path']='/home/cat/rec/lidar-%d.pcap'%int(time.time()); rec['file']=os.path.basename(rec['path'])
                rec['f']=open(rec['path'],'wb'); rec['f'].write(pcap_gh()); rec['f'].flush(); rec['on']=True; print('REC start',rec['path'],flush=True)
            elif (not st.get('on')) and rec['f'] is not None:
                rec['f'].close(); rec['f']=None; rec['on']=False; print('REC stop',flush=True)
        sz=os.path.getsize(rec['path']) if rec['path'] and os.path.exists(rec['path']) else 0
        try: urllib.request.urlopen('http://%s:8095/rec/report?file=%s&size=%d&on=%d'%(SERVER,rec['file'],sz,1 if rec['on'] else 0),timeout=3)
        except Exception: pass
        time.sleep(1)
print("connected to %s:%d, streaming... MODE=%s"%(SERVER,PORT,MODE),flush=True)
threading.Thread(target=tracker,daemon=True).start()
threading.Thread(target=sender,daemon=True).start()
threading.Thread(target=rec_ctl,daemon=True).start()
threading.Thread(target=geo_worker,daemon=True).start()   # 360 geometric detector, decoupled from the car/NPU path
sem=threading.Semaphore(4); ex=cf.ThreadPoolExecutor(max_workers=4)   # fewer in-flight frames -> less GIL thrashing (inflated voxelize/inference); 4 frames x2 rot still keeps 3 NPU cores fed
def done(f): sem.release()
seq=0
while True:  # feed() is infinite for both modes; outer loop is a harmless safety net
    for raw_blob in feed():
        if rec['on'] and rec['f'] is not None:  # record EVERY revolution, lossless — never gated by detection
            with reclk:
                if rec['f'] is not None:
                    ts=time.time(); sec=int(ts); usec=int((ts-sec)*1e6); w=rec['f']
                    for o in range(0,len(raw_blob),1206):
                        fr=frame_of(raw_blob[o:o+1206]); w.write(struct.pack('<IIII',sec,usec,len(fr),len(fr))); w.write(fr)
        if sem.acquire(blocking=False):  # detect only if a worker is free; else drop for liveness (frame is still recorded)
            ex.submit(process,seq,raw_blob).add_done_callback(done)
        seq+=1
        if MODE!='live': time.sleep(0.1)  # replay needs pacing; live is paced by the sensor at 10Hz
        if seq%50==0:
            print("read %d sent %d detect %.1f fps rec=%s"%(seq,sent[0],pdone[0]/(time.time()-t0),rec['on']),flush=True)
