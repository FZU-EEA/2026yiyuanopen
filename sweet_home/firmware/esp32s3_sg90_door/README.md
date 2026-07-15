# ESP32-S3-N16R8 + SG90 MicroPython 固件

本固件假设使用常见 ESP32-S3 DevKit，并且板上引出了 GPIO4、GPIO5、GPIO6。
`ESP32-S3-N16R8` 说明芯片带 16MB Flash 和 8MB PSRAM，但不能唯一确定开发板
引脚布局。接线前必须核对板上丝印。

## 文件

- `main.py`：GPIO、ESP32-S3 PWM 和主循环。
- `door_logic.py`：输入消抖、舵机脉宽换算和开关门状态机。

两个文件都必须保存到设备根目录。MicroPython 上电后会自动执行 `main.py`。

## 引脚与接线

| 功能 | ESP32-S3 引脚 | 连接 |
| --- | --- | --- |
| SG90 PWM | GPIO4 | SG90 橙/黄信号线 |
| 开门输入 | GPIO5 | 板载 3V3 经杜邦线短暂接通 |
| 关门输入 | GPIO6 | 板载 3V3 经杜邦线短暂接通 |
| 公共地 | GND | SG90 GND 与电源 GND |

GPIO5、GPIO6 在代码中启用了内部下拉。短线实验可以不加外部电阻；实际安装或
导线较长时，仍建议每个输入增加一个 10kΩ 下拉电阻到 GND。

```text
ESP32-S3 GPIO4 ---------------- SG90 橙/黄线
ESP32-S3 3V3 ----临时短接----- GPIO5（开门）
ESP32-S3 3V3 ----临时短接----- GPIO6（关门）

充电宝 5V ----+---- USB-C/USB 线 ---- ESP32-S3 开发板
              +---- 独立 5V 支路 ---- SG90 红线

充电宝 GND ---+---------------------- SG90 棕/黑线
              +---------------------- ESP32-S3 GND
```

不得使用 ESP32-S3 的 3V3 引脚给 SG90 供电，也不得向 GPIO4/5/6 输入 5V。
SG90 附近建议在 5V 与 GND 之间并联 470-1000µF 电解电容和 0.1µF 陶瓷电容。
充电宝至少使用稳定 5V/2A，建议 5V/3A，并选择不会因小电流而自动关机的型号。

## 使用 Thonny 烧录

1. 烧录时断开 SG90 和所有 GPIO 杜邦线，只通过电脑 USB 给开发板供电。
2. 在 Thonny 的 `工具 -> 选项 -> 解释器` 中选择 `MicroPython (ESP32)` 和正确
   串口，不要再选择 ESP8266。
3. 安装固件时选择 ESP32-S3。N16R8 带 8MB Octal PSRAM，应选择官方
   `ESP32_GENERIC_S3-SPIRAM_OCT` 变体。当前稳定版文件为
   `ESP32_GENERIC_S3-SPIRAM_OCT-20260406-v1.28.0.bin`，下载页面：
   <https://micropython.org/download/ESP32_GENERIC_S3/>。
4. 勾选擦除 Flash 后安装稳定版固件。带两个 USB 接口的开发板优先使用标有
   `UART` 或 `USB/UART` 的接口进行首次烧录。
5. 出现 `>>>` 后，先上传 `door_logic.py`，再上传 `main.py`，文件名保持不变。
6. 按 `RST` 或在 Thonny 中按 `Ctrl+D` 软重启。

无法自动进入下载模式时，按住 `BOOT`，短按 `RST`，然后松开 `BOOT` 再开始安装。

若旧版 `main.py` 启动时出现 `RuntimeError: PWM is inactive`，请重新上传本目录
中的 `main.py`。当前实现先用零占空比激活 PWM，再设置 SG90 脉宽，规避了
ESP32 MicroPython v1.28 在 PWM 构造器中直接使用 `duty_ns` 的初始化顺序问题。

## 校准

首次运行不要连接门体连杆。先确认方向，再修改 `CLOSED_ANGLE` 和
`OPEN_ANGLE`。程序到位 700ms 后停止 PWM；若机构必须持续保持力，可将
`DETACH_SERVO_AFTER_ARRIVAL` 改为 `False`，同时重新评估舵机温升和供电。
