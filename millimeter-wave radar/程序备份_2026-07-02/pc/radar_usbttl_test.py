#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E54-24LD12D 模块体检脚本 —— USB转TTL 直连电脑版
用于判断"雷达模块本身是否正常"（把 ESP32 从链路里去掉，直接 电脑<->USB-TTL<->雷达）。

依赖:  pip install pyserial

接线(手册 图4-1, 认准模块丝印字母, 交叉接 TX/RX):
    USB-TTL  5V   ->  雷达 5V      (给足 3.6~5.5V; 用 5V 档, 不要用 3.3V)
    USB-TTL  GND  ->  雷达 GND
    USB-TTL  RXD  ->  雷达 TXD     ★接 TXD, 不是 DEBUG/DP/DM
    USB-TTL  TXD  ->  雷达 RXD
    (DP/DM/DEBUG 三个脚全部不接)

用法:
    python radar_usbttl_test.py                 # 自动找USB-TTL口, 256000, 体检15秒
    python radar_usbttl_test.py --port COM9
    python radar_usbttl_test.py --seconds 20
    python radar_usbttl_test.py --hex           # 顺便看原始hex
    python radar_usbttl_test.py --scan          # 数据异常时: 扫多个波特率找帧头
    python radar_usbttl_test.py --list          # 列出串口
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
FRAME_LEN = 30


def dec_signed(raw):
    return (raw - 0x8000) if (raw & 0x8000) else -raw


def parse_target(b8):
    x, y, sp, dist_res = struct.unpack("<HHHH", b8)
    if x == 0 and y == 0 and sp == 0:
        return None
    X, Y, V = dec_signed(x), dec_signed(y), dec_signed(sp)
    return {"dist": math.hypot(X, Y) / 1000.0,
            "ang": math.degrees(math.atan2(X, Y)), "v": V}


def list_all_ports():
    ports = list(list_ports.comports())
    if not ports:
        print("(未发现任何串口)")
    for p in ports:
        print(f"  {p.device:8s}  {p.description}")


def pick_usbttl_port(preferred=None):
    """优先选 USB-TTL 芯片(CH340/CP210x/FTDI), 避开 ESP32 原生USB。"""
    if preferred:
        return preferred
    ports = list(list_ports.comports())
    if not ports:
        sys.exit("未发现串口, 请插好 USB-TTL, 或用 --port 指定")
    ttl_keys = ("ch34", "cp210", "silicon", "ftdi", "usb-serial", "usb serial", "pl2303", "prolific")
    for p in ports:
        d = (p.description or "").lower()
        if any(k in d for k in ttl_keys) and "jtag" not in d and "esp32" not in d:
            return p.device
    return ports[0].device


def hexdump(b):
    return " ".join(f"{x:02X}" for x in b)


def capture(ser, seconds, show_hex=False):
    """采集并解析, 返回统计。"""
    buf = bytearray()
    t0 = time.perf_counter()
    total = 0
    zeff = 0
    frames = 0
    headers = 0
    while time.perf_counter() - t0 < seconds:
        chunk = ser.read(4096)
        if chunk:
            total += len(chunk)
            zeff += chunk.count(0) + chunk.count(0xFF)
            if show_hex:
                sys.stdout.write(hexdump(chunk) + " "); sys.stdout.flush()
            buf += chunk
            while True:
                i = buf.find(HEADER)
                if i < 0:
                    if len(buf) > 4096:
                        del buf[:-4]
                    break
                headers += 1 if len(buf) >= i + 4 else 0
                if len(buf) < i + FRAME_LEN:
                    del buf[:i]
                    break
                frame = bytes(buf[i:i + FRAME_LEN])
                if frame[-2:] == TAIL:
                    frames += 1
                    if not show_hex:
                        ts = [parse_target(frame[4 + k * 8:12 + k * 8]) for k in range(3)]
                        parts = []
                        for j, t in enumerate(ts, 1):
                            parts.append(f"T{j}:  --      " if t is None
                                         else f"T{j}: {t['dist']:4.2f}m {t['ang']:+5.1f}° {t['v']:+4d}cm/s")
                        print(f"[{frames:05d}] " + "  |  ".join(parts))
                    del buf[:i + FRAME_LEN]
                else:
                    del buf[:i + 1]
        else:
            time.sleep(0.002)
    dt = time.perf_counter() - t0
    return {"total": total, "zeff": zeff, "frames": frames,
            "headers": headers, "bps": total / dt if dt else 0}


