#!/usr/bin/env python3
"""Smart Home UI v6 - Landscape with detail popup + adjustable sliders.
Touch: tap=toggle, tap on value area=open detail popup with slider."""

import os, time, subprocess, signal, math, ctypes

os.environ["SDL_VIDEODRIVER"] = "KMSDRM"
os.environ["SDL_KMSDRM_DEVICE"] = "/dev/dri/card0"

import pygame

PHYS_W, PHYS_H = 800, 1280
W, H = 1280, 800
FPS = 30
FIFO = "/tmp/touch.fifo"

_lib = ctypes.CDLL("/usr/lib/aarch64-linux-gnu/libfastrotate.so")
_lib.rotate_cw90_fast.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int
]

# ── Theme ──
BG       = (10, 10, 16)
SIDEBAR  = (18, 18, 26)
CARD_OFF = (28, 30, 38)
POPUP_BG = (24, 26, 34)
OVERLAY  = (0, 0, 0)
ACCENT   = (10, 190, 255)
WARM     = (255, 160, 45)
PURPLE   = (140, 90, 240)
GREEN    = (52, 220, 85)
WHITE    = (250, 250, 255)
LGRAY    = (190, 192, 205)
GRAY     = (125, 127, 142)
DIM      = (68, 70, 82)
VDIM     = (42, 43, 52)
DIVIDER  = (38, 39, 48)
SB_W     = 230

def lerp(a,b,t): return a+(b-a)*max(0,min(1,t))
def lerpc(c1,c2,t): return tuple(int(lerp(a,b,t)) for a,b in zip(c1,c2))

rooms = ["客厅","卧室","厨房","书房"]
cur_room = 0

