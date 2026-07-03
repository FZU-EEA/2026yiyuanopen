#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E54-24LD12D 多目标轨迹追踪显示 (扇形雷达图 + 稳定ID + 轨迹拖尾)
配合 ESP32 上的 esp32_wroom32_radar_csv.py (main.py) 使用。

依赖:  pip install pyserial matplotlib

数据来源: ESP32 发送  $,x1,y1,v1,x2,y2,v2,x3,y3,v3  (mm, cm/s)

特性:
  - 就近匹配跟踪器: 不依赖雷达的T1/T2/T3槽位(会串号), 电脑端按上一帧位置
    就近关联, 给每个人分配稳定编号(多人交叉不易串)。
  - 轨迹拖尾: 画出每个目标最近 --trail 秒的移动路径。
  - 位置平滑 + 短时保持: 抑制抖动和单帧丢失闪烁。

用法:
  python radar_view.py                       # 自动找口, 115200
  python radar_view.py --port COM8
  python radar_view.py --trail 4 --gate 1.5  # 轨迹4秒, 关联门限1.5m
  python radar_view.py --list

坐标系(手册): 雷达在原点, 正前方 +Y(朝上), 横向 X(右正左负); 扇区 ±60°, 最远 8m。
"""
import argparse
import math
import sys
import threading
import time
from collections import deque

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("缺少依赖:  pip install pyserial")
try:
    import matplotlib
    import matplotlib.pyplot as plt
    import matplotlib.animation as animation
except ImportError:
    sys.exit("缺少依赖:  pip install matplotlib")

# 让中文正常显示(Windows 自带微软雅黑/黑体), 并修正负号
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False

MAX_R = 8.0      # m
FOV = 60.0       # deg (±)
COLORS = ["#e74c3c", "#2ecc71", "#3498db", "#f39c12", "#9b59b6", "#1abc9c"]

# 手册图6-3 挂壁1.5m 实测跟踪范围(角度 -> 最大距离m), 按图估读, 可自行微调
COVERAGE = [(-60, 3.3), (-45, 4.7), (-30, 5.8), (-15, 7.0), (0, 7.6),
            (15, 7.0), (30, 5.8), (45, 4.7), (60, 3.3)]


def coverage_rmax(ang):
    """给定方位角(度), 线性插值出该角度的最大有效距离(m); 超出±60°返回0。"""
    if ang < COVERAGE[0][0] or ang > COVERAGE[-1][0]:
        return 0.0
    for (a0, r0), (a1, r1) in zip(COVERAGE, COVERAGE[1:]):
        if a0 <= ang <= a1:
            return r0 + (r1 - r0) * (ang - a0) / (a1 - a0)
    return 0.0


def in_coverage(x, y):
    """目标(沿走廊x, 离墙y, 米)是否落在有效探测范围内。"""
    if y <= 0:
        return False
    return math.hypot(x, y) <= coverage_rmax(math.degrees(math.atan2(x, y)))

_tracks = {}                 # id -> {x,y,v,t,hist(deque)}
_next_id = [1]
_lock = threading.Lock()
_stop = False
_stat = {"lines": 0, "frames": 0}

# 关联/平滑参数(由命令行填充)
CFG = {"gate": 1.5, "alpha": 0.4, "hold": 0.4, "trail": 4.0}


def pick_port(pref):
    if pref:
        return pref
    ports = list(list_ports.comports())
    if not ports:
        sys.exit("未发现串口, 请用 --port 指定")
    keys = ("ch34", "cp210", "silicon", "usb-serial", "usb serial", "ftdi", "jtag", "esp32")
    for p in ports:
        if any(k in (p.description or "").lower() for k in keys):
            return p.device
    return ports[0].device


def associate(dets, now):
    """就近匹配跟踪: dets=[(x,y,v),...] (米). 在锁内调用。"""
    gate, alpha, hold, trail = CFG["gate"], CFG["alpha"], CFG["hold"], CFG["trail"]
    # 生成 (距离, track_id, det_index) 候选并按距离升序贪心匹配
    pairs = []
    for tid, tr in _tracks.items():
        for di, d in enumerate(dets):
            pairs.append((math.hypot(d[0] - tr["x"], d[1] - tr["y"]), tid, di))
    pairs.sort(key=lambda p: p[0])
    matched_t, matched_d = set(), set()
    for dist, tid, di in pairs:
        if dist > gate:
            break                       # 已排序, 后面只会更大
        if tid in matched_t or di in matched_d:
            continue
        d = dets[di]
        tr = _tracks[tid]
        tr["x"] += alpha * (d[0] - tr["x"])
        tr["y"] += alpha * (d[1] - tr["y"])
        tr["v"] = d[2]
        tr["t"] = now
        tr["hist"].append((tr["x"], tr["y"], now))
        matched_t.add(tid); matched_d.add(di)
    # 未匹配的检测 -> 新建轨迹
    for di, d in enumerate(dets):
        if di in matched_d:
            continue
        tid = _next_id[0]; _next_id[0] += 1
        _tracks[tid] = {"x": d[0], "y": d[1], "v": d[2], "t": now,
                        "hist": deque([(d[0], d[1], now)])}
    # 老化 + 裁剪轨迹
    for tid in list(_tracks):
        tr = _tracks[tid]
        if now - tr["t"] > hold:
            del _tracks[tid]; continue
        while tr["hist"] and now - tr["hist"][0][2] > trail:
            tr["hist"].popleft()


def reader(port, baud):
    global _stop
    try:
        ser = serial.Serial(port, baud, timeout=0.2)
    except serial.SerialException as e:
        print(f"打开串口失败: {e}")
        _stop = True
        return
    print(f"[i] 已连接 {port} @ {baud}")
    line = b""
    while not _stop:
        data = ser.read(512)
        if not data:
            continue
        line += data
        while b"\n" in line:
            one, line = line.split(b"\n", 1)
            _stat["lines"] += 1
            s = one.strip().decode("ascii", "ignore")
            if s.startswith("$M,"):               # 米/(m/s), ESP32已换算
                body, k_xy, k_v = s[3:], 1.0, 1.0
            elif s.startswith("$,"):              # 旧格式: 毫米/(cm/s)
                body, k_xy, k_v = s[2:], 0.001, 0.01
            else:
                continue
            parts = [p for p in body.split(",") if p != ""]
            try:
                v = [float(x) for x in parts]
            except ValueError:
                continue
            if len(v) < 9:
                continue
            _stat["frames"] += 1
            dets = []
            for k in range(3):
                x, y, sp = v[k * 3], v[k * 3 + 1], v[k * 3 + 2]
                if x == 0 and y == 0:
                    continue
                dets.append((x * k_xy, y * k_xy, sp * k_v))
            now = time.time()
            with _lock:
                associate(dets, now)
    ser.close()


def draw_static(ax):
    ax.set_aspect("equal")
    lim = MAX_R * math.sin(math.radians(FOV)) + 0.5
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-0.4, MAX_R + 0.4)
    ax.set_facecolor("#0d1b2a")
    for R in range(1, int(MAX_R) + 1):
        th = [math.radians(a) for a in range(-int(FOV), int(FOV) + 1)]
        ax.plot([R * math.sin(t) for t in th], [R * math.cos(t) for t in th],
                color="#274060", lw=0.8, zorder=1)
        ax.text(0, R, f"{R}m", color="#5b7aa8", fontsize=8, ha="center", va="bottom")
    for a in range(-int(FOV), int(FOV) + 1, 20):
        r = math.radians(a)
        ax.plot([0, MAX_R * math.sin(r)], [0, MAX_R * math.cos(r)],
                color="#274060", lw=0.8, zorder=1)
        ax.text(MAX_R * math.sin(r) * 1.04, MAX_R * math.cos(r) * 1.04,
                f"{a:+d}°", color="#5b7aa8", fontsize=8, ha="center")
    # 手册图6-3 实测有效探测范围(多边形): 填充+描边
    cxs, cys = [0.0], [0.0]
    for a, r in COVERAGE:
        rad = math.radians(a)
        cxs.append(r * math.sin(rad)); cys.append(r * math.cos(rad))
    cxs.append(0.0); cys.append(0.0)
    ax.fill(cxs, cys, color="#2f81f7", alpha=0.12, zorder=1)
    ax.plot(cxs, cys, color="#2f81f7", lw=1.6, alpha=0.8, zorder=3)
    ax.text(0, COVERAGE[4][1] + 0.15, "有效探测范围(手册图6-3)",
            color="#5aa0ef", fontsize=8, ha="center")

    # 墙面(传感器所在, y=0) 与 传感器(原点=走廊一侧中点)
    ax.plot([-lim, lim], [0, 0], color="#8899aa", lw=3, zorder=2)
    ax.text(-lim * 0.98, 0.12, "墙 (传感器所在平面)", color="#8899aa", fontsize=8, ha="left")
    ax.plot(0, 0, marker="^", color="#f1c40f", markersize=12, zorder=8)
    ax.text(0, -0.3, "传感器(原点)", color="#f1c40f", ha="center", fontsize=9)
    ax.set_xlabel("沿走廊 X (m)   ←左   ·   右→", color="#7fb0e0")
    ax.set_ylabel("离墙 Y (m)", color="#7fb0e0")
    ax.set_title("走廊人员位置 (传感器=一侧中点=原点)", color="white")
    ax.tick_params(colors="#5b7aa8")
    for sp in ax.spines.values():
        sp.set_color("#274060")


def main():
    ap = argparse.ArgumentParser(description="E54-24LD12D 多目标轨迹追踪")
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=115200,
                    help="经典ESP32(MicroPython)=115200; ESP32-S3原生USB随意")
    ap.add_argument("--gate", type=float, default=1.5, help="就近匹配门限(米), 默认1.5")
    ap.add_argument("--smooth", type=float, default=0.4, help="位置平滑系数0~1, 默认0.4")
    ap.add_argument("--hold", type=float, default=0.4, help="目标保持秒数, 默认0.4")
    ap.add_argument("--trail", type=float, default=4.0, help="轨迹拖尾秒数, 默认4")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if args.list:
        for p in list_ports.comports():
            print(f"  {p.device:8s}  {p.description}")
        return

    CFG.update(gate=args.gate, alpha=max(0.05, min(1.0, args.smooth)),
               hold=args.hold, trail=args.trail)

    port = pick_port(args.port)
    threading.Thread(target=reader, args=(port, args.baud), daemon=True).start()

    fig, ax = plt.subplots(figsize=(7, 6))
    fig.patch.set_facecolor("#0d1b2a")
    draw_static(ax)
    dots = ax.scatter([], [], s=180, zorder=7, edgecolors="white", linewidths=1.2)
    info = ax.text(0.02, 0.98, "", transform=ax.transAxes, color="#7fd1ae",
                   fontsize=9, va="top", family="monospace")
    dyn = []          # 每帧重绘的轨迹线+标签

    def update(_frame):
        now = time.time()
        with _lock:
            snap = {tid: {"x": tr["x"], "y": tr["y"], "v": tr["v"], "t": tr["t"],
                          "hist": list(tr["hist"])}
                    for tid, tr in _tracks.items()}
        for art in dyn:
            art.remove()
        dyn.clear()
        pts, cs, ecs = [], [], []
        for tid, tr in snap.items():
            if now - tr["t"] > CFG["hold"]:      # 流中断时的安全过滤
                continue
            col = COLORS[(tid - 1) % len(COLORS)]
            inside = in_coverage(tr["x"], tr["y"])
            if len(tr["hist"]) >= 2:
                xs = [h[0] for h in tr["hist"]]
                ys = [h[1] for h in tr["hist"]]
                ln, = ax.plot(xs, ys, color=col, lw=1.6, alpha=0.7, zorder=5)
                dyn.append(ln)
            pts.append((tr["x"], tr["y"])); cs.append(col)
            ecs.append("white" if inside else "#888888")     # 界外: 灰边
            # 走廊坐标: X=沿走廊(传感器左右±), Y=离墙
            label = f"#{tid} 沿{tr['x']:+.2f} 离{tr['y']:.2f}m v{tr['v']:+.2f}"
            if not inside:
                label += " (界外)"
            dyn.append(ax.text(tr["x"], tr["y"] + 0.18, label,
                               color="white" if inside else "#aaaaaa",
                               fontsize=9, ha="center", zorder=9))
        dots.set_offsets(pts if pts else [(float("nan"), float("nan"))])
        if cs:
            dots.set_color(cs)
            dots.set_edgecolors(ecs)
        info.set_text(f"行:{_stat['lines']}  帧:{_stat['frames']}  目标:{len(pts)}")
        return [dots, info] + dyn

    ani = animation.FuncAnimation(fig, update, interval=50, blit=False,
                                  cache_frame_data=False)
    print("[i] 关闭窗口退出。若一直 目标:0, 检查 main.py/波特率/接线。")
    try:
        plt.show()
    finally:
        del ani            # 保持引用到 show() 结束, 防止动画被回收
        global _stop
        _stop = True


if __name__ == "__main__":
    main()
