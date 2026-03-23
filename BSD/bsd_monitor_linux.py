#!/usr/bin/env python3
"""
BSD Radar Monitor -- Linux (Fedora) 上位机
命令行手动指定串口，curses TUI 实时显示

用法:
    python3 bsd_monitor_linux.py /dev/ttyACM0
    python3 bsd_monitor_linux.py /dev/ttyUSB0 115200

Fedora 依赖安装:
    sudo dnf install python3-pyserial     # 或: pip3 install pyserial
    sudo usermod -a -G dialout $USER      # 串口访问权限（需重新登录生效）
    # ESP32S3 USB 通常出现为 /dev/ttyACM0

协议:  BSD:{count};r,a,v,id;...   每 150ms 一行
"""

import sys
import time
import threading
import curses
import serial

BAUD_DEFAULT = 115200
RECONNECT_S  = 2.0
ZONE_L_MAX   = -13    # 左盲区/正后方 分界角
ZONE_R_MIN   = +13    # 正后方/右盲区 分界角


def _threat(r):
    return 2 if r < 8 else (1 if r < 20 else 0)


def _zone(a):
    return 'L' if a < ZONE_L_MAX else ('R' if a > ZONE_R_MIN else 'C')


# -- 共享状态 ------------------------------------------------------------------
class State:
    def __init__(self):
        self._lk       = threading.Lock()
        self.targets   = []
        self.frame     = 0
        self.fps       = 0.0
        self.connected = False
        self.error     = ""
        self._fn       = 0
        self._ft       = time.monotonic()

    def push(self, targets):
        now = time.monotonic()
        with self._lk:
            self.targets  = targets
            self.frame   += 1
            self._fn     += 1
            dt = now - self._ft
            if dt >= 1.0:
                self.fps  = self._fn / dt
                self._fn  = 0
                self._ft  = now

    def set_conn(self, ok, err=""):
        with self._lk:
            self.connected = ok
            self.error     = err

    def snap(self):
        with self._lk:
            return (list(self.targets), self.frame,
                    round(self.fps, 1), self.connected, self.error)


# -- BSD 行解析 ----------------------------------------------------------------
def _parse(line):
    try:
        parts  = line.split(";")
        count  = int(parts[0].split(":")[1])
        result = []
        for p in parts[1: count + 1]:
            f = p.split(",")
            if len(f) == 4:
                result.append((int(f[0]), int(f[1]), int(f[2]), int(f[3])))
        return result
    except Exception:
        return None


# -- 串口读取线程 --------------------------------------------------------------
def reader(port, baud, state, stop):
    while not stop.is_set():
        try:
            with serial.Serial(port, baud, timeout=0.2) as ser:
                state.set_conn(True)
                while not stop.is_set():
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line.startswith("BSD:"):
                        t = _parse(line)
                        if t is not None:
                            state.push(t)
        except serial.SerialException as e:
            state.set_conn(False, str(e))
            stop.wait(RECONNECT_S)
        except Exception as e:
            state.set_conn(False, str(e))
            stop.wait(RECONNECT_S)


