#!/usr/bin/env python3
"""
BSD 盲区检测上位机
手动选择端口连接 ESP32S3 → 运行桥接脚本 → 实时图形化显示
依赖: Python 3.x, tkinter (内置), pyserial (pip install pyserial)
用法: python bsd_monitor.py
"""

import tkinter as tk
from tkinter import ttk
import threading, time, math, sys, os, queue, collections

def list_serial_ports():
    """枚举所有串口，返回 [(port, desc), ...]"""
    try:
        import serial.tools.list_ports
        return [(p.device, p.description) for p in
                serial.tools.list_ports.comports()]
    except Exception:
        return []

MAX_R         = 30      # 雷达视图最大显示距离(m)
FOV_DEG       = 40      # 水平半角
ZONE_L        = -13     # 左盲区/中心 分界角
ZONE_R        = +13     # 中心/右盲区 分界角
TARGET_FADE   = 2.5     # 目标淡出时间(秒)
REFRESH_MS    = 60      # 界面刷新间隔

# ─── 颜色 ──────────────────────────────────────────────────────────
BG          = '#07101f'
PANEL_BG    = '#0b1928'
BORDER      = '#1a3050'
GRID        = '#0f2035'
RING_C      = '#183048'
FOV_C       = '#1e3a5a'
ZONE_L_N    = '#1a0808'   # 左盲区 无目标
ZONE_C_N    = '#161008'   # 正后方 无目标
ZONE_R_N    = '#1a0808'   # 右盲区 无目标
ZONE_L_W    = '#4a1010'   # 警告
ZONE_C_W    = '#3a2800'
ZONE_R_W    = '#4a1010'
ZONE_L_D    = '#8a1515'   # 危险
ZONE_C_D    = '#7a4000'
ZONE_R_D    = '#8a1515'
TGT_NEAR    = '#ff4444'
TGT_MID     = '#ffaa00'
TGT_FAR     = '#00dd77'
TEXT_DIM    = '#4a7090'
TEXT_NOM    = '#80b8d8'
TEXT_BRT    = '#c8e8ff'
CONN_OK     = '#00cc66'
CONN_ERR    = '#ff4444'
CONN_WAIT   = '#ffaa00'
GREEN       = '#00cc55'
YELLOW      = '#ffcc00'
RED         = '#ff4444'
WHITE       = '#ffffff'

# ─── 数据模型 ──────────────────────────────────────────────────────
class Target:
    __slots__ = ('r','a','v','oid','ts')
    def __init__(self, r, a, v, oid):
        self.r, self.a, self.v, self.oid = r, a, v, oid
        self.ts = time.time()

    def age(self):   return time.time() - self.ts
    def alpha(self): return max(0.0, 1.0 - self.age() / TARGET_FADE)

    def zone(self):
        if   self.a < ZONE_L: return 'L'
        elif self.a > ZONE_R: return 'R'
        return 'C'

    def threat(self):
        if self.r <  8: return 2
        if self.r < 20: return 1
        return 0

    def speed_kmh(self): return self.v * 3.6


