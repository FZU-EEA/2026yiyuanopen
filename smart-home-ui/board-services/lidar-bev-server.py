#!/usr/bin/env python3
# VLP-16 UDP(6699) -> top-down BEV point cloud -> MJPEG HTTP (mirrors cam-mjpeg-server.py).
# View control (zoom/pan/reset) comes over a UDP control socket (LIDAR_CTL, default
# 6690), NOT HTTP: a fast drag fires ~30 msgs/sec, and per-request HTTP threads would
# starve the render loop under the GIL. HTTP /ctl is kept only for manual curl testing.
#
# Single worker loop (NOT producer+renderer threads): under the GIL a busy UDP-decode
# thread starves a separate render thread, so ONE thread drains both sockets (select),
# batch-decodes, and renders at LIDAR_FPS when there's something new (fresh revolution
# or a view change). Idle cost stays at the ~10Hz data rate; a drag gets full FPS.
import os, sys, io, socket, select, struct, threading, time, http.server, socketserver
import urllib.parse as _up
import numpy as np
from PIL import Image

PORT=int(os.environ.get("LIDAR_PORT","8091")); UDP_PORT=int(os.environ.get("LIDAR_UDP","6699"))
CTL_PORT=int(os.environ.get("LIDAR_CTL","6690"))
W=H=720; DEFRANGE=float(os.environ.get("LIDAR_RANGE","35")); MINR=0.5
FPS=float(os.environ.get("LIDAR_FPS","30")); PERIOD=1.0/max(1.0,FPS)
OMEGA=np.radians(np.array([-15,1,-13,3,-11,5,-9,7,-7,9,-5,11,-3,13,-1,15],np.float64))
COSW,SINW=np.cos(OMEGA),np.sin(OMEGA)
chan_dt=np.dtype([('dist','<u2'),('refl','u1')]); block_dt=np.dtype([('flag','<u2'),('az','<u2'),('chans',chan_dt,(32,))])
packet_dt=np.dtype([('blocks',block_dt,(12,)),('ts','<u4'),('factory','<u2')])

# Mutable view state. range=meters half-extent, cx/cy=center in meters.
STATE={'range':DEFRANGE,'cx':0.0,'cy':0.0}; LK=threading.Lock()
# Dirty flag: set on a fresh revolution and on a view change; the loop renders
# when set (rate-limited to FPS). Dict-item writes are atomic under the GIL.
FLAG={'dirty':False}

def apply_view(reset=False,zoom=None,pan_fx=None,pan_fy=None):
    with LK:
        if reset: STATE['range']=DEFRANGE; STATE['cx']=0.0; STATE['cy']=0.0
        if zoom is not None: STATE['range']=min(80.0,max(3.0,STATE['range']*zoom))
        if pan_fx is not None: STATE['cx']-=pan_fx*STATE['range']*2.0
        if pan_fy is not None: STATE['cy']+=pan_fy*STATE['range']*2.0
        st=dict(STATE)
    FLAG['dirty']=True
    return st

def apply_ctl_udp(msg):
    # ASCII datagrams: "p <fx> <fy>" pan, "z <factor>" zoom, "r" reset.
    try:
        t=msg.decode('ascii','ignore').split()
        if not t: return
        if t[0]=='p' and len(t)>=3: apply_view(pan_fx=float(t[1]),pan_fy=float(t[2]))
        elif t[0]=='z' and len(t)>=2: apply_view(zoom=float(t[1]))
        elif t[0]=='r': apply_view(reset=True)
    except: pass

def _lut():
    t=np.linspace(0,1,256); r=np.clip(1.5-np.abs(4*t-3),0,1); g=np.clip(1.5-np.abs(4*t-2),0,1); b=np.clip(1.5-np.abs(4*t-1),0,1)
    return (np.stack([r,g,b],1)*255).astype(np.uint8)
LUT=_lut()

