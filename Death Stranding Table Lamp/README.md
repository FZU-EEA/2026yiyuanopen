# Death Stranding Table Lamp — 死亡搁浅风格智能台灯

XIAO ESP32-C6 + 5 条 × 16 颗 WS2812（D0~D4）的桌面氛围灯。

| 文件 | 内容 |
|------|------|
| `PROTOCOL.md` | 双通道控制协议：**BLE GATT**（配网 + 控制）与 **MQTT**（远程控制），共用同一套 JSON 命令/状态 payload |
| `code/` | MicroPython 固件（`main.py`）、Arduino 参考（`code.ino`）、部署监视器（`deploy_watch.py`）、救援工具（`lamp_rescue.py`）、MQTT 测试（`mqtt_test.py`）；详见 `code/README.md` 与 `code/STATUS.md` |

独立硬件项目，不属于 A7Z / 网关子系统（MQTT 可接任意 broker）。