# ─── 雷达画布 ──────────────────────────────────────────────────────
class RadarCanvas(tk.Canvas):
    W, H = 520, 530

    def __init__(self, master):
        super().__init__(master, width=self.W, height=self.H,
                         bg=BG, highlightthickness=0)
        self.cx  = self.W // 2
        self.cy  = self.H - 45
        self.scl = (self.H - 80) / MAX_R   # px / m
        self.targets = {}   # oid → Target
        self._build_static()

    # ── 坐标转换 ───────────────────────────────────────────────────
    def _p2xy(self, r, a_deg):
        a = math.radians(a_deg)
        return (self.cx + r * math.sin(a) * self.scl,
                self.cy - r * math.cos(a) * self.scl)

    def _arc_pts(self, r, a0, a1, steps=40):
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.extend(self._p2xy(r, a))
        return pts

    # ── 静态背景 ───────────────────────────────────────────────────
    def _build_static(self):
        cx, cy = self.cx, self.cy

        # 区域填充
        for color, a0, a1 in [
            (ZONE_L_N, -FOV_DEG, ZONE_L),
            (ZONE_C_N,  ZONE_L,  ZONE_R),
            (ZONE_R_N,  ZONE_R,  FOV_DEG),
        ]:
            pts = [cx, cy] + self._arc_pts(MAX_R * 1.02, a0, a1)
            self.create_polygon(pts, fill=color, outline='', tags='zone_base')

        # 距离环
        for d in (5, 10, 15, 20, 30):
            r_px = d * self.scl
            self.create_oval(cx-r_px, cy-r_px, cx+r_px, cy+r_px,
                             outline=RING_C, dash=(3,6), width=1)
            # 标签放在正中轴上
            self.create_text(cx+3, cy - r_px - 2, text=f'{d}m',
                             fill=TEXT_DIM, font=('Consolas', 8), anchor='sw')

        # FOV 边界 & 分区线
        for a, w, col in [
            (-FOV_DEG, 1, FOV_C),
            ( FOV_DEG, 1, FOV_C),
            ( ZONE_L,  1, GRID),
            ( ZONE_R,  1, GRID),
            ( 0,       1, GRID),
        ]:
            x1, y1 = self._p2xy(MAX_R * 1.04, a)
            self.create_line(cx, cy, x1, y1, fill=col, width=w)

        # 区域名称
        for a, label in [(-28, '左  盲  区'), (0, '正  后  方'), (28, '右  盲  区')]:
            x, y = self._p2xy(MAX_R * 0.72, a)
            self.create_text(x, y, text=label, fill=TEXT_DIM,
                             font=('Microsoft YaHei UI', 8), tags='zone_lbl')

        # 车辆图标
        w, h = 14, 22
        self.create_rectangle(cx-w, cy-h, cx+w, cy,
                              fill='#1a3060', outline='#3060a0', width=2, tags='car')
        self.create_text(cx, cy+14, text='▲ 本车',
                         fill='#3060a0', font=('Microsoft YaHei UI', 8, 'bold'))

    # ── 动态刷新 ───────────────────────────────────────────────────
    def refresh(self):
        self.delete('dyn')

        now   = time.time()
        zones = {'L': None, 'C': None, 'R': None}

        # 清理过期目标
        for oid in [k for k, t in self.targets.items() if t.age() > TARGET_FADE]:
            del self.targets[oid]

        # 收集区域最近目标
        for t in self.targets.values():
            z = t.zone()
            if zones[z] is None or t.r < zones[z].r:
                zones[z] = t

        # 区域告警覆盖
        zone_cfg = {
            'L': (-FOV_DEG, ZONE_L, (ZONE_L_N, ZONE_L_W, ZONE_L_D)),
            'C': ( ZONE_L,  ZONE_R, (ZONE_C_N, ZONE_C_W, ZONE_C_D)),
            'R': ( ZONE_R,  FOV_DEG,(ZONE_R_N, ZONE_R_W, ZONE_R_D)),
        }
        for zk, tgt in zones.items():
            if tgt is not None:
                a0, a1, colors = zone_cfg[zk]
                c = colors[tgt.threat()]
                pts = [self.cx, self.cy] + self._arc_pts(MAX_R * 1.02, a0, a1)
                self.create_polygon(pts, fill=c, outline='', tags='dyn')

        # 绘制目标 (由远到近，近的画在上面)
        for t in sorted(self.targets.values(), key=lambda x: -x.r):
            x, y = self._p2xy(min(t.r, MAX_R), t.a)
            thr = t.threat()
            color = (TGT_FAR, TGT_MID, TGT_NEAR)[thr]
            size  = (5, 7, 9)[thr]

            # 光晕
            self.create_oval(x-size*2.2, y-size*2.2, x+size*2.2, y+size*2.2,
                             fill='', outline=color, width=1,
                             stipple='gray25', tags='dyn')
            # 实心点
            self.create_oval(x-size, y-size, x+size, y+size,
                             fill=color, outline=WHITE, width=1, tags='dyn')
            # 速度箭头 (v>0=靠近 / v<0=远离)
            if abs(t.v) >= 1:
                arrow_len = min(abs(t.v) * 6, 30)
                ay = y + (arrow_len if t.v > 0 else -arrow_len)
                self.create_line(x, y, x, ay, fill=color, width=2,
                                 arrow=tk.LAST, arrowshape=(6,8,3), tags='dyn')
            # 标签
            txt = f'{t.r:.0f}m {t.a:+.0f}°'
            if abs(t.v) >= 1:
                txt += f' {t.speed_kmh():.0f}km/h'
            self.create_text(x + size + 5, y, text=txt,
                             fill=WHITE, font=('Consolas', 8),
                             anchor='w', tags='dyn')

        return zones   # 返回区域信息给面板


