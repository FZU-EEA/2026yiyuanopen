# 无限位器正反转定时测试

这是为 180 度舵机改装的小电机准备的最小本地测试程序，不连接网络，也不使用限位器。

## 只需要修改的配置

配置位于 `main.py` 顶部：

```python
SERVO_GPIO = 4
FORWARD_TRIGGER_GPIO = 5
REVERSE_TRIGGER_GPIO = 6
FORWARD_RUN_MS = 3500
REVERSE_RUN_MS = 3000
STOP_PULSE_US = 1450
FORWARD_SPEED_OFFSET_US = 175
REVERSE_SPEED_OFFSET_US = 175
INITIAL_CURTAIN_POSITION = "UNKNOWN"
```

GPIO5 有效是打开窗帘，GPIO6 有效是关闭窗帘。`FORWARD_RUN_MS`和`REVERSE_RUN_MS`是根据实际情况调好的。
触发前先检查窗帘位置，不要连续两次触发同一个引脚。

`INITIAL_CURTAIN_POSITION` 用于设置程序启动时的窗帘位置：

- `"UNKNOWN"`：不知道实际位置，启动后第一次允许打开或关闭。
- `"OPEN"`：认为窗帘已经打开，第一次只允许关闭。
- `"CLOSED"`：认为窗帘已经关闭，第一次只允许打开。

- GPIO5 每次有效的 LOW → HIGH：正转 `FORWARD_RUN_MS`，然后停止。
- GPIO6 每次有效的 LOW → HIGH：反转 `REVERSE_RUN_MS`，然后停止。
- 空闲时两个触发同时 HIGH：保持停止，不选择任何方向。
- 没有触发、计时结束、时间配置小于等于 0：停止。
- 两次触发之间必须先保持 LOW 至少 40ms。一直保持 HIGH 不会无限重复运行。

停止时保持 50Hz PWM 并发送 `STOP_PULSE_US = 1450` 微秒脉宽。上电、计时结束、
两个触发同时 HIGH 和无效时间配置都会进入这个停止状态。程序启动时创建电机控制器
并立即发送 1450 微秒停止脉宽，然后才初始化 GPIO5、GPIO6 触发输入。

速度以 1450 微秒为中间值计算：

```text
正转脉宽 = 1450 + FORWARD_SPEED_OFFSET_US
反转脉宽 = 1450 - REVERSE_SPEED_OFFSET_US
```



控制器是严格的三状态机：`STOPPED -> FORWARD -> STOPPED` 或
`STOPPED -> REVERSE -> STOPPED`。正转或反转计时没有结束时，GPIO5、GPIO6 的
所有新触发都会被直接丢弃，不换向、不停止、不重新计时，也不会排队等待执行。
动作结束并重新输出 1450 微秒后，触发脚必须先稳定 LOW 至少 40ms，再出现新的
LOW -> HIGH，程序才会接受下一个动作。

一次打开动作完整结束后，窗帘位置状态变为 `OPEN`，此后重复的 GPIO5 打开触发会被
丢弃，只接受 GPIO6 关闭。一次关闭动作完整结束后，状态变为 `CLOSED`，此后重复的
GPIO6 关闭触发会被丢弃，只接受 GPIO5 打开。状态保存在内存中，ESP32 重启后会重新
使用 `INITIAL_CURTAIN_POSITION`；该无限位版本无法自动检测窗帘的真实位置。

## 烧录

只需将本目录的 `main.py` 上传到 ESP32-S3 根目录，不需要 `netmqtt.py`、
`netprov.py` 或 `umqtt.simple`。

该版本没有位置反馈和限位保护。测试时应先使用较短时间，并确保电机不会持续顶住窗帘
的机械终点。
