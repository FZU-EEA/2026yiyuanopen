# 复杂题目 HTML 生成验收说明

## 产物

- `easy_api_main_builder_configured.html`：保存了本题 101 个积木的可恢复配置。
- `main.py`：由上述 HTML 下载生成，大小 4988 字节。
- `browser_action_log.json`：547 次浏览器点击、输入和拖放操作记录。
- `configured_builder.png`：最终积木工作区截图。
- `configured_restore_verification.json`：重新打开配置 HTML 后的恢复校验结果。
- `board_smoke.log`：烧录及板上冒烟测试日志。

`main.py` SHA-256：

```text
2580acd485c003736571fac84ce82f2084b3cbe97ec8bc5e94f3f8b5a1254bc6
```

恢复配置后，HTML 预览代码与下载的 `main.py` 完全一致。板上文件的字节数和 SHA-256 也与该文件一致。

## 已实现行为

- 每 500 ms 读取光敏、温度和湿度，同页显示到 LCD，并发送到 UART2 和 BLE。
- 光敏值首次超过 50% 时播报“光线暗”，恢复到 50% 以下后允许再次触发。
- USER 键记录光敏值；累计 10 次后升序排列、写入 SD 卡并清零计数。
- CENTER 键读取排序结果，发送到 UART2、BLE，并在 LCD 临时显示 10 秒。
- LEFT/RIGHT 键删除旧录音并录制 10 秒到同一 SD 文件；录音期间显示“正在录音”。
- UP/DOWN 键播放录音；播放时显示“播放录音”。录音期间禁止重复录音和播放。
- UART2 或 BLE 收到文本时，在 LCD 临时显示 10 秒；临时消息显示期间暂停传感器页面覆盖。

## 验证结果

- 主机测试：24 项通过，所有 Python 文件语法检查通过。
- 板上测试：BLE 服务启动、传感器轮询、SD 读写/删除、同名覆盖录音和播放均通过。
- COM43 实测持续收到 `Light / T / H` 单行数据；COM17 已释放，板上程序保持运行。

物理按键各分支、LCD 最终视觉效果以及 BLE 对端实际接收仍需验收者在板旁操作确认。