# ─── 信息面板 ──────────────────────────────────────────────────────
class InfoPanel(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=PANEL_BG, bd=0)
        self._build()

    def _lbl(self, parent, text, fg=TEXT_NOM, size=10, bold=False, **kw):
        f = ('Microsoft YaHei UI', size, 'bold') if bold else ('Microsoft YaHei UI', size)
        return tk.Label(parent, text=text, fg=fg, bg=PANEL_BG, font=f, **kw)

    def _build(self):
        pad = dict(padx=10, pady=4)

        # ── 标题 ──
        self._lbl(self, 'BSD  盲区预警系统', fg=TEXT_BRT, size=13, bold=True
                  ).pack(pady=(14, 4))
        tk.Frame(self, bg=BORDER, height=1).pack(fill='x', padx=8)

        # ── 区域状态 ──
        self._lbl(self, '区域状态', fg=TEXT_DIM, size=9).pack(anchor='w', **pad)
        zone_row = tk.Frame(self, bg=PANEL_BG)
        zone_row.pack(fill='x', padx=10, pady=2)
        self.zone_frames = {}
        self.zone_labels = {}
        for zk, name in [('L','左盲区'), ('C','正后方'), ('R','右盲区')]:
            f = tk.Frame(zone_row, bg=GRID, bd=1, relief='flat', width=82, height=64)
            f.pack(side='left', padx=3, expand=True, fill='x')
            f.pack_propagate(False)
            n = tk.Label(f, text=name, fg=TEXT_DIM,
                         bg=GRID, font=('Microsoft YaHei UI', 9))
            n.pack(pady=(8,2))
            v = tk.Label(f, text='安全', fg=GREEN,
                         bg=GRID, font=('Microsoft YaHei UI', 11, 'bold'))
            v.pack()
            self.zone_frames[zk] = (f, n, v)

        tk.Frame(self, bg=BORDER, height=1).pack(fill='x', padx=8, pady=6)

        # ── 目标列表 ──
        self._lbl(self, '检测目标', fg=TEXT_DIM, size=9).pack(anchor='w', **pad)
        tgt_frame = tk.Frame(self, bg=PANEL_BG)
        tgt_frame.pack(fill='both', expand=True, padx=10)

        self.tgt_rows = []
        cols = ['ID', '距离', '角度', '速度', '区域']
        # 表头
        hdr = tk.Frame(tgt_frame, bg=GRID)
        hdr.pack(fill='x')
        for i, c in enumerate(cols):
            tk.Label(hdr, text=c, fg=TEXT_DIM, bg=GRID,
                     font=('Consolas', 8), width=[3,5,5,8,5][i]
                     ).grid(row=0, column=i, padx=2, pady=2)
        # 数据行 (最多8条)
        self.tgt_container = tk.Frame(tgt_frame, bg=PANEL_BG)
        self.tgt_container.pack(fill='x')
        for i in range(8):
            row_lbls = []
            row_f = tk.Frame(self.tgt_container,
                             bg=BG if i % 2 == 0 else PANEL_BG)
            row_f.pack(fill='x')
            for j, w in enumerate([3,5,5,8,5]):
                l = tk.Label(row_f, text='', fg=TEXT_NOM,
                             bg=BG if i%2==0 else PANEL_BG,
                             font=('Consolas', 9), width=w)
                l.grid(row=0, column=j, padx=2, pady=1)
                row_lbls.append(l)
            self.tgt_rows.append((row_f, row_lbls))

        tk.Frame(self, bg=BORDER, height=1).pack(fill='x', padx=8, pady=6)

        # ── 统计信息 ──
        stats_f = tk.Frame(self, bg=PANEL_BG)
        stats_f.pack(fill='x', padx=10, pady=2)
        self.stat_vars = {}
        for key, lbl in [('fps','帧率'), ('total','总帧'), ('targets','目标数')]:
            r = tk.Frame(stats_f, bg=PANEL_BG)
            r.pack(fill='x', pady=1)
            tk.Label(r, text=lbl+':', fg=TEXT_DIM, bg=PANEL_BG,
                     font=('Consolas', 9), width=6, anchor='w').pack(side='left')
            v = tk.Label(r, text='--', fg=TEXT_NOM, bg=PANEL_BG,
                         font=('Consolas', 9), anchor='w')
            v.pack(side='left')
            self.stat_vars[key] = v

        tk.Frame(self, bg=BORDER, height=1).pack(fill='x', padx=8, pady=6)

        # ── 连接状态 ──
        conn_f = tk.Frame(self, bg=PANEL_BG)
        conn_f.pack(fill='x', padx=10, pady=(0,10))
        tk.Label(conn_f, text='连接:', fg=TEXT_DIM, bg=PANEL_BG,
                 font=('Consolas', 9)).pack(side='left')
        self.conn_lbl = tk.Label(conn_f, text='连接中...', fg=CONN_WAIT,
                                  bg=PANEL_BG, font=('Consolas', 9, 'bold'))
        self.conn_lbl.pack(side='left', padx=4)

    # ── 更新方法 ──
    def update_zones(self, zones_tgt):
        """zones_tgt: {'L': Target|None, 'C': ..., 'R': ...}"""
        colors_bg  = {0: GRID, 1: '#2a1800', 2: '#3a0808'}
        colors_fg  = {0: GREEN, 1: YELLOW, 2: RED}
        texts      = {0: '安全', 1: '注意', 2: '警告'}
        for zk, tgt in zones_tgt.items():
            f, n_lbl, v_lbl = self.zone_frames[zk]
            lvl = tgt.threat() if tgt else 0
            bg = colors_bg[lvl]
            f.config(bg=bg); n_lbl.config(bg=bg); v_lbl.config(bg=bg)
            if tgt:
                v_lbl.config(text=f'{tgt.r:.0f}m', fg=colors_fg[lvl])
                n_lbl.config(fg=TEXT_NOM)
            else:
                v_lbl.config(text='安全', fg=GREEN)
                n_lbl.config(fg=TEXT_DIM)

    def update_targets(self, targets):
        """targets: list of Target"""
        sorted_t = sorted(targets, key=lambda t: t.r)
        for i, (row_f, lbls) in enumerate(self.tgt_rows):
            if i < len(sorted_t):
                t = sorted_t[i]
                thr = t.threat()
                c = (TGT_FAR, TGT_MID, TGT_NEAR)[thr]
                lbls[0].config(text=str(t.oid),                fg=c)
                lbls[1].config(text=f'{t.r:.0f}m',             fg=c)
                lbls[2].config(text=f'{t.a:+.0f}°',            fg=c)
                lbls[3].config(text=f'{t.speed_kmh():+.1f}km/h', fg=c)
                lbls[4].config(text=t.zone(),                   fg=c)
            else:
                for l in lbls:
                    l.config(text='', fg=TEXT_NOM)

    def update_stats(self, fps, total, n_targets):
        self.stat_vars['fps'].config(text=f'{fps:.1f} Hz')
        self.stat_vars['total'].config(text=str(total))
        self.stat_vars['targets'].config(text=str(n_targets))

    def set_conn(self, state, port=''):
        cfg = {
            'ok':      (f'已连接  {port}', CONN_OK),
            'error':   ('连接失败',         CONN_ERR),
            'waiting': ('连接中...',        CONN_WAIT),
            'idle':    ('未连接',           TEXT_DIM),
        }
        txt, col = cfg.get(state, ('--', TEXT_DIM))
        self.conn_lbl.config(text=txt, fg=col)