# Range rings drawn parametrically (points around each circle) — O(circumference),
# not O(W*H). The old np.hypot-over-every-pixel version cost ~50ms and, because the
# rings move with cx/cy, it recomputed on every frame of a pan (the real FPS killer).
_TH=np.linspace(0,2*np.pi,6000); _CT=np.cos(_TH); _ST=np.sin(_TH)
def overlay(rng,cx,cy):
    ov=np.zeros((H,W,3),np.uint8)
    sxf=((0-cx)/rng+1)*0.5*W; syf=(1-(0-cy)/rng)*0.5*H
    for rm in (5,10,20,30,40,50,60,80,100):
        if rm < rng*1.45:
            rp=rm/rng*0.5*W
            xs=(sxf+rp*_CT).astype(np.int32); ys=(syf+rp*_ST).astype(np.int32)
            ok=(xs>=0)&(xs<W)&(ys>=0)&(ys<H)
            ov[ys[ok],xs[ok]]=(35,70,35)
    return ov

class FrameBuffer:
    def __init__(self): self._c=threading.Condition(); self.frame=b''; self.seq=0
    def publish(self,j):
        with self._c: self.frame=j; self.seq+=1; self._c.notify_all()
    def wait_next(self,ls,t=5.0):
        with self._c: self._c.wait_for(lambda:self.seq!=ls,timeout=t); return self.frame,self.seq
buf=FrameBuffer()

def decode_batch(arr):
    # Vectorized decode over P packets at once (P,12,2,16). One big numpy op
    # instead of ~750 tiny per-packet calls — the per-packet dispatch overhead,
    # not the math, was eating the CPU budget.
    P=len(arr)
    az=arr['blocks']['az'].astype(np.float64)/100.0                  # (P,12)
    d=(arr['blocks']['chans']['dist'].astype(np.float64)*0.002).reshape(P,12,2,16)
    daz=np.empty((P,12)); daz[:,:-1]=(az[:,1:]-az[:,:-1])%360; daz[:,-1]=daz[:,-2]
    azr=np.radians(np.stack([az,(az+daz/2)%360],2))                  # (P,12,2)
    azb=azr[:,:,:,None]; cw=COSW[None,None,None,:]; sw=SINW[None,None,None,:]
    x=d*cw*np.sin(azb); y=d*cw*np.cos(azb); z=d*sw; m=d>MINR
    return x,y,z,m,az[:,0]                                           # +az0 per packet

def pts_of(x,y,z,m,lo,hi):
    mm=m[lo:hi]
    return np.stack([x[lo:hi][mm],y[lo:hi][mm],z[lo:hi][mm]],1)

def render(pts):
    with LK: rng=STATE['range']; cx=STATE['cx']; cy=STATE['cy']
    img=overlay(rng,cx,cy)          # fresh array each call now — no copy needed
    if len(pts):
        x=pts[:,0]; y=pts[:,1]; z=pts[:,2]
        mm=(np.abs(x-cx)<rng)&(np.abs(y-cy)<rng)
        x=x[mm]; y=y[mm]; z=z[mm]
        if len(x):
            px=((x-cx)/rng+1)*0.5*W; py=(1-(y-cy)/rng)*0.5*H
            px=px.astype(np.int32); py=py.astype(np.int32)
            zlo,zhi=np.percentile(z,2),np.percentile(z,98); zc=np.clip((z-zlo)/(zhi-zlo+1e-6),0,1)
            col=LUT[(zc*255).astype(np.int32)]; ok=(px>=0)&(px<W)&(py>=0)&(py<H); px=px[ok];py=py[ok];col=col[ok]
            img[py,px]=col
            for dx,dy in ((1,0),(0,1),(1,1)):
                img[np.clip(py+dy,0,H-1),np.clip(px+dx,0,W-1)]=col
    sxf=((0-cx)/rng+1)*0.5*W; syf=(1-(0-cy)/rng)*0.5*H
    sx=int(round(sxf)); sy=int(round(syf))
    if 0<=sx<W and 0<=sy<H:
        img[max(0,sy-3):min(H,sy+4),max(0,sx-3):min(W,sx+4)]=(255,50,50)
    return img

