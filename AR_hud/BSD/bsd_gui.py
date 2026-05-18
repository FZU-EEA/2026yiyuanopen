#!/usr/bin/env python3
"""
MS60-3015 BSD Radar GUI
AT6010 HCI @ 921600 baud  |  TYPE=0x07 BSD auto-report
"""
import sys, struct, time, threading, math, queue
import tkinter as tk
from tkinter import ttk, scrolledtext
import serial

# ── 配置 ─────────────────────────────────────────────────────────────────────
PORT       = sys.argv[1] if len(sys.argv) > 1 else 'COM48'
BAUD       = 921600
CMD_ENABLE = bytes([0x58, 0xD1, 0x01, 0x01, 0x2B, 0x01])
BSD_TYPE   = 0x07

# TYPE=0x00 fmcw_det_info_t (20 bytes payload after TYPE byte)
# is_det(1) det_result(1) range_mm(u16) angle_deg(s16) velo(s16) rsv(6) rb_conf(1) angle_conf(1) frame_idx(u32)
TYPE_NAMES = {0x00:'FMCW', 0x01:'HTM', 0x02:'POD', 0x03:'MOT',
              0x04:'BHR', 0x05:'RGN', 0x06:'BHRs', 0x07:'BSD'}
MAX_R      = 5          # 雷达图最大显示距离(m)
ZONE_L     = -13        # 左区边界角度
ZONE_R     = +13        # 右区边界角度

# ── AT6010 BSD帧解析 ──────────────────────────────────────────────────────────
class AT6010Parser:
    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes):
        """返回 list of (frame_type, parsed_data)"""
        self._buf += data
        results = []
        while True:
            idx = self._buf.find(0x5A)
            if idx < 0: self._buf.clear(); break
            if idx > 0: del self._buf[:idx]
            if len(self._buf) < 3: break
            length = self._buf[1]
            total  = 3 + length
            if len(self._buf) < total: break
            frame = bytes(self._buf[:total])
            del self._buf[:total]
            if (sum(frame[:-1]) & 0xFF) != frame[-1]: continue
            ftype   = frame[2]
            payload = frame[3:-1]

            if ftype == BSD_TYPE:            # TYPE=0x07 BSD
                if len(payload) < 4: continue
                obj_num = struct.unpack_from('<H', payload, 0)[0]
                offset  = 4
                tgts = []
                for _ in range(obj_num):
                    if offset + 4 > len(payload): break
                    r, a, v, tid = struct.unpack_from('bbbB', payload, offset)
                    tgts.append({'r': r, 'a': a, 'v': v, 'id': tid})
                    offset += 4
                results.append((ftype, tgts))

            elif ftype == 0x00:              # TYPE=0x00 FMCW general detection
                if len(payload) < 12: continue
                is_det   = payload[0]
                det_res  = payload[1]
                range_mm = struct.unpack_from('<H', payload, 2)[0]
                angle_d  = struct.unpack_from('<h', payload, 4)[0]
                # Convert to same scale as BSD (meters, degrees)
                r_m = round(range_mm / 100, 2)   # mm→cm→m approximation
                results.append((ftype, {
                    'is_det': is_det, 'det_result': det_res,
                    'range_mm': range_mm, 'r': r_m, 'a': angle_d
                }))

            elif ftype == 0x03:              # TYPE=0x03 MOT motion detection
                if len(payload) < 8: continue
                is_det   = payload[0]
                det_res  = payload[1]
                range_mm = struct.unpack_from('<H', payload, 2)[0]
                angle_d  = struct.unpack_from('<h', payload, 4)[0]
                r_m = round(range_mm / 100, 2)
                results.append((ftype, {
                    'is_det': is_det, 'det_result': det_res,
                    'range_mm': range_mm, 'r': r_m, 'a': angle_d
                }))

            else:                            # 其他类型，仅记录
                results.append((ftype, None))

        return results