# ─── 连接工具栏 ────────────────────────────────────────────────────
class ConnBar(tk.Frame):
    def __init__(self, master, on_connect, on_disconnect):
        super().__init__(master, bg=GRID, pady=6)
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect
        self._build()

    def _build(self):
        tk.Label(self, text='端口:', fg=TEXT_NOM, bg=GRID,
                 font=('Consolas', 9)).pack(side='left', padx=(10, 4))

        self.port_var = tk.StringVar()
        self.combo = ttk.Combobox(self, textvariable=self.port_var,
                                  width=18, state='readonly',
                                  font=('Consolas', 9))
        self.combo.pack(side='left', padx=2)

        self.refresh_btn = tk.Button(
            self, text='⟳', fg=TEXT_NOM, bg=BORDER,
            activebackground='#2a4a6a', activeforeground=WHITE,
            relief='flat', padx=6, font=('Consolas', 10),
            command=self.refresh_ports)
        self.refresh_btn.pack(side='left', padx=4)

        self.conn_btn = tk.Button(
            self, text='连接', fg=WHITE, bg='#1a4a1a',
            activebackground='#2a7a2a', activeforeground=WHITE,
            relief='flat', padx=14, font=('Microsoft YaHei UI', 9, 'bold'),
            command=self._toggle)
        self.conn_btn.pack(side='left', padx=6)

        self.status_lbl = tk.Label(
            self, text='', fg=TEXT_DIM, bg=GRID,
            font=('Consolas', 9))
        self.status_lbl.pack(side='left', padx=10)

        self.refresh_ports()

    def refresh_ports(self):
        ports = list_serial_ports()
        if ports:
            values = [f'{p}  {d[:30]}' for p, d in ports]
            self.combo['values'] = values
            # 优先选上次或 COM26
            cur = self.port_var.get()
            if not cur or not any(cur.startswith(p) for p, _ in ports):
                # 默认选第一个 USB 串口
                for p, d in ports:
                    if 'USB' in d or '303a' in d.lower() or 'CH34' in d or 'CP21' in d:
                        self.port_var.set(f'{p}  {d[:30]}')
                        return
                self.port_var.set(values[0])
        else:
            self.combo['values'] = ['(无可用串口)']
            self.port_var.set('(无可用串口)')

    def get_port(self):
        val = self.port_var.get().strip()
        return val.split()[0] if val else ''

    def set_state(self, connected, msg=''):
        if connected:
            self.conn_btn.config(text='断开', bg='#4a1a1a',
                                 activebackground='#7a2a2a')
            self.combo.config(state='disabled')
            self.refresh_btn.config(state='disabled')
            self.status_lbl.config(text=msg, fg=CONN_OK)
        else:
            self.conn_btn.config(text='连接', bg='#1a4a1a',
                                 activebackground='#2a7a2a')
            self.combo.config(state='readonly')
            self.refresh_btn.config(state='normal')
            self.status_lbl.config(text=msg,
                                   fg=CONN_ERR if msg else TEXT_DIM)

    def set_msg(self, msg, color=TEXT_DIM):
        self.status_lbl.config(text=msg, fg=color)

    def _toggle(self):
        if self.conn_btn['text'] == '连接':
            port = self.get_port()
            if port:
                self._on_connect(port)
        else:
            self._on_disconnect()