def worker():
    # One thread drains the data socket (6699) AND the control socket (6690)
    # via select, batch-decodes per tick, and renders at <=FPS when dirty.
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try: s.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,1<<20)
    except: pass
    try: s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
    except: pass
    s.bind(("0.0.0.0",UDP_PORT)); s.setblocking(False)
    c=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); c.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    c.bind(("0.0.0.0",CTL_PORT)); c.setblocking(False)
    raw=[]; cur=[]; last=-1.0; prev=None; last_render=0.0; latest=None
    while True:
        rl,_,_=select.select([s,c],[],[],0.005)
        if c in rl:
            try:
                while True: apply_ctl_udp(c.recv(128))
            except BlockingIOError: pass
            except: pass
        if s in rl:
            try:
                while True:
                    d=s.recv(2048)
                    if len(d)>=1206 and d[0]==0xFF and d[1]==0xEE:
                        body=bytes(d[:1206])
                        if body!=prev: prev=body; raw.append(body)
            except BlockingIOError: pass
            except: pass
        now=time.monotonic()
        if (now-last_render)<PERIOD:
            continue
        if raw:                                       # batch-decode this tick's packets
            arr=np.frombuffer(b''.join(raw),dtype=packet_dt); raw=[]
            x,y,z,m,az0=decode_batch(arr)
            i0=0; pa=last
            for i,a in enumerate(az0.tolist()):
                if a<pa-180:                          # revolution wrap -> close out cur
                    cur.append(pts_of(x,y,z,m,i0,i))
                    if cur: latest=np.concatenate(cur)
                    cur=[]; FLAG['dirty']=True; i0=i
                pa=a
            cur.append(pts_of(x,y,z,m,i0,len(arr))); last=pa
        if FLAG['dirty'] and latest is not None:
            FLAG['dirty']=False
            jb=io.BytesIO(); Image.fromarray(render(latest)).save(jb,'JPEG',quality=72); buf.publish(jb.getvalue())
            last_render=now

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.path.startswith('/ctl'):   # manual/curl fallback; live drags use UDP 6690
            q=_up.parse_qs(_up.urlparse(self.path).query)
            st=apply_view(reset=('reset' in q),
                          zoom=float(q['zoom'][0]) if 'zoom' in q else None,
                          pan_fx=float(q['pan_fx'][0]) if 'pan_fx' in q else None,
                          pan_fy=float(q['pan_fy'][0]) if 'pan_fy' in q else None)
            self.send_response(200); self.send_header('Content-Type','text/plain'); self.send_header('Cache-Control','no-store'); self.end_headers()
            self.wfile.write(f"range={st['range']:.2f} cx={st['cx']:.2f} cy={st['cy']:.2f}".encode()); return
        if self.path=='/health':
            self.send_response(200 if buf.frame else 503); self.send_header('Content-Type','text/plain'); self.end_headers()
            if buf.frame: self.wfile.write(b'ok')
            return
        if self.path=='/snapshot':
            if not buf.frame: self.send_error(503); return
            f=buf.frame; self.send_response(200); self.send_header('Content-Type','image/jpeg'); self.send_header('Content-Length',str(len(f))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(f); return
        if self.path=='/stream':
            b='frame'; self.send_response(200); self.send_header('Cache-Control','no-cache,private'); self.send_header('Content-Type',f'multipart/x-mixed-replace; boundary={b}'); self.end_headers(); ls=-1
            try:
                while True:
                    f,ls=buf.wait_next(ls)
                    if not f: continue
                    self.wfile.write(f'--{b}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(f)}\r\n\r\n'.encode()); self.wfile.write(f); self.wfile.write(b'\r\n')
            except: return
            return
        self.send_error(404)
class S(socketserver.ThreadingMixIn,http.server.HTTPServer): daemon_threads=True; allow_reuse_address=True
if __name__=='__main__':
    threading.Thread(target=worker,daemon=True).start()
    print(f'[lidar] http://0.0.0.0:{PORT}/stream  (udp {UDP_PORT}, ctl udp {CTL_PORT}, range {DEFRANGE}m, {FPS:.0f}fps cap)',file=sys.stderr,flush=True)
    S(('0.0.0.0',PORT),Handler).serve_forever()