def verdict(st):
    print("\n===== 体检结论 =====")
    print(f"收到字节 {st['total']}  (~{st['bps']/1024:.1f} KB/s), "
          f"帧头出现 {st['headers']} 次, 完整有效帧 {st['frames']} 帧")
    if st["total"]:
        print(f"00/FF 占比 {100*st['zeff']//st['total']}%")
    print("-" * 20)
    if st["frames"] > 0:
        print("✅ 模块正常！收到并解析出有效帧, 雷达+接线都没问题。")
        print("   接下来可用 radar_monitor.py 做正式采集/解析。")
    elif st["total"] == 0:
        print("❌ 完全没收到数据。可能原因(按概率):")
        print("   1) 雷达 TXD 没接到 USB-TTL 的 RXD(接错脚/虚接);")
        print("   2) 没供电或没共地;  3) USB-TTL 的 TX/RX 标注方向搞反;")
        print("   4) 极小概率: 模块损坏。先把 TX/RX 对调试一次再下结论。")
    else:
        print("⚠️ 收到了数据, 但没有一个有效帧(未见 AA FF 03 00 ... 55 CC)。")
        print("   模块大概率没坏, 是链路问题:")
        print("   1) 信号线接到了 DEBUG / DP / DM, 而不是数据口 TXD;")
        print("   2) 波特率不对 → 加 --scan 扫一遍;")
        print("   3) 接触不良 / 没共地 / 线太长(00-FF占比很高就是这种).")


def scan_bauds(ser_port):
    print("[i] 波特率扫描中(每个采0.6秒, 请在雷达前走动)...")
    cands = (256000, 115200, 921600, 460800, 230400, 128000, 57600, 9600)
    best = None
    for baud in cands:
        try:
            s = serial.Serial(ser_port, baud, timeout=0)
        except serial.SerialException as e:
            print(f"  {baud}: 打开失败 {e}"); continue
        time.sleep(0.05); s.reset_input_buffer()
        time.sleep(0.6)
        d = s.read(65536)
        s.close()
        z = d.count(0) + d.count(0xFF)
        hpos = d.find(HEADER)
        tag = f"帧头@{hpos}" if hpos >= 0 else "无帧头"
        print(f"  {baud:>7}: {len(d):5d}字节  00/FF={100*z//len(d) if d else 0:3d}%  {tag}")
        if hpos >= 0 and best is None:
            best = baud
    if best:
        print(f"\n>>> 建议使用波特率 {best} (该速率下找到了帧头 AA FF 03 00)")
    else:
        print("\n>>> 所有波特率都没找到帧头 → 不是波特率问题, 重点查接线(TXD脚/共地).")


def main():
    ap = argparse.ArgumentParser(description="E54-24LD12D USB-TTL 模块体检")
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, default=256000)
    ap.add_argument("--seconds", type=float, default=15.0)
    ap.add_argument("--hex", action="store_true", help="打印原始hex")
    ap.add_argument("--scan", action="store_true", help="扫描多个波特率找帧头")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if args.list:
        list_all_ports(); return

    port = pick_usbttl_port(args.port)

    if args.scan:
        scan_bauds(port); return

    print(f"[i] 打开 {port} @ {args.baud} 8N1, 体检 {args.seconds:.0f} 秒")
    print("[i] 请在雷达正前方来回走动...\n")
    try:
        ser = serial.Serial(port, args.baud, bytesize=8, parity="N",
                            stopbits=1, timeout=0)
    except serial.SerialException as e:
        sys.exit(f"打开串口失败: {e}")
    time.sleep(0.2)
    try:
        st = capture(ser, args.seconds, show_hex=args.hex)
    except KeyboardInterrupt:
        st = {"total": 0, "zeff": 0, "frames": 0, "headers": 0, "bps": 0}
        print("\n[i] 已中断")
    finally:
        ser.close()
    verdict(st)


if __name__ == "__main__":
    main()
