# FCM360W 手套 C 固件（Eswin SDK,最高性能版)

> 状态:2026-06-13 端到端验证通过 — 5 指 + IMU 实时,~28fps 流控有界延迟,0 丢帧。
> 上位机:`bletest/pc_glove_viz.py`(扫描 `glove_L` → 订阅 → 解算/归一化/融合全在 GUI)。

## 目录

| 目录 | 内容 |
| --- | --- |
| `src/` | 固件源:`glove_app.c`(应用全部逻辑)、`main.c`/`Make.defs`/`defconfig`(对 SDK 板目录的修改) |
| `build_scripts/` | `build_glove.sh`(WSL 全量构建)、`make_cpuonly2.sh`(cpu-only 镜像打包,**不含 uboot**)、`find_pc.sh`(崩溃 PC→函数定位) |
| `flash/` | `do_flash.py`(免按键烧录:COM89 软复位 + 重试)、`recover_loop2.py`(救砖循环,配 BOOT 跳线) |
| `images/` | `cpuonly_glove_allinone.bin`(手套固件)、`cpuonly_official_allinone.bin`(QPY 恢复件) |

## 构建 & 烧录(全自动,约 2 分钟)

```bash
# WSL(SDK 解压在 ~/ecr6600,工具链自带;首次需 apt install libc6-i386)
bash build_glove.sh        # 同步 src/ 修改并编译
bash make_cpuonly2.sh      # 打 cpu-only allinone(官方 stub V1.3.5 + 官方分区表,无 uboot)
# Windows
python do_flash.py E:\...\cpuonly_glove_allinone.bin   # 刷手套固件
python do_flash.py E:\...\cpuonly_official_allinone.bin # 一键回 QPY
```

救砖(固件起不来时):J2-11(BOOT)短接 J2-12(GND)→ 拔插 USB → `recover_loop2.py` 自动接住。

## 协议

ar-network-spec §21 原生实现:128-bit UUID(svc `...0001`,input `...0002` notify,
status `...0003`,ctrl `...0004`),membership UUID `...0000` 在 ADV;40 字节二进制帧
(SOF/LEN/CRC8/EOF + 36B raw-IMU payload);**全原始值上报**(ADS raw>>4、aux ADC mV、
IMU raw),归一化/姿态融合/平滑全部在上位机。

## 来之不易的五条军规(踩雷实录,详见 FCM360W_BLE修复报告.md)

1. **uboot/stub/分区表永不进镜像**——SDK 的 uboot V1.3.1 在本板不引导(砖过一次);
   cpu-only 镜像用官方 stub V1.3.5 当下载桩、官方分区表原样重写。
2. **SDK 的 I2C 驱动不可直接用**——关中断死等任何 NACK/卡顿 = 看门狗复位循环。
   `glove_app.c` 内置带超时的寄存器级 I2C(ATCIIC100),保留诊断(状态含 SCL/SDA 线电平)。
3. **BLE 回调里严禁 os_printf**——ble-task 栈余量只有 ~600B,printf 即栈溢出
   (崩在 os_check_regs 栈哨兵)。回调只置标志。
4. **aux ADC 与 BLE 射频共用模拟寄存器**——读 ADC 前快照 `0x203000/0x20307C/0x203080/0x203098`
   四寄存器、读完恢复,否则下一次 GATT 操作即崩;读完还要重申 I2C 引脚复用。
   另:驱动返回**微伏**;单端模式必须 `signal_b = VREF_BUFFER`。
5. **notify 必须流控**——栈的 NOTIFY_TX 事件是"入队即回调",信用制会被骗;
   叠加 25ms 时间地板(40Hz 上限 < 链路实测 55Hz),队列不增长,延迟有界 ≤2 帧。

## 右手版

`glove_app.c` 顶部 `#define GLOVE_HAND 1` → 重新构建即得 `glove_R`。