# ─── 日志栏 ────────────────────────────────────────────────────────
class LogBar(tk.Frame):
    def __init__(self, master):
        super().__init__(master, bg=BG, height=22)
        self.pack_propagate(False)
        self._lbl = tk.Label(self, text='', fg=TEXT_DIM, bg=BG,
                             font=('Consolas', 8), anchor='w')
        self._lbl.pack(fill='x', padx=8)

    def log(self, msg, color=TEXT_DIM):
        self._lbl.config(text=msg, fg=color)


# ─── 主应用 ────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('BSD 盲区检测上位机')
        self.resizable(False, False)
        self.configure(bg=BG)

        self.q         = queue.Queue()
        self.frame_cnt = 0
        self.fps_buf   = collections.deque(maxlen=20)
        self._ser      = None
        self._stop     = threading.Event()
        self._port     = ''

        self._build_ui()
        self._tick()
        self.protocol('WM_DELETE_WINDOW', self._quit)

    # ── UI 构建 ──────────────────────────────────────────────────
    def _build_ui(self):
        # 顶部工具栏
        self.connbar = ConnBar(self, self._connect, self._disconnect)
        self.connbar.pack(fill='x')

        # 主体
        body = tk.Frame(self, bg=BG)
        body.pack(fill='both', expand=True)

        # 左：雷达画布
        left = tk.Frame(body, bg=BG, padx=4, pady=4)
        left.pack(side='left')
        self.radar = RadarCanvas(left)
        self.radar.pack()

        # 右：信息面板
        right = tk.Frame(body, bg=PANEL_BG, width=242,
                         highlightbackground=BORDER, highlightthickness=1)
        right.pack(side='right', fill='both')
        right.pack_propagate(False)
        self.panel = InfoPanel(right)
        self.panel.pack(fill='both', expand=True)

        # 底部日志
        self.logbar = LogBar(self)
        self.logbar.pack(fill='x')

        # 初始状态
        self.panel.set_conn('idle')

    # ── 连接 / 断开 ───────────────────────────────────────────────
    def _connect(self, port):
        self._port = port
        self._stop.clear()
        self.frame_cnt = 0
        self.fps_buf.clear()
        self.radar.targets.clear()
        self._ser = None

        self.connbar.set_state(False)
        self.connbar.set_msg('正在连接串口...', CONN_WAIT)
        self.panel.set_conn('waiting', port)
        self.logbar.log(f'连接 {port} ...', CONN_WAIT)

        threading.Thread(target=self._worker, args=(port,), daemon=True).start()

    def _disconnect(self):
        self._stop.set()
        if self._ser:
            try: self._ser.close()
            except: pass
            self._ser = None
        self.connbar.set_state(False, '已断开')
        self.panel.set_conn('idle')
        self.logbar.log('已断开连接', TEXT_DIM)

    def _worker(self, port):
        try:
            import serial
        except ImportError:
            self.q.put(('err', '请先安装 pyserial: pip install pyserial'))
            return
        try:
            # 直连串口，DTR/RTS=False 防止触发 ESP32 复位
            ser = serial.Serial()
            ser.port     = port
            ser.baudrate = 115200
            ser.timeout  = 1.5
            ser.dtr      = False
            ser.rts      = False
            ser.open()
            self._ser = ser
        except Exception as e:
            self.q.put(('err', f'串口打开失败: {str(e)[:50]}'))
            return

        # 等待第一条 BSD: 行（最多 8 秒）
        deadline = time.time() + 8
        ready = False
        while time.time() < deadline and not self._stop.is_set():
            try:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode('utf-8', errors='ignore').strip()
                if line.startswith('BSD:'):
                    ready = True
                    self.q.put(('ok', port))
                    self.q.put(('data', line))
                    break
            except Exception:
                break

        if not ready:
            self.q.put(('err', '等待数据超时，确认 ESP32 已运行 bsd_ble.py'))
            ser.close()
            return

        # 主读取循环
        while not self._stop.is_set():
            try:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode('utf-8', errors='ignore').strip()
                if line.startswith('BSD:'):
                    self.q.put(('data', line))
            except Exception as e:
                if not self._stop.is_set():
                    self.q.put(('err', f'读取中断: {str(e)[:40]}'))
                break

        ser.close()

    # ── 定时刷新 ─────────────────────────────────────────────────
    def _tick(self):
        self._process_q()
        zones   = self.radar.refresh()
        targets = list(self.radar.targets.values())
        self.panel.update_zones(zones)
        self.panel.update_targets(targets)

        now = time.time()
        self.fps_buf.append(now)
        fps = ((len(self.fps_buf)-1) / (self.fps_buf[-1]-self.fps_buf[0])
               if len(self.fps_buf) >= 2 else 0.0)
        self.panel.update_stats(fps, self.frame_cnt, len(targets))

        self.after(REFRESH_MS, self._tick)

    def _process_q(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'ok':
                    self.connbar.set_state(True, f'已连接 {val}')
                    self.panel.set_conn('ok', val)
                    self.logbar.log(f'已连接 {val}', CONN_OK)
                elif kind == 'err':
                    self.connbar.set_state(False, val)
                    self.panel.set_conn('error')
                    self.logbar.log(val, CONN_ERR)
                elif kind == 'msg':
                    self.connbar.set_msg(val, CONN_WAIT)
                    self.logbar.log(val, CONN_WAIT)
                elif kind == 'data':
                    self._parse(val)
        except queue.Empty:
            pass

    # ── 数据解析 ─────────────────────────────────────────────────
    def _parse(self, line):
        self.frame_cnt += 1
        try:
            parts = line.split(';')
            n = int(parts[0].split(':')[1])
            if n == 0:
                return
            for seg in parts[1:]:
                r_s, a_s, v_s, id_s = seg.split(',')
                t = Target(float(r_s), float(a_s), float(v_s), int(id_s))
                self.radar.targets[t.oid] = t
        except Exception:
            pass

    # ── 退出 ─────────────────────────────────────────────────────
    def _quit(self):
        self._stop.set()
        if self._ser:
            try: self._ser.close()
            except: pass
        self.destroy()


# ─── 入口 ──────────────────────────────────────────────────────────
if __name__ == '__main__':
    app = App()
    app.mainloop()
