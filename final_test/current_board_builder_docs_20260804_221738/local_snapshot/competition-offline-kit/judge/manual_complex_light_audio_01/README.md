# 复杂题目验收说明

## 生成来源

本目录的 `main.py` 由 `easy_api_main_builder.html` 的页面操作生成，没有手写或二次修改。浏览器从空白工作区开始，通过点击、下拉选择、输入和拖拽完成 73 个积木，共记录 375 次操作。

- `easy_api_main_builder_configured.html`：包含全部参数和积木状态的可恢复备份。
- `browser_action_log.json`：逐步页面操作记录。
- `configured_builder.png`：生成完成时的整页截图。
- `configured_restore_verification.json`：重新打开配置 HTML 后的恢复验证结果。
- `main.py`：页面“下载 main.py”按钮生成的最终程序。
- `previous_starter_main.py`：烧录前原有入口程序备份。

配置 HTML 重新打开后恢复了 73 个积木，页面预览代码与下载的 `main.py` 字节完全一致。最终文件 SHA-256 为 `F7931DCC745791F7716018FED401B72BF532EE40B2D648E39496477DBACEF53D`。

## 板上状态

最终 `main.py` 和完整 `starter/` 包已通过 COM17 烧录。自动预检结果为 `PASS=4 FAIL=0 SKIP=0`：模块导入、温湿度/加速度传感器、SPI/LCD、存储卡均通过。软复位后确认：

- BLE server 成功初始化，广播名为 `Uniknect_BLE_DEMO`。
- 光敏、温度、湿度持续刷新并保留两位小数。
- COM17 持续输出 `Light:40.93% T:25.23 H:44.26` 形式的数据。
- 每次刷新均执行 UART2 和 BLE 发送，30 秒监听内没有异常。

## 手动验收步骤

1. 观察 LCD：同页显示 Light、Temp、Humi，约每 500 ms 更新。
2. 连接 BLE 设备 `Uniknect_BLE_DEMO`；UART2/USART_B 使用 115200 波特率，对应电脑 COM43。
3. 遮挡光敏，使光敏百分比大于 50，确认扬声器只触发一次“光线暗”；恢复至 50 或以下后可再次触发。
4. 按 USER 键 10 次。程序将采样值升序写入 `SD:light_sorted.txt`，并将计数和内存列表清零。
5. 按 CENTER：排序结果发送到 UART2 和 BLE，并覆盖 LCD 10 秒；到期后自动恢复传感器页面。
6. 按 LEFT 或 RIGHT：非阻塞录音 10 秒到 `SD:light_record.wav`。
7. 按 UP 或 DOWN：非阻塞播放 `SD:light_record.wav`。

当前电脑只枚举到 COM17，未枚举 COM43，因此 UART2 的电脑端接收仍由人工连接 USB 转 TTL 后验收。