# ── 串口读取线程 ──────────────────────────────────────────────────────────────
class SerialReader(threading.Thread):
    def __init__(self, port, baud, data_q, log_q, stop_evt):
        super().__init__(daemon=True)
        self.port    = port
        self.baud    = baud
        self.data_q  = data_q   # parsed target lists
        self.log_q   = log_q    # raw log strings
        self.stop    = stop_evt
        self.parser  = AT6010Parser()
        self.connected = False

    def run(self):
        while not self.stop.is_set():
            try:
                with serial.Serial(self.port, self.baud, timeout=0.05) as ser:
                    self.connected = True
                    self.log_q.put(f'[CONN] {self.port} @ {self.baud}\n')
                    ser.reset_input_buffer()
                    ser.write(CMD_ENABLE)
                    time.sleep(0.3)
                    ack = ser.read(32)
                    if ack:
                        self.log_q.put(f'[ACK ] {ack.hex()}\n')
                    ser.reset_input_buffer()
                    self.log_q.put('[RDY ] 等待目标...\n')
                    frame_n = 0
                    while not self.stop.is_set():
                        n = ser.in_waiting
                        chunk = ser.read(n if n > 0 else 128)
                        if not chunk: continue
                        raw_hex = ' '.join(f'{b:02X}' for b in chunk[:20])
                        self.log_q.put(f'[RAW  +{len(chunk)}B] {raw_hex}{"..." if len(chunk)>20 else ""}\n')
                        self.data_q.put(('bytes', len(chunk), None))
                        for ftype, parsed in self.parser.feed(chunk):
                            frame_n += 1
                            tname = TYPE_NAMES.get(ftype, f'T{ftype:02X}')
                            if ftype == BSD_TYPE:
                                self.data_q.put(('bsd', frame_n, parsed))
                                if parsed:
                                    for t in parsed:
                                        self.log_q.put(
                                            f'[BSD #{frame_n:04d}] '
                                            f'r={t["r"]:+3d}m  a={t["a"]:+4d}°  '
                                            f'v={t["v"]:+3d}m/s  id={t["id"]}\n'
                                        )
                                else:
                                    self.log_q.put(f'[BSD #{frame_n:04d}] 无目标\n')
                            elif ftype in (0x00, 0x03) and parsed:
                                self.data_q.put(('fmcw', frame_n, parsed))
                                self.log_q.put(
                                    f'[{tname}#{frame_n:04d}] '
                                    f'det={parsed["is_det"]}  '
                                    f'r={parsed["r"]}m  a={parsed["a"]}°  '
                                    f'({parsed["range_mm"]}mm)\n'
                                )
                            else:
                                self.data_q.put(('other', frame_n, tname))
                                self.log_q.put(f'[{tname} #{frame_n:04d}]\n')
            except serial.SerialException as e:
                self.connected = False
                self.log_q.put(f'[ERR ] {e}\n')
                self.stop.wait(2.0)
            except Exception as e:
                self.log_q.put(f'[EXC ] {e}\n')
                self.stop.wait(1.0)


