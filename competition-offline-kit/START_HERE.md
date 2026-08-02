# 从零开始：离线比赛电脑准备

## 1. 检查离线资产

打开 `ASSET_MANIFEST.md`，确认固件、驱动、烧录工具和 Thonny 均已放入 `offline-assets/`。当前仓库只自带 `tools/Thonny-4.1.7.zip`，MicroPython 固件、ST-LINK 驱动、CP210x 驱动、Quectel USB 驱动和 STM32CubeProgrammer 需要赛前补齐。

## 2. 安装驱动和工具

1. 安装 ST-LINK 驱动，用于 NUCLEO-F413ZH 固件烧录和 REPL 串口。
2. 安装 CP210x 驱动，用于 UniKnect 扩展板 USB-TTL 调试口。
3. 如需要测试 4G 模组串口，安装 Quectel USB 驱动。
4. 解压并运行 Thonny 4.1.7。
5. 使用 STM32CubeProgrammer 将官方 MicroPython 固件烧录到 NUCLEO-F413ZH。

## 3. 上传选手模板

在 Thonny 选择 MicroPython(generic)，连接 NUCLEO 的 ST-LINK 虚拟串口。上传：

- `starter/config.py`
- `starter/main.py`
- `starter/lib/` 整个目录

如运行裁判程序，将 `judge/main.py` 上传为根目录 `main.py`，并保留同一份 `config.py` 和 `lib/`。

## 4. 先校准五向按键

运行 `examples/00_nav_calibration.py`，分别按上、下、左、右、确认，记录 `raw_u16` 值并回填 `config.py` 的 `NAV_THRESHOLDS`。未校准时按键事件可能识别错误。

## 5. 杜邦线安全规则

- GPIO 回环只允许 3.3V 逻辑电平。
- ADC 测试只允许接 GND 或 3.3V，禁止接 5V。
- RS232 必须通过 RS232 电平转换模块，禁止直接接 STM32 GPIO。
- RS485 必须通过 RS485 收发器，并正确接 A/B/GND。
- 不软件控制 PWRKEY、BOOT、RESET 和任何物理拨码开关。

