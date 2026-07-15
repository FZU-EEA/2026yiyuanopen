# ESP32-S3 0.96 寸 OLED 全亮/全灭控制

本程序适用于常见的 SSD1306、128x64、I2C 接口 0.96 寸 OLED。上电后默认全灭；GPIO5 收到 3.3V 高电平脉冲后全屏点亮并保持，GPIO6 收到 3.3V 高电平脉冲后全屏熄灭并保持。

## 接线

OLED 模块：

```text
OLED GND  -> ESP32-S3 GND
OLED VCC  -> ESP32-S3 3V3
OLED SCL  -> ESP32-S3 GPIO9
OLED SDA  -> ESP32-S3 GPIO8
```

触发输入：

```text
ESP32-S3 3V3 ---- 临时短接 ---- GPIO5（全亮）
ESP32-S3 3V3 ---- 临时短接 ---- GPIO6（全灭）
```

GPIO5 和 GPIO6 已启用内部下拉。GPIO5、GPIO6 同时为高时不执行任何命令；两根线都恢复低电平后重新允许触发。确认实物开发板确实引出了 GPIO8、GPIO9，板卡丝印可能使用其他功能名称。

建议 OLED 使用 3.3V 供电。部分模块的 I2C 上拉电阻接在 VCC 上，接 5V 可能把 SDA/SCL 拉到 5V，超出 ESP32-S3 的容许范围。

## Thonny 烧录

1. 在 Thonny 选择 MicroPython（ESP32-S3）解释器并连接开发板。
2. 将本目录的 `main.py` 和 `ssd1306.py` 分别上传到设备根目录。
3. 按 `Ctrl+D` 或按开发板 `RST` 重启。
4. 串口应看到 OLED 地址（通常 `0x3C`）。若提示找不到 `0x3C/0x3D`，检查 VCC、GND、SDA、SCL 和模块控制器型号。

## 注意

- 该驱动针对 SSD1306；若屏幕实际是 SH1106，可能不显示或列偏移。
- 全屏长时间常亮会加速 OLED 老化，测试完成后建议熄灭。
- 本包不依赖联网安装库，`ssd1306.py` 已随包提供。
