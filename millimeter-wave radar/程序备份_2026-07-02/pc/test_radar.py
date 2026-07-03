#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E54-24LD12D 毫米波雷达 上位机测试脚本
通过 ESP32-S3 (USB 透传) 读取雷达 256000bps 串口数据。

依赖:
    pip install pyserial

用法:
    python test_radar.py                      # 自动找端口, 按空闲间隔自动分帧, 打印 hex
    python test_radar.py --port COM5          # 指定端口
    python test_radar.py --raw                # 不分帧, 连续原始 hex
    python test_radar.py --send "53 59 ..."   # 先发一条 hex 命令再持续读取
    python test_radar.py --list               # 只列出可用串口

说明:
    E54-24LD12D 默认 256000bps / 8N1 / 小端 / 10Hz 刷新, 官方逐字节协议见数据手册。
    协议未知时, 本脚本用"字节间空闲间隔"自动切分数据帧(10Hz => 帧间约有 ~100ms 空闲),
    因此即使不知道帧头也能直观看到每一帧的长度和内容, 方便对照手册做解析。
"""
import argparse
import sys
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("缺少依赖, 请先运行:  pip install pyserial")


def list_all_ports():
    ports = list(list_ports.comports())
    if not ports:
        print("(未发现任何串口)")
    for p in ports:
        print(f"  {p.device:8s}  {p.description}")
    return ports


def pick_port(preferred=None):
    if preferred:
        return preferred
    ports = list(list_ports.comports())
    if not ports:
        sys.exit("未发现串口, 请检查 ESP32 是否插好, 或用 --port 指定")
    # 优先匹配 ESP32 原生 USB / 常见 USB-UART 桥
    keys = ("esp32", "jtag", "usb serial", "ch34", "cp210", "silicon", "usb-serial")
    for p in ports:
        desc = (p.description or "").lower()
        if any(k in desc for k in keys):
            return p.device
    return ports[0].device


def hexdump(b):
    return " ".join(f"{x:02X}" for x in b)


def main():
    ap = argparse.ArgumentParser(description="E54-24LD12D 雷达串口测试")
    ap.add_argument("--port", help="串口号, 如 COM5 (不填则自动选择)")
    ap.add_argument("--baud", type=int, default=256000,
                    help="波特率, 默认 256000 (原生 USB-CDC 时该值被忽略)")
    ap.add_argument("--raw", action="store_true", help="不分帧, 连续输出原始字节")
    ap.add_argument("--gap", type=float, default=0.02,
                    help="分帧空闲阈值(秒), 空闲超过该值即认为一帧结束, 默认 0.02")
    ap.add_argument("--send", help='启动时发送的 hex 命令, 如 "53 59 01 02"')
    ap.add_argument("--list", action="store_true", help="只列出可用串口后退出")
    args = ap.parse_args()

    if args.list:
        list_all_ports()
        return

    port = pick_port(args.port)
    print(f"[i] 打开 {port} @ {args.baud}  (原生 USB-CDC 时波特率仅占位)")
    try:
        ser = serial.Serial(port, args.baud, timeout=0)  # timeout=0 => 非阻塞读
    except serial.SerialException as e:
        sys.exit(f"打开串口失败: {e}")
    time.sleep(0.2)

    if args.send:
        try:
            data = bytes(int(x, 16) for x in args.send.split())
        except ValueError:
            sys.exit('--send 格式错误, 应为空格分隔的 hex, 如 "53 59 01 02"')
        ser.write(data)
        print(f"[>] 已发送 {len(data)} 字节: {hexdump(data)}")

    buf = bytearray()
    last = time.perf_counter()
    frame_no = 0
    total = 0
    print("[i] 开始接收, 按 Ctrl+C 退出\n")
    try:
        while True:
            chunk = ser.read(4096)
            now = time.perf_counter()
            if chunk:
                total += len(chunk)
                if args.raw:
                    sys.stdout.write(hexdump(chunk) + " ")
                    sys.stdout.flush()
                else:
                    buf += chunk
                last = now
            else:
                # 空闲: 若缓冲区里已有数据且空闲超阈值, 认为一帧结束
                if not args.raw and buf and (now - last) > args.gap:
                    frame_no += 1
                    print(f"[{frame_no:05d}] len={len(buf):3d}  {hexdump(buf)}")
                    buf.clear()
                time.sleep(0.001)
    except KeyboardInterrupt:
        print(f"\n[i] 退出, 共接收 {total} 字节")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
