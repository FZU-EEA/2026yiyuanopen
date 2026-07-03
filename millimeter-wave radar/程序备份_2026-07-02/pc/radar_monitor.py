#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E54-24LD12D 毫米波雷达 上位机解析脚本 (按官方手册 v1.0 实现)
通过 ESP32-S3 (USB 透传 main.py) 读取并解析雷达数据。

依赖:  pip install pyserial

协议(手册第5章):
  波特率 256000, 8N1, 小端
  帧格式(共30字节): 帧头 AA FF 03 00 | 目标1(8B) 目标2(8B) 目标3(8B) | 帧尾 55 CC
  每个目标 8 字节: x坐标(int16) y坐标(int16) 速度(int16) 像素距离值(uint16)
  x/y/速度编码: 最高位=符号(1正/0负), 低15位=绝对值
    x,y 单位 mm; 速度单位 cm/s(靠近雷达为负); 像素距离值 uint16 单位 mm
  由 x(横向), y(前向/法线) 换算:  距离=sqrt(x²+y²), 角度=atan2(x, y)

用法:
  python radar_monitor.py                 # 自动找口, 解析并打印每个目标
  python radar_monitor.py --port COM8
  python radar_monitor.py --hex           # 只按空闲间隔打印原始hex(不解析)
  python radar_monitor.py --raw           # 连续原始hex
  python radar_monitor.py --log rec.bin   # 同时保存原始字节
  python radar_monitor.py --multi         # 启动时发命令切到"多目标模式"
  python radar_monitor.py --list          # 列出串口
"""
import argparse
import math
import struct
import sys
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("缺少依赖, 请先运行:  pip install pyserial")

HEADER = b"\xaa\xff\x03\x00"
TAIL = b"\x55\xcc"
FRAME_LEN = 30                       # 4 + 24 + 2
CMD_MULTI = bytes.fromhex("FDFCFBFA0200900004030201")   # 进入多目标模式
CMD_SINGLE = bytes.fromhex("FDFCFBFA0200800004030201")  # 进入单目标模式


def dec_signed(raw):
    """手册编码: 最高位1=正, 0=负; 低15位=绝对值。"""
    return (raw - 0x8000) if (raw & 0x8000) else -raw


def parse_target(b8):
    """解析单个目标(8字节)。空目标(全0)返回 None。"""
    x, y, sp, dist_res = struct.unpack("<HHHH", b8)
    if x == 0 and y == 0 and sp == 0:
        return None
    X = dec_signed(x)          # 横向 mm
    Y = dec_signed(y)          # 前向 mm
    V = dec_signed(sp)         # cm/s (负=靠近)
    dist = math.hypot(X, Y) / 1000.0          # m
    ang = math.degrees(math.atan2(X, Y))      # 度, 0=正前方
    return {"x": X, "y": Y, "dist": dist, "ang": ang, "v": V, "res": dist_res}


def fmt_frame(frame_no, targets):
    parts = []
    for i, t in enumerate(targets, 1):
        if t is None:
            parts.append(f"T{i}:  --      ")
        else:
            parts.append(f"T{i}: {t['dist']:4.2f}m {t['ang']:+5.1f}° {t['v']:+4d}cm/s")
    return f"[{frame_no:05d}] " + "  |  ".join(parts)


def list_all_ports():
    ports = list(list_ports.comports())
    if not ports:
        print("(未发现任何串口)")
    for p in ports:
        print(f"  {p.device:8s}  {p.description}")


def pick_port(preferred=None):
    if preferred:
        return preferred
    ports = list(list_ports.comports())
    if not ports:
        sys.exit("未发现串口, 请检查 ESP32 是否插好, 或用 --port 指定")
    keys = ("esp32", "jtag", "usb serial", "ch34", "cp210", "silicon", "usb-serial")
    for p in ports:
        if any(k in (p.description or "").lower() for k in keys):
            return p.device
    return ports[0].device


def hexdump(b):
    return " ".join(f"{x:02X}" for x in b)


def main():
    ap = argparse.ArgumentParser(description="E54-24LD12D 雷达解析")
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=256000)
    ap.add_argument("--hex", action="store_true", help="按空闲间隔打印原始hex(不解析)")
    ap.add_argument("--raw", action="store_true", help="连续原始hex")
    ap.add_argument("--gap", type=float, default=0.02, help="hex模式分帧空闲阈值(秒)")
    ap.add_argument("--log", help="保存原始字节到文件")
    ap.add_argument("--multi", action="store_true", help="启动时切到多目标模式")
    ap.add_argument("--single", action="store_true", help="启动时切到单目标模式")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if args.list:
        list_all_ports()
        return

    port = pick_port(args.port)
    print(f"[i] 打开 {port} @ {args.baud}")
    try:
        ser = serial.Serial(port, args.baud, timeout=0)
    except serial.SerialException as e:
        sys.exit(f"打开串口失败: {e}")
    time.sleep(0.2)

    if args.multi:
        ser.write(CMD_MULTI); print("[>] 已发送: 进入多目标模式")
    if args.single:
        ser.write(CMD_SINGLE); print("[>] 已发送: 进入单目标模式")

    logf = open(args.log, "wb") if args.log else None
    buf = bytearray()
    last = time.perf_counter()
    frame_no = 0
    got_any = False
    print("[i] 开始接收, Ctrl+C 退出\n")
    try:
        while True:
            chunk = ser.read(8192)
            now = time.perf_counter()
            if chunk:
                if logf:
                    logf.write(chunk)
                if args.raw:
                    sys.stdout.write(hexdump(chunk) + " "); sys.stdout.flush()
                    continue
                buf += chunk
                last = now
            elif args.raw:
                time.sleep(0.001); continue

            if args.hex:
                if buf and (now - last) > args.gap:
                    frame_no += 1
                    print(f"[{frame_no:05d}] len={len(buf):3d}  {hexdump(buf)}")
                    buf.clear()
                if not chunk:
                    time.sleep(0.001)
                continue

            # --- 解析模式(默认): 按帧头/帧尾同步 ---
            while True:
                i = buf.find(HEADER)
                if i < 0:
                    if len(buf) > 8192:
                        del buf[:-4]          # 丢弃噪声, 只留可能的半个帧头
                    break
                if len(buf) < i + FRAME_LEN:
                    if i:
                        del buf[:i]           # 对齐到帧头
                    break
                frame = bytes(buf[i:i + FRAME_LEN])
                if frame[-2:] == TAIL:
                    frame_no += 1
                    got_any = True
                    targets = [parse_target(frame[4 + k * 8:12 + k * 8]) for k in range(3)]
                    print(fmt_frame(frame_no, targets))
                    del buf[:i + FRAME_LEN]
                else:
                    del buf[:i + 1]           # 假帧头, 跳过继续找
            if not chunk:
                time.sleep(0.001)
    except KeyboardInterrupt:
        if not got_any:
            print("\n[!] 没解析到任何有效帧(未见 AA FF 03 00 ... 55 CC)。")
            print("    多半是接线接到了错误引脚(DEBUG/DP/DM), 或没共地/接触不良。")
        print("\n[i] 退出")
    finally:
        ser.close()
        if logf:
            logf.close(); print(f"[i] 原始数据已存 {args.log}")


if __name__ == "__main__":
    main()
