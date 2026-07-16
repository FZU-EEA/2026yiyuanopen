# ESP32-S3 外接 LED 开关控制

本程序控制一只外接普通 LED，不使用板载 LED。不同 ESP32-S3-N16R8 开发板
的板载 LED 可能是 GPIO2 普通 LED，也可能是 GPIO48 RGB LED，不能统一接线。

## 控制逻辑

- 板载 3V3 短暂接通 GPIO5：LED 点亮并保持。
- 板载 3V3 短暂接通 GPIO6：LED 熄灭并保持。
- GPIO5、GPIO6 同时为高电平：忽略输入，全部恢复低电平后重新启用。
- 上电默认关闭 LED。

GPIO5、GPIO6 已启用内部下拉。长线或正式安装时，建议各增加一个 10kΩ
下拉电阻到 GND。

## 接线

```text
ESP32-S3 GPIO4 ---- 220-330Ω电阻 ---- LED正极（长脚）
LED负极（短脚） ---------------------- GND

ESP32-S3 3V3 ----临时短接------------ GPIO5（开灯）
ESP32-S3 3V3 ----临时短接------------ GPIO6（关灯）

充电宝5V -------- USB-C ------------- ESP32-S3开发板
```

LED 必须串联限流电阻，不得直接跨接 GPIO4 与 GND，也不得向 GPIO 输入 5V。

## Thonny

ESP32-S3 已安装 MicroPython 后，只需把本目录的 `main.py` 保存到设备根目录，
覆盖其他项目的 `main.py`，然后按 `Ctrl+D` 或 `RST` 重启。
