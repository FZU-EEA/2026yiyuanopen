"""
MS60-3015 60GHz BSD 雷达模组 MicroPython 驱动
UART 协议解析 - 主动上报模式
接线: 雷达TX -> GPIO18(RX), 雷达RX -> GPIO17(TX)
"""

from machine import UART, Pin
import struct
import time

# UART 初始化
uart = UART(1, baudrate=115200, tx=17, rx=18)

# 协议常量
HEADER = b'\xAA\x55'
CMD_ALARM = b'\x06\xA2'  # 目标报警信息命令
FRAME_LEN = 14  # 完整帧长度: 2(头) + 2(命令) + 2(长度) + 6(数据) + 2(CRC)


def calc_crc(data):
    """计算校验和 - 取所有字节之和的低8位"""
    return sum(data) & 0xFF


def parse_frame(frame):
    """
    解析一帧数据
    返回 (距离m, 角度度) 或 None
    """
    if len(frame) < FRAME_LEN:
        return None

    # 校验帧头
    if frame[0:2] != HEADER:
        return None

    # 校验命令
    if frame[2:4] != CMD_ALARM:
        return None

    # 校验 CRC
    crc_calc = calc_crc(frame[:12])
    if crc_calc != frame[12]:
        return None

    # 解析数据 (小端序)
    distance_raw = struct.unpack('<H', frame[6:8])[0]   # uint16 距离
    angle_raw = struct.unpack('<h', frame[8:10])[0]      # int16 角度

    distance_m = distance_raw * 0.01   # 单位: m
    angle_deg = angle_raw * 0.01       # 单位: 度

    return (distance_m, angle_deg)


def read_frame():
    """
    从 UART 读取并解析一帧数据
    返回 (距离m, 角度度) 或 None
    """
    buf = uart.read()
    if buf is None or len(buf) < FRAME_LEN:
        return None

    # 在缓冲区中查找帧头
    idx = 0
    while idx <= len(buf) - FRAME_LEN:
        if buf[idx] == 0xAA and buf[idx + 1] == 0x55:
            frame = buf[idx:idx + FRAME_LEN]
            result = parse_frame(frame)
            if result:
                return result
        idx += 1

    return None


def run():
    """主循环 - 持续读取雷达数据"""
    print("BSD 雷达启动中...")
    print("等待数据 (雷达TX->GPIO18, 雷达RX->GPIO17)")
    print("-" * 40)

    while True:
        result = read_frame()
        if result:
            dist, angle = result
            if dist > 0:
                # 有目标
                warning = ""
                if dist < 0.5:
                    warning = " !! 极近 !!"
                elif dist < 1.0:
                    warning = " ! 较近 !"

                print("目标: {:.2f}m  角度: {:.1f}°{}".format(dist, angle, warning))
            # dist=0 表示无目标, 不打印
        time.sleep_ms(50)


if __name__ == "__main__":
    run()
