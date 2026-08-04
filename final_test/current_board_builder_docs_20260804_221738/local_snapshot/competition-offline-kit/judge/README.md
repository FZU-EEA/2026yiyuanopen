# 裁判程序使用说明

1. 将 `starter/config.py` 按现场接线修改好。
2. 将 `starter/lib/` 上传到 MCU 文件系统根目录的 `lib/`。
3. 将 `judge/main.py` 上传为 MCU 根目录的 `main.py`，或在 Thonny 中直接运行。
4. 按 LCD 和串口提示连接杜邦线、按键或串口模块。
5. 串口报告以 `[TEST][项目][PASS|FAIL|SKIP]` 和 `[SUMMARY]` 为准。

注意：RS232 必须经过 USB-RS232 或 RS232 电平转换模块，禁止直接接 STM32 3.3V GPIO。
RS485 半双工测试需要在 `config.py` 中配置方向控制脚 `RS485_DIRECTION_PIN`。