# ── 主GUI ─────────────────────────────────────────────────────────────────────
class BsdGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'BSD Radar Monitor  —  {PORT}')
        self.configure(bg='#1a1a2e')
        self.geometry('1100x680')
        self.resizable(True, True)

        self._targets  = []
        self._frame_n  = 0       # BSD帧计数
        self._all_frames = 0     # 所有帧计数
        self._bytes_rx = 0       # 收到总字节数
        self._fps_cnt  = 0
        self._fps_t    = time.monotonic()
        self._fps      = 0.0
        self._data_q   = queue.Queue()
        self._log_q    = queue.Queue()
        self._stop     = threading.Event()

        self._build_ui()
        self._reader = SerialReader(PORT, BAUD, self._data_q, self._log_q, self._stop)
        self._reader.start()
        self._poll()
        self.protocol('WM_DELETE_WINDOW', self._on_close)

    # ── UI布局 ────────────────────────────────────────────────────────────────
    def _build_ui(self):
        # 顶部状态栏
        top = tk.Frame(self, bg='#16213e', height=36)
        top.pack(fill='x', side='top')
        self._lbl_status = tk.Label(top, text=f'● {PORT} @ {BAUD}',
                                    fg='#00ff88', bg='#16213e',
                                    font=('Consolas', 11, 'bold'))
        self._lbl_status.pack(side='left', padx=12, pady=6)
        self._lbl_fps = tk.Label(top, text='BSD: 0fps  All: 0  RX: 0B',
                                 fg='#aaaacc', bg='#16213e',
                                 font=('Consolas', 10))
        self._lbl_fps.pack(side='left', padx=20)
        self._lbl_targets = tk.Label(top, text='Targets: 0',
                                     fg='#ffcc00', bg='#16213e',
                                     font=('Consolas', 11, 'bold'))
        self._lbl_targets.pack(side='right', padx=16)

        # 主体：左=雷达图  右=日志
        body = tk.Frame(self, bg='#1a1a2e')
        body.pack(fill='both', expand=True)

        # ── 雷达画布 ──────────────────────────────────────────────────────────
        lf = tk.Frame(body, bg='#1a1a2e')
        lf.pack(side='left', fill='both', expand=True, padx=8, pady=8)
        tk.Label(lf, text='雷达视图 (俯视)', fg='#8888bb', bg='#1a1a2e',
                 font=('Consolas', 10)).pack(anchor='w')
        self._canvas = tk.Canvas(lf, bg='#0d0d1a', highlightthickness=0)
        self._canvas.pack(fill='both', expand=True)
        self._canvas.bind('<Configure>', lambda e: self._draw_radar())

        # ── 日志面板 ──────────────────────────────────────────────────────────
        rf = tk.Frame(body, bg='#1a1a2e', width=380)
        rf.pack(side='right', fill='y', padx=(0,8), pady=8)
        rf.pack_propagate(False)

        # 区域状态
        zf = tk.Frame(rf, bg='#1a1a2e')
        zf.pack(fill='x', pady=(0,6))
        tk.Label(zf, text='区域状态', fg='#8888bb', bg='#1a1a2e',
                 font=('Consolas', 10)).pack(anchor='w')
        zrow = tk.Frame(zf, bg='#1a1a2e')
        zrow.pack(fill='x')
        self._zone_labels = {}
        for z, txt in [('L','LEFT'), ('C','CENTER'), ('R','RIGHT')]:
            f = tk.Frame(zrow, bg='#223322', relief='flat', bd=1)
            f.pack(side='left', fill='x', expand=True, padx=2)
            lbl = tk.Label(f, text=f'{txt}\nCLEAR', fg='#44cc44', bg='#223322',
                           font=('Consolas', 9, 'bold'), width=10, justify='center')
            lbl.pack(padx=4, pady=4)
            self._zone_labels[z] = (f, lbl)

        # 目标列表
        tk.Label(rf, text='目标列表', fg='#8888bb', bg='#1a1a2e',
                 font=('Consolas', 10)).pack(anchor='w', pady=(4,2))
        cols = ('ID','Range','Angle','Vel','Zone','Level')
        self._tree = ttk.Treeview(rf, columns=cols, show='headings', height=6)
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview', background='#0d0d1a', foreground='#ccccdd',
                        fieldbackground='#0d0d1a', rowheight=22)
        style.configure('Treeview.Heading', background='#16213e',
                        foreground='#8888cc', font=('Consolas', 9, 'bold'))
        for c, w in zip(cols, [35, 60, 60, 55, 60, 60]):
            self._tree.heading(c, text=c)
            self._tree.column(c, width=w, anchor='center')
        self._tree.pack(fill='x')

        # 串口日志
        tk.Label(rf, text='串口实时日志', fg='#8888bb', bg='#1a1a2e',
                 font=('Consolas', 10)).pack(anchor='w', pady=(8,2))
        self._log = scrolledtext.ScrolledText(
            rf, bg='#080810', fg='#88ff88', insertbackground='white',
            font=('Consolas', 9), wrap='none', state='disabled')
        self._log.pack(fill='both', expand=True)
        # 色彩标签
        self._log.tag_config('conn',  foreground='#00ffcc')
        self._log.tag_config('bsd',   foreground='#ffff66')
        self._log.tag_config('err',   foreground='#ff4444')
        self._log.tag_config('raw',   foreground='#445566')
        self._log.tag_config('ack',   foreground='#44ff88')

        clr_btn = tk.Button(rf, text='清空日志', bg='#223355', fg='#aaaacc',
                            relief='flat', font=('Consolas', 9),
                            command=self._clear_log)
        clr_btn.pack(anchor='e', pady=(2,0))

    # ── 雷达图绘制 ────────────────────────────────────────────────────────────
    def _draw_radar(self):
        cv = self._canvas
        cv.delete('all')
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 50 or H < 50:
            return

        cx = W // 2
        cy = int(H * 0.88)
        r_max = min(cx - 20, cy - 20)

        # 扇形区域背景（左/中/右）
        for start_a, end_a, color in [
            (-90, ZONE_L,  '#1a1a10'),
            (ZONE_L, ZONE_R, '#0d1a0d'),
            (ZONE_R, 90,   '#1a1a10'),
        ]:
            pts = self._arc_poly(cx, cy, r_max,
                                  90 - end_a, 90 - start_a, steps=30)
            cv.create_polygon(pts, fill=color, outline='')

        # 距离圆弧
        for ri, label in [(1,'1m'),(2,'2m'),(3,'3m'),(4,'4m'),(5,'5m')]:
            rp = int(ri / MAX_R * r_max)
            cv.create_arc(cx-rp, cy-rp, cx+rp, cy+rp,
                          start=0, extent=180,
                          outline='#223344', style='arc', width=1)
            cv.create_text(cx + rp + 4, cy - 4, text=label,
                           fill='#334455', font=('Consolas', 8), anchor='w')

        # 角度线
        for ang in range(-60, 61, 15):
            rad = math.radians(90 - ang)
            x2  = cx + r_max * math.cos(rad)
            y2  = cy - r_max * math.sin(rad)
            cv.create_line(cx, cy, x2, y2, fill='#1a2a3a', width=1)
            lx  = cx + (r_max + 12) * math.cos(rad)
            ly  = cy - (r_max + 12) * math.sin(rad)
            cv.create_text(lx, ly, text=f'{ang}°',
                           fill='#334466', font=('Consolas', 8), anchor='center')

        # 区域分界线
        for ang in [ZONE_L, ZONE_R]:
            rad = math.radians(90 - ang)
            x2  = cx + r_max * math.cos(rad)
            y2  = cy - r_max * math.sin(rad)
            cv.create_line(cx, cy, x2, y2, fill='#334433', width=1, dash=(4,4))

        # 区域标签
        for ang, txt in [(-45,'LEFT'),(0,'CENTER'),(45,'RIGHT')]:
            rad = math.radians(90 - ang)
            lx  = cx + int(r_max * 0.55) * math.cos(rad)
            ly  = cy - int(r_max * 0.55) * math.sin(rad)
            cv.create_text(lx, ly, text=txt,
                           fill='#336633', font=('Consolas', 8, 'bold'))

        # 原点
        cv.create_oval(cx-4, cy-4, cx+4, cy+4, fill='#aaaacc', outline='')

        # 绘制目标
        for t in self._targets:
            r, a = t['r'], t['a']
            if r <= 0: continue
            rp  = min(int(abs(r) / MAX_R * r_max), r_max - 4)
            rad = math.radians(90 - a)
            tx  = cx + rp * math.cos(rad)
            ty  = cy - rp * math.sin(rad)

            threat = 'danger' if abs(r) < 1 else ('warn' if abs(r) < 2 else 'ok')
            color  = '#ff3333' if threat == 'danger' else ('#ffcc00' if threat == 'warn' else '#33ff88')
            size   = 10 if threat == 'danger' else (8 if threat == 'warn' else 6)

            cv.create_oval(tx-size, ty-size, tx+size, ty+size,
                           fill=color, outline='white', width=1)
            cv.create_text(tx, ty - size - 8,
                           text=f'#{t["id"]} {r}m/{a}°',
                           fill=color, font=('Consolas', 8, 'bold'))

        # 扫描线（装饰）
        cv.create_arc(cx-r_max, cy-r_max, cx+r_max, cy+r_max,
                      start=0, extent=180,
                      outline='#2244aa', style='arc', width=2)

    def _arc_poly(self, cx, cy, r, a1, a2, steps=20):
        pts = [cx, cy]
        for i in range(steps + 1):
            ang = math.radians(a1 + (a2 - a1) * i / steps)
            pts += [cx + r * math.cos(ang), cy - r * math.sin(ang)]
        pts += [cx, cy]
        return pts

    # ── 状态更新 ──────────────────────────────────────────────────────────────
    def _update_zones(self, targets):
        zones = {'L': None, 'C': None, 'R': None}
        for t in targets:
            z = 'L' if t['a'] < ZONE_L else ('R' if t['a'] > ZONE_R else 'C')
            if zones[z] is None or abs(t['r']) < abs(zones[z]['r']):
                zones[z] = t

        zone_names = {'L': 'LEFT', 'C': 'CENTER', 'R': 'RIGHT'}
        for z, (frame, lbl) in self._zone_labels.items():
            tgt = zones[z]
            if tgt:
                threat = 'danger' if abs(tgt['r']) < 1 else ('warn' if abs(tgt['r']) < 2 else 'ok')
                bg = '#441111' if threat=='danger' else ('#443311' if threat=='warn' else '#113311')
                fg = '#ff4444' if threat=='danger' else ('#ffcc00' if threat=='warn' else '#44ff44')
                txt = f'{zone_names[z]}\n{tgt["r"]}m {tgt["a"]}°'
            else:
                bg, fg = '#1a221a', '#44cc44'
                txt = f'{zone_names[z]}\nCLEAR'
            frame.config(bg=bg)
            lbl.config(bg=bg, fg=fg, text=txt)

    def _update_tree(self, targets):
        for row in self._tree.get_children():
            self._tree.delete(row)
        for t in sorted(targets, key=lambda x: abs(x['r'])):
            z = 'L' if t['a'] < ZONE_L else ('R' if t['a'] > ZONE_R else 'C')
            thr = 'DANGER' if abs(t['r'])<1 else ('WARN' if abs(t['r'])<2 else 'OK')
            self._tree.insert('', 'end', values=(
                t['id'], f"{t['r']}m", f"{t['a']}°", f"{t['v']}m/s", z, thr
            ))

    def _append_log(self, text):
        tag = 'raw'
        if '[CONN]' in text or '[RDY ]' in text: tag = 'conn'
        elif '[BSD#' in text:                     tag = 'bsd'
        elif '[ERR ]' in text or '[EXC ]' in text: tag = 'err'
        elif '[ACK ]' in text:                    tag = 'ack'
        self._log.config(state='normal')
        self._log.insert('end', text, tag)
        if self._log.yview()[1] > 0.85:
            self._log.see('end')
        # 限制行数
        lines = int(self._log.index('end').split('.')[0])
        if lines > 800:
            self._log.delete('1.0', f'{lines-600}.0')
        self._log.config(state='disabled')

    def _clear_log(self):
        self._log.config(state='normal')
        self._log.delete('1.0', 'end')
        self._log.config(state='disabled')

    # ── 主轮询（50ms刷新）────────────────────────────────────────────────────
    def _poll(self):
        # 处理日志队列
        try:
            while True:
                self._append_log(self._log_q.get_nowait())
        except queue.Empty:
            pass

        # 处理目标数据
        try:
            while True:
                msg = self._data_q.get_nowait()
                kind = msg[0]
                if kind == 'bytes':
                    self._bytes_rx += msg[1]
                elif kind == 'bsd':
                    _, fn, tgts = msg
                    self._frame_n   = fn
                    self._all_frames += 1
                    self._targets   = tgts if tgts else []
                    self._fps_cnt  += 1
                elif kind in ('fmcw', 'other'):
                    self._all_frames += 1
        except queue.Empty:
            pass

        # FPS计算
        now = time.monotonic()
        dt  = now - self._fps_t
        if dt >= 1.0:
            self._fps   = self._fps_cnt / dt
            self._fps_cnt = 0
            self._fps_t  = now

        # RX字节格式化
        rx = self._bytes_rx
        rx_str = f'{rx}B' if rx < 1024 else (f'{rx//1024}KB' if rx < 1048576 else f'{rx//1048576}MB')

        # 更新UI
        conn = self._reader.connected
        status_color = '#00ff88' if conn else '#ff4444'
        status_text  = f'● {PORT} @ {BAUD}' if conn else f'✗ {PORT} 断开'
        self._lbl_status.config(text=status_text, fg=status_color)
        self._lbl_fps.config(
            text=f'BSD: {self._fps:.1f}fps  All: {self._all_frames}  RX: {rx_str}')
        self._lbl_targets.config(
            text=f'Targets: {len(self._targets)}',
            fg='#ff4444' if self._targets else '#ffcc00')

        # 重绘雷达
        self._draw_radar()
        self._update_zones(self._targets)
        self._update_tree(self._targets)

        self.after(33, self._poll)

    def _on_close(self):
        self._stop.set()
        self.destroy()


if __name__ == '__main__':
    app = BsdGui()
    app.mainloop()