# -- curses 界面 ---------------------------------------------------------------
def ui(stdscr, state, port, baud):
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN,  -1)
    curses.init_pair(2, curses.COLOR_RED,    -1)
    curses.init_pair(3, curses.COLOR_CYAN,   -1)
    curses.init_pair(4, curses.COLOR_YELLOW, -1)
    curses.init_pair(5, curses.COLOR_WHITE,  curses.COLOR_GREEN)   # zone safe
    curses.init_pair(6, curses.COLOR_BLACK,  curses.COLOR_YELLOW)  # zone warn
    curses.init_pair(7, curses.COLOR_WHITE,  curses.COLOR_RED)     # zone danger

    GRN  = curses.color_pair(1)
    RED  = curses.color_pair(2)
    CYN  = curses.color_pair(3)
    YLW  = curses.color_pair(4)
    Z_OK = curses.color_pair(5)
    Z_WN = curses.color_pair(6)
    Z_DN = curses.color_pair(7)
    BLD  = curses.A_BOLD
    DIM  = curses.A_DIM

    thr_clr = [GRN, YLW | BLD, RED | BLD]
    thr_lbl = ["OK    ", "WARN  ", "DANGER"]
    zone_cl = [Z_OK, Z_WN, Z_DN]

    while True:
        k = stdscr.getch()
        if k in (ord('q'), ord('Q'), 27):
            break

        targets, frame, fps, connected, error = state.snap()
        h, w = stdscr.getmaxyx()
        W = min(w, 74)
        stdscr.erase()
        row = 0

        # -- 标题 -------------------------------------------------------------
        title = " BSD Radar Monitor  |  {} @ {} baud ".format(port, baud)
        try:
            stdscr.addstr(row, 0, title.center(W, "-"), CYN | BLD)
        except curses.error:
            pass
        row += 1

        # -- 状态行 -----------------------------------------------------------
        ok_s = "CONNECTED    " if connected else "DISCONNECTED "
        ok_c = GRN if connected else RED
        try:
            stdscr.addstr(row, 1, "Status: ")
            stdscr.addstr(ok_s, ok_c | BLD)
            stdscr.addstr(
                "  Frames: {:6d}  FPS: {:5.1f}  Targets: {}".format(
                    frame, fps, len(targets)), YLW)
        except curses.error:
            pass
        row += 1

        # -- 分隔线 -----------------------------------------------------------
        try:
            stdscr.addstr(row, 0, "-" * W, DIM)
        except curses.error:
            pass
        row += 1

        # -- 目标表 -----------------------------------------------------------
        hdr = "  {:>3}  {:>6}  {:>6}  {:>9}  {:>4}  Threat".format(
            "ID", "Range", "Angle", "Vel m/s", "Zone")
        try:
            stdscr.addstr(row, 0, hdr, YLW | BLD)
        except curses.error:
            pass
        row += 1
        try:
            stdscr.addstr(row, 0, "  " + "-" * (len(hdr) - 2), DIM)
        except curses.error:
            pass
        row += 1

        if targets:
            for (r, a, v, tid) in sorted(targets, key=lambda x: x[0]):
                if row >= h - 6:
                    break
                thr = _threat(r)
                z   = _zone(a)
                tc  = thr_clr[thr]
                try:
                    stdscr.addstr(row, 0,
                        "  {:>3}  {:>5} m  {:>+5}  {:>+9}  {:>4}  ".format(
                            tid, r, a, v, z), tc)
                    stdscr.addstr(thr_lbl[thr], tc | BLD)
                except curses.error:
                    pass
                row += 1
        else:
            try:
                stdscr.addstr(row, 2, "(no targets detected)", DIM)
            except curses.error:
                pass
            row += 1

        # -- 区域面板 ---------------------------------------------------------
        zones = {'L': None, 'C': None, 'R': None}
        for (r, a, v, tid) in targets:
            z = _zone(a)
            if zones[z] is None or r < zones[z][0]:
                zones[z] = (r, a, v, tid)

        zone_row = max(row + 1, h - 5)
        try:
            stdscr.addstr(zone_row - 1, 0, "-" * W, DIM)
        except curses.error:
            pass
        try:
            stdscr.addstr(zone_row, 1, "Zone Status:", YLW | BLD)
        except curses.error:
            pass
        zone_row += 1

        col = 2
        for lbl, zk in [("LEFT", 'L'), ("CENTER", 'C'), ("RIGHT", 'R')]:
            tgt = zones[zk]
            if tgt is not None:
                thr  = _threat(tgt[0])
                zc   = zone_cl[thr]
                cell = " {}: {:>3}m {:+4}deg ".format(lbl, tgt[0], tgt[1])
            else:
                zc   = Z_OK
                cell = " {}: CLEAR       ".format(lbl)
            try:
                stdscr.addstr(zone_row, col, cell, zc | BLD)
                col += len(cell) + 2
            except curses.error:
                pass

        # -- 错误 & 底栏 ------------------------------------------------------
        if error and h > 3:
            try:
                stdscr.addstr(h - 2, 1, "ERR: {}".format(error[:W - 6]), RED)
            except curses.error:
                pass
        try:
            stdscr.addstr(h - 1, 0, " [q] Quit", DIM)
        except curses.error:
            pass

        stdscr.refresh()
        time.sleep(0.1)


# -- 入口 ---------------------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    port = sys.argv[1]
    baud = int(sys.argv[2]) if len(sys.argv) > 2 else BAUD_DEFAULT

    state = State()
    stop  = threading.Event()
    t = threading.Thread(target=reader, args=(port, baud, state, stop), daemon=True)
    t.start()

    try:
        curses.wrapper(lambda s: ui(s, state, port, baud))
    finally:
        stop.set()
        t.join(timeout=2)


if __name__ == "__main__":
    main()