DEV = {
  "客厅":[
    {"n":"主灯",  "t":"light","on":True, "v":80,"c":(255,215,50), "min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"氛围灯","t":"light","on":False,"v":40,"c":(255,100,180),"min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"空调",  "t":"ac",   "on":True, "v":24,"c":(90,195,255), "min":16,"max":30,"unit":"°C","label":"温度"},
    {"n":"电视",  "t":"tv",   "on":True, "v":50,"c":(80,230,120), "min":0,"max":100,"unit":"%","label":"音量"},
    {"n":"窗帘",  "t":"curtain","on":True,"v":70,"c":(150,210,150),"min":0,"max":100,"unit":"%","label":"开度"},
    {"n":"扫地机","t":"robot","on":False,"v":0, "c":(255,170,50), "min":0,"max":0,"unit":"","label":""},
  ],
  "卧室":[
    {"n":"吸顶灯","t":"light","on":False,"v":60,"c":(255,215,50), "min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"床头灯","t":"light","on":True, "v":25,"c":(255,170,60), "min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"空调",  "t":"ac",   "on":True, "v":22,"c":(90,195,255), "min":16,"max":30,"unit":"°C","label":"温度"},
    {"n":"加湿器","t":"humi", "on":True, "v":55,"c":(80,180,255), "min":30,"max":90,"unit":"%","label":"湿度"},
  ],
  "厨房":[
    {"n":"吊灯",  "t":"light","on":True, "v":100,"c":(255,215,50),"min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"油烟机","t":"fan",  "on":False,"v":0,  "c":(160,162,175),"min":0,"max":0,"unit":"","label":""},
    {"n":"净水器","t":"water","on":True, "v":0,  "c":(80,180,255), "min":0,"max":0,"unit":"","label":""},
  ],
  "书房":[
    {"n":"台灯",  "t":"light","on":True, "v":70,"c":(255,170,60), "min":0,"max":100,"unit":"%","label":"亮度"},
    {"n":"空调",  "t":"ac",   "on":False,"v":26,"c":(90,195,255), "min":16,"max":30,"unit":"°C","label":"温度"},
    {"n":"音箱",  "t":"speaker","on":False,"v":30,"c":(140,90,240),"min":0,"max":100,"unit":"%","label":"音量"},
  ],
}

scenes = [
  {"n":"回家","c":ACCENT},{"n":"离家","c":GRAY},
  {"n":"睡眠","c":PURPLE},{"n":"影院","c":WARM},
]

# Anim state
dev_a = {}; press_a = {}; scene_a = {}; page_off = 0.0

# Popup state
popup_dev = None    # reference to device dict
popup_anim = 0.0    # 0=closed, 1=open
popup_target = 0.0  # target state
popup_dragging = False

def init_anim():
    for rm,devs in DEV.items():
        for i,d in enumerate(devs):
            dev_a[f"{rm}_{i}"] = 1.0 if d["on"] else 0.0
init_anim()

class Touch:
    def __init__(self):
        self.proc = subprocess.Popen(["/usr/local/bin/gt911-fast",FIFO],stderr=subprocess.DEVNULL)
        time.sleep(0.5)
        self.fd = os.open(FIFO,os.O_RDONLY|os.O_NONBLOCK)
        self.buf = ""
    def read(self):
        try: self.buf += os.read(self.fd,4096).decode('ascii','ignore')
        except: pass
        pts=[]
        while '\n' in self.buf:
            l,self.buf = self.buf.split('\n',1)
            p=l.split()
            if p and int(p[0])>0 and len(p)>=3:
                px,py = int(p[1]),int(p[2])
                lx = py
                ly = PHYS_W - px
                if 0<=lx<=W and 0<=ly<=H:
                    pts = [(lx, ly)]
        return pts
    def read_held(self):
        """Return latest point even if held (no new data = return last)."""
        return self.read()
    def close(self):
        self.proc.send_signal(signal.SIGTERM)
        try: self.proc.wait(2)
        except: self.proc.kill()
        os.close(self.fd)

def rrect(s,c,r,rad=16):
    x,y,w,h=r; rad=min(rad,w//2,h//2)
    pygame.draw.rect(s,c,(x+rad,y,w-2*rad,h))
    pygame.draw.rect(s,c,(x,y+rad,w,h-2*rad))
    for cx,cy in [(x+rad,y+rad),(x+w-rad,y+rad),(x+rad,y+h-rad),(x+w-rad,y+h-rad)]:
        pygame.draw.circle(s,c,(cx,cy),rad)

def draw_icon(s,t,x,y,sz,c):
    cx,cy=x+sz//2,y+sz//2; r=sz//3
    if t=="light":
        pygame.draw.circle(s,c,(cx,cy-3),r)
        pygame.draw.rect(s,c,(cx-r//2,cy+r-4,r,5),border_radius=2)
    elif t=="ac":
        pygame.draw.rect(s,c,(x+5,y+7,sz-10,sz*2//5),border_radius=7)
        for i in range(3): pygame.draw.arc(s,c,(x+12+i*11,cy+2,9,11),3.14,6.28,2)
    elif t=="tv":
        pygame.draw.rect(s,c,(x+5,y+6,sz-10,sz//2+3),border_radius=4)
        pygame.draw.rect(s,c,(cx-7,cy+9,14,3),border_radius=1)
    elif t=="curtain":
        for i in range(4): pygame.draw.rect(s,c,(x+5+i*9,y+4,6,sz-8),border_radius=3)
    elif t=="robot":
        pygame.draw.circle(s,c,(cx,cy),r,2); pygame.draw.circle(s,c,(cx,cy),3)
    elif t=="humi":
        pygame.draw.polygon(s,c,[(cx,y+3),(cx-r+2,cy+5),(cx,cy+r+3),(cx+r-2,cy+5)])
    elif t=="fan":
        for a in range(0,360,120):
            rd=math.radians(a)
            pygame.draw.circle(s,c,(cx+int(9*math.cos(rd)),cy+int(9*math.sin(rd))),6)
        pygame.draw.circle(s,c,(cx,cy),3)
    elif t=="speaker":
        pygame.draw.rect(s,c,(x+8,y+7,10,sz-14),border_radius=4)
        for i in range(2): pygame.draw.arc(s,c,(x+16+i*7,y+9,10,sz-18),-1.2,1.2,2)
    else:
        pygame.draw.circle(s,c,(cx,cy),r,2)

def draw_sidebar(s,f,t):
    rrect(s,SIDEBAR,(0,0,SB_W,H),0)
    ts=time.strftime("%H:%M",time.localtime())
    s.blit(f["clock"].render(ts,True,WHITE),(28,22))
    ds=time.strftime("%m月%d日",time.localtime())
    s.blit(f["date"].render(ds,True,GRAY),(30,82))
    s.blit(f["date"].render("晴 28°C",True,DIM),(SB_W-90,84))
    pygame.draw.line(s,DIVIDER,(24,112),(SB_W-24,112))
    rr=[]
    for i,rm in enumerate(rooms):
        y=126+i*62
        if i==cur_room:
            rrect(s,(ACCENT[0]//6,ACCENT[1]//6,ACCENT[2]//5),(10,y,SB_W-20,52),14)
            pygame.draw.rect(s,ACCENT,(5,y+10,4,32),border_radius=2)
        s.blit(f["room"].render(rm,True,WHITE if i==cur_room else DIM),(28,y+14))
        on=sum(1 for d in DEV[rm] if d["on"])
        if on:
            bt=f["badge"].render(str(on),True,ACCENT)
            bx=SB_W-42
            pygame.draw.circle(s,(ACCENT[0]//6,ACCENT[1]//6,ACCENT[2]//5),(bx,y+26),14)
            s.blit(bt,(bx-bt.get_width()//2,y+18))
        rr.append((0,y,SB_W,52))
    pygame.draw.line(s,DIVIDER,(24,380),(SB_W-24,380))
    s.blit(f["tiny"].render("智能场景",True,DIM),(28,392))
    sr=[]
    for i,sc in enumerate(scenes):
        y=418+i*50
        fl=scene_a.get(i,0)
        if fl>0:
            rrect(s,lerpc(VDIM,sc["c"],fl*0.4),(14,y,SB_W-28,42),12)
        else:
            rrect(s,VDIM,(14,y,SB_W-28,42),12)
        pygame.draw.circle(s,sc["c"],(36,y+21),5)
        s.blit(f["scene"].render(sc["n"],True,LGRAY),(52,y+10))
        sr.append((0,y,SB_W,42,sc,i))
    pygame.draw.line(s,DIVIDER,(24,H-48),(SB_W-24,H-48))
    s.blit(f["tiny"].render("室温 26°C · 湿度 58%",True,DIM),(22,H-34))
    return rr,sr

def draw_content(s,f,dt,t):
    rm=rooms[cur_room]; devs=DEV[rm]
    ox=SB_W+24+int(page_off); oy=16
    s.blit(f["title"].render(rm,True,WHITE),(ox,oy))
    on_c=sum(1 for d in devs if d["on"])
    s.blit(f["date"].render(f"{on_c} 个设备运行中",True,GRAY),(ox,oy+42))
    margin=16; cols=3
    aw=W-SB_W-48; cw=(aw-margin*(cols-1))//cols; ch=155; sy=oy+76
    cards=[]
    for i,d in enumerate(devs):
        col,row=i%cols,i//cols
        cx=ox+col*(cw+margin); cy=sy+row*(ch+margin)
        key=f"{rm}_{i}"
        a=dev_a.get(key,0.0); tgt=1.0 if d["on"] else 0.0
        if abs(a-tgt)>0.01:
            a=min(tgt,a+6*dt) if tgt>a else max(tgt,a-6*dt)
            dev_a[key]=a
        else: dev_a[key]=tgt; a=tgt
        pr=press_a.get(key,0); sc=1.0-pr*0.03
        dw,dh=int(cw*sc),int(ch*sc)
        dx,dy=cx+(cw-dw)//2,cy+(ch-dh)//2
        dc=d["c"]; on_bg=(dc[0]//7+24,dc[1]//7+26,dc[2]//7+34)
        rrect(s,lerpc(CARD_OFF,on_bg,a),(dx,dy,dw,dh),20)
        if a>0.15:
            hl=lerpc(on_bg,dc,a*0.15)
            pygame.draw.rect(s,hl,(dx+20,dy+2,dw-40,3),border_radius=2)
        ic=lerpc((dc[0]//3,dc[1]//3,dc[2]//3),dc,a)
        draw_icon(s,d["t"],dx+14,dy+10,42,ic)
        # Toggle
        tw,th=50,26; tr=th//2; ttx,tty=dx+dw-66,dy+14
        tbg=lerpc(VDIM,ACCENT,a)
        pygame.draw.rect(s,tbg,(ttx+tr,tty,tw-2*tr,th))
        pygame.draw.circle(s,tbg,(ttx+tr,tty+tr),tr)
        pygame.draw.circle(s,tbg,(ttx+tw-tr,tty+tr),tr)
        kx=int(lerp(ttx+tr+2,ttx+tw-tr-2,a))
        pygame.draw.circle(s,WHITE,(kx,tty+tr),tr-3)
        # Name
        s.blit(f["dev"].render(d["n"],True,lerpc(DIM,WHITE,a*0.7+0.3)),(dx+14,dy+64))
        # Status
        if d["t"]=="light" and a>0.3: st=f"{d['label']} {d['v']}%"
        elif d["t"]=="ac" and a>0.3: st=f"{d['v']}°C · 制冷"
        elif d["t"]=="curtain": st=f"{d['label']} {d['v']}%" if a>0.3 else "已关闭"
        elif d["t"]=="humi" and a>0.3: st=f"{d['label']} {d['v']}%"
        elif d["t"] in ("tv","speaker") and a>0.3 and d["v"]>0: st=f"{d['label']} {d['v']}%"
        else: st="运行中" if a>0.5 else "已关闭"
        s.blit(f["stat"].render(st,True,lerpc(DIM,dc,a)),(dx+14,dy+94))
        # Progress bar (clickable area for popup)
        if d["max"]>0:
            by=dy+dh-18; bw=dw-28
            pygame.draw.rect(s,DIVIDER,(dx+14,by,bw,4),border_radius=2)
            if d["on"]:
                norm=(d["v"]-d["min"])/(d["max"]-d["min"]) if d["max"]>d["min"] else 0
                fw=int(bw*norm*a)
                if fw>0:
                    pygame.draw.rect(s,lerpc(DIVIDER,dc,a),(dx+14,by,fw,4),border_radius=2)
                    pygame.draw.circle(s,lerpc(DIVIDER,WHITE,a),(dx+14+fw,by+2),5)
        cards.append((cx,cy,cw,ch,d,key))
    return cards

def draw_popup(s,f,dt):
    """Draw device detail popup with slider."""
    global popup_anim, popup_dev, popup_dragging
    if popup_anim < 0.01 and popup_target < 0.01:
        return None

    # Animate
    if popup_anim < popup_target:
        popup_anim = min(popup_target, popup_anim + dt * 8)
    elif popup_anim > popup_target:
        popup_anim = max(popup_target, popup_anim - dt * 8)
    if popup_anim < 0.01:
        popup_dev = None
        return None

    ea = popup_anim  # ease factor
    d = popup_dev
    if not d: return None
    dc = d["c"]

    # Overlay
    ov = pygame.Surface((W,H), pygame.SRCALPHA)
    ov.fill((*OVERLAY, int(120 * ea)))
    s.blit(ov, (0,0))

    # Popup card
    pw, ph = 500, 380
    px = (W - pw) // 2
    py = int(H//2 - ph//2 * ea + (1-ea) * 100)  # Slide up animation

    rrect(s, POPUP_BG, (px, py, pw, ph), 24)
    # Top color bar
    pygame.draw.rect(s, dc, (px+24, py+4, pw-48, 4), border_radius=2)

    # Icon large
    draw_icon(s, d["t"], px+30, py+30, 64, dc)

    # Device name
    s.blit(f["popup_title"].render(d["n"], True, WHITE), (px+110, py+36))

    # Status
    status = "已开启" if d["on"] else "已关闭"
    s.blit(f["dev"].render(status, True, dc if d["on"] else DIM), (px+110, py+72))

    # Toggle button
    tbx, tby = px+pw-90, py+45
    tw, th = 60, 30; tr = th//2
    ta = 1.0 if d["on"] else 0.0
    tbg = lerpc(VDIM, ACCENT, ta)
    pygame.draw.rect(s, tbg, (tbx+tr, tby, tw-2*tr, th))
    pygame.draw.circle(s, tbg, (tbx+tr, tby+tr), tr)
    pygame.draw.circle(s, tbg, (tbx+tw-tr, tby+tr), tr)
    kx = int(lerp(tbx+tr+3, tbx+tw-tr-3, ta))
    pygame.draw.circle(s, WHITE, (kx, tby+tr), tr-4)
    toggle_rect = (tbx, tby, tw, th)

    # Slider area
    slider_rect = None
    if d["max"] > d["min"]:
        sy = py + 140
        s.blit(f["dev"].render(d["label"], True, LGRAY), (px+40, sy))

        # Value display
        val_str = f"{d['v']}{d['unit']}"
        vt = f["popup_val"].render(val_str, True, dc)
        s.blit(vt, (px+pw-50-vt.get_width(), sy))

        # Slider bar
        sly = sy + 50
        slx = px + 40
        slw = pw - 80
        slh = 8
        pygame.draw.rect(s, DIVIDER, (slx, sly, slw, slh), border_radius=4)

        # Fill
        norm = (d["v"] - d["min"]) / (d["max"] - d["min"])
        fw = int(slw * norm)
        if fw > 0:
            pygame.draw.rect(s, dc, (slx, sly, fw, slh), border_radius=4)
        # Knob
        knob_x = slx + fw
        knob_y = sly + slh // 2
        pygame.draw.circle(s, WHITE, (knob_x, knob_y), 14)
        pygame.draw.circle(s, dc, (knob_x, knob_y), 10)

        slider_rect = (slx, sly - 20, slw, 50)  # Extended touch area

        # +/- buttons
        btn_y = sy + 100
        for bx, label, delta in [(px+40, "−", -1), (px+pw-90, "＋", +1)]:
            rrect(s, VDIM, (bx, btn_y, 50, 44), 10)
            bt = f["popup_btn"].render(label, True, WHITE)
            s.blit(bt, (bx + 25 - bt.get_width()//2, btn_y + 10))

        minus_rect = (px+40, btn_y, 50, 44)
        plus_rect = (px+pw-90, btn_y, 50, 44)

        # Preset buttons for specific types
        preset_rects = []
        if d["t"] == "ac":
            pry = btn_y + 60
            presets = [("16°C", 16), ("20°C", 20), ("24°C", 24), ("26°C", 26), ("28°C", 28)]
            bpw = (pw - 80 - 10*(len(presets)-1)) // len(presets)
            for j, (pl, pv) in enumerate(presets):
                bpx = px + 40 + j * (bpw + 10)
                active = d["v"] == pv
                bc = lerpc(VDIM, dc, 0.6) if active else VDIM
                rrect(s, bc, (bpx, pry, bpw, 36), 8)
                pt = f["stat"].render(pl, True, WHITE if active else GRAY)
                s.blit(pt, (bpx + (bpw-pt.get_width())//2, pry+9))
                preset_rects.append((bpx, pry, bpw, 36, pv))
        elif d["t"] == "light":
            pry = btn_y + 60
            presets = [("25%", 25), ("50%", 50), ("75%", 75), ("100%", 100)]
            bpw = (pw - 80 - 10*(len(presets)-1)) // len(presets)
            for j, (pl, pv) in enumerate(presets):
                bpx = px + 40 + j * (bpw + 10)
                active = d["v"] == pv
                bc = lerpc(VDIM, dc, 0.6) if active else VDIM
                rrect(s, bc, (bpx, pry, bpw, 36), 8)
                pt = f["stat"].render(pl, True, WHITE if active else GRAY)
                s.blit(pt, (bpx + (bpw-pt.get_width())//2, pry+9))
                preset_rects.append((bpx, pry, bpw, 36, pv))
    else:
        slider_rect = None
        minus_rect = None
        plus_rect = None
        preset_rects = []

    # Close button
    close_x, close_y = px + pw - 40, py + 12
    pygame.draw.circle(s, DIM, (close_x, close_y), 14)
    ct = f["stat"].render("×", True, WHITE)
    s.blit(ct, (close_x - ct.get_width()//2, close_y - ct.get_height()//2))
    close_rect = (close_x - 20, close_y - 20, 40, 40)

    return {
        "bounds": (px, py, pw, ph),
        "toggle": toggle_rect,
        "slider": slider_rect,
        "slider_x_range": (slx, slx + slw) if slider_rect else None,
        "minus": minus_rect if d["max"] > d["min"] else None,
        "plus": plus_rect if d["max"] > d["min"] else None,
        "presets": preset_rects if d["max"] > d["min"] else [],
        "close": close_rect,
    }

def handle_popup_touch(lx, ly, popup_info, is_drag=False):
    """Handle touch within popup. Returns True if consumed."""
    global popup_target, popup_dev, popup_dragging
    d = popup_dev
    if not d or not popup_info: return False
    pi = popup_info

    # Close button
    cx, cy, cw, ch = pi["close"]
    if cx<=lx<=cx+cw and cy<=ly<=cy+ch and not is_drag:
        popup_target = 0.0
        return True

    # Toggle
    if pi["toggle"] and not is_drag:
        tx, ty, tw, th = pi["toggle"]
        if tx<=lx<=tx+tw and ty<=ly<=ty+th:
            d["on"] = not d["on"]
            return True

    # Slider drag
    if pi["slider"] and pi["slider_x_range"]:
        sx, sy, sw, sh = pi["slider"]
        if sx<=lx<=sx+sw and sy<=ly<=sy+sh:
            smin, smax = pi["slider_x_range"]
            norm = max(0, min(1, (lx - smin) / (smax - smin)))
            d["v"] = int(d["min"] + norm * (d["max"] - d["min"]))
            popup_dragging = True
            return True

    # +/- buttons
    if pi["minus"] and not is_drag:
        mx, my, mw, mh = pi["minus"]
        if mx<=lx<=mx+mw and my<=ly<=my+mh:
            d["v"] = max(d["min"], d["v"] - 1)
            return True
    if pi["plus"] and not is_drag:
        px, py, pw, ph = pi["plus"]
        if px<=lx<=px+pw and py<=ly<=py+ph:
            d["v"] = min(d["max"], d["v"] + 1)
            return True

    # Presets
    for (prx, pry, prw, prh, pval) in pi.get("presets", []):
        if prx<=lx<=prx+prw and pry<=ly<=pry+prh and not is_drag:
            d["v"] = pval
            return True

    # Tap outside popup = close
    bx, by, bw, bh = pi["bounds"]
    if not (bx<=lx<=bx+bw and by<=ly<=by+bh) and not is_drag:
        popup_target = 0.0
        return True

    return True  # Consume touch within popup area

def handle(lx,ly,rr,sr,cards):
    global cur_room, page_off, popup_dev, popup_target
    for i,(rx,ry,rw,rh) in enumerate(rr):
        if rx<=lx<=rx+rw and ry<=ly<=ry+rh and i!=cur_room:
            cur_room=i; page_off=-250; return True
    for sx,sy,sw,sh,sc,idx in sr:
        if sx<=lx<=sx+sw and sy<=ly<=sy+sh:
            scene_a[idx]=1.0
            rm=rooms[cur_room]
            if "回家" in sc["n"]:
                for d in DEV[rm]: d["on"]=True
            elif "离家" in sc["n"]:
                for d in DEV[rm]: d["on"]=False
            elif "睡眠" in sc["n"]:
                for d in DEV.get("卧室",[]):
                    d["on"]=d["n"]=="床头灯"
                    if d["n"]=="床头灯": d["v"]=10
            elif "影院" in sc["n"]:
                for d in DEV.get("客厅",[]):
                    if d["n"]=="电视": d["on"]=True
                    elif d["n"]=="主灯": d["on"]=False
                    elif d["n"]=="氛围灯": d["on"]=True; d["v"]=15
            return True
    for cx,cy,cw,ch,d,key in cards:
        if cx<=lx<=cx+cw and cy<=ly<=cy+ch:
            # Check if tap is on toggle area (top-right)
            if lx > cx+cw-80 and ly < cy+50:
                d["on"]=not d["on"]; press_a[key]=1.0
            # Check if tap is on value/slider area (bottom)
            elif ly > cy+ch-40 and d["max"]>0:
                popup_dev = d
                popup_target = 1.0
            else:
                # Open popup for adjustable devices, toggle for simple
                if d["max"] > 0:
                    popup_dev = d
                    popup_target = 1.0
                else:
                    d["on"]=not d["on"]; press_a[key]=1.0
            return True
    return False

def tick(dt):
    global page_off
    for k in list(press_a):
        press_a[k]-=dt*8
        if press_a[k]<=0: del press_a[k]
    for k in list(scene_a):
        scene_a[k]-=dt*4
        if scene_a[k]<=0: del scene_a[k]
    if abs(page_off)>1: page_off*=max(0.01,1-dt*10)
    else: page_off=0

def main():
    global popup_dragging
    print("Smart Home UI v6 (with popups)",flush=True)
    pygame.init()
    screen = pygame.display.set_mode((PHYS_W,PHYS_H), pygame.FULLSCREEN)
    surf = pygame.Surface((W,H))
    dst_buf = bytearray(PHYS_W * PHYS_H * 4)
    dst_arr = (ctypes.c_uint8 * len(dst_buf)).from_buffer(dst_buf)

    fp=None
    for p in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"]:
        if os.path.exists(p): fp=p; break

    if fp:
        f={
            "clock":pygame.font.Font(fp,52),
            "title":pygame.font.Font(fp,34),
            "date": pygame.font.Font(fp,20),
            "room": pygame.font.Font(fp,24),
            "dev":  pygame.font.Font(fp,22),
            "stat": pygame.font.Font(fp,16),
            "scene":pygame.font.Font(fp,19),
            "badge":pygame.font.Font(fp,16),
            "tiny": pygame.font.Font(fp,14),
            "popup_title":pygame.font.Font(fp,30),
            "popup_val":pygame.font.Font(fp,36),
            "popup_btn":pygame.font.Font(fp,26),
        }
    else:
        f={k:pygame.font.Font(None,v) for k,v in
           [("clock",58),("title",38),("date",24),("room",28),("dev",26),
            ("stat",20),("scene",22),("badge",20),("tiny",18),
            ("popup_title",34),("popup_val",40),("popup_btn",30)]}

    touch=Touch(); clk=pygame.time.Clock()
    run=True; prev=None; cd=0
    rr=[]; sr=[]; cards=[]; popup_info=None
    lt=time.time()

    print("Ready.",flush=True)
    while run:
        now=time.time(); dt=min(now-lt,0.1); lt=now
        for e in pygame.event.get():
            if e.type==pygame.QUIT: run=False
            elif e.type==pygame.KEYDOWN and e.key==pygame.K_ESCAPE: run=False

        pts=touch.read(); ms=pygame.time.get_ticks()
        if pts:
            lx, ly = pts[0]
            if popup_anim > 0.5:
                # Popup is open - handle popup touch
                handle_popup_touch(lx, ly, popup_info, is_drag=(prev is not None))
                cd = ms + 100
            elif ms > cd and prev is None:
                if handle(lx,ly,rr,sr,cards): cd=ms+250
            prev = pts[0]
        else:
            prev = None
            popup_dragging = False

        tick(dt)

        surf.fill(BG)
        rr,sr = draw_sidebar(surf,f,now)
        cards = draw_content(surf,f,dt,now)
        popup_info = draw_popup(surf,f,dt)

        src_str = pygame.image.tostring(surf, "RGBX")
        src_arr = (ctypes.c_uint8 * len(src_str)).from_buffer_copy(src_str)
        _lib.rotate_cw90_fast(src_arr, dst_arr, W, H, W*4, PHYS_W*4)
        rotated_surf = pygame.image.fromstring(bytes(dst_buf), (PHYS_W, PHYS_H), "RGBX")
        screen.blit(rotated_surf, (0,0))

        pygame.display.flip()
        clk.tick(FPS)

    touch.close(); pygame.quit()

if __name__=="__main__": main()
