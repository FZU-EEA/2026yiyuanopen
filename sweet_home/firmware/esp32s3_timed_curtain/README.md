# TB6612 + TT 电机定时窗帘测试

这是无网络、无限位器的本地测试程序。ESP32-S3 通过 TB6612FNG 驱动 TT 直流减速电机，GPIO6 触发打开窗帘，GPIO5 触发关闭窗帘。

## 只需要修改的配置

配置位于 `main.py` 顶部：

```python
MOTOR_PWM_GPIO = 4
MOTOR_IN1_GPIO = 7
MOTOR_IN2_GPIO = 8
MOTOR_STBY_GPIO = 9
FORWARD_TRIGGER_GPIO = 6
REVERSE_TRIGGER_GPIO = 5
FORWARD_RUN_MS = 3000
REVERSE_RUN_MS = 3000
MOTOR_PWM_FREQUENCY_HZ = 20_000
MOTOR_DUTY_U16 = 22500
MOTOR_STOP_MODE = "COAST"
INITIAL_CURTAIN_POSITION = "UNKNOWN"
ENFORCE_OPEN_CLOSE_ALTERNATION = True
```

- GPIO6 有效 LOW -> HIGH：打开窗帘，运行 `FORWARD_RUN_MS`，然后停止。
- GPIO5 有效 LOW -> HIGH：关闭窗帘，运行 `REVERSE_RUN_MS`，然后停止。
- `MOTOR_DUTY_U16` 控制电机速度，范围是 `1..65535`；数值越大，PWM 占空比越高。
- `MOTOR_STOP_MODE = "COAST"`：停止时断开驱动，电机滑行停止。
- `MOTOR_STOP_MODE = "BRAKE"`：停止时短刹车，电机更快停住，但会有制动电流。
- 两次触发之间必须先保持 LOW 至少 40ms。一直保持 HIGH 不会无限重复运行。

`ENFORCE_OPEN_CLOSE_ALTERNATION` 控制是否启用“开完只能关、关完只能开”的位置锁：

- `True`：当前状态机模式。打开完成后只允许关闭；关闭完成后只允许打开。
- `False`：测试模式。一次动作执行完后，可以继续多次触发同方向，方便测试 TT 电机方向、时间和速度。

`INITIAL_CURTAIN_POSITION` 在 `ENFORCE_OPEN_CLOSE_ALTERNATION = True` 时会影响是否允许第一条打开/关闭指令。当前已启用状态机，会拦截重复打开或重复关闭。

## TB6612 接线

以下使用 TB6612 的 A 通道：

| ESP32-S3 | TB6612 | 说明 |
| --- | --- | --- |
| GPIO4 | PWMA | A 通道速度 PWM |
| GPIO7 | AIN1 | A 通道方向输入 1 |
| GPIO8 | AIN2 | A 通道方向输入 2 |
| GPIO9 | STBY | 驱动使能，高电平工作 |
| 3V3 | VCC | TB6612 逻辑电源 |
| GND | GND | 与电机电源负极共地 |

TT 电机和电源：

| TB6612 | 接到哪里 |
| --- | --- |
| A01 / AO1 | TT 电机一端 |
| A02 / AO2 | TT 电机另一端 |
| VM / VMOT | 电机电源正极，按 TT 电机额定电压接，例如 3V、5V、6V |
| GND | 电机电源负极，同时接 ESP32-S3 GND |

触发输入：

```text
ESP32-S3 3V3 ---- 临时短接/按钮 ---- GPIO5  （关闭窗帘）
ESP32-S3 3V3 ---- 临时短接/按钮 ---- GPIO6  （打开窗帘）
```

GPIO5、GPIO6 已启用内部下拉。长线或正式安装时，建议各加一个 10kΩ 外部下拉电阻到 GND。

## TB6612 输出逻辑

默认 `MOTOR_STOP_MODE = "COAST"` 时：

| 状态 | STBY | AIN1 | AIN2 | PWMA |
| --- | ---: | ---: | ---: | ---: |
| 打开 | 1 | 0 | 1 | `MOTOR_DUTY_U16` |
| 关闭 | 1 | 1 | 0 | `MOTOR_DUTY_U16` |
| 停止滑行 | 0 | 0 | 0 | 0 |

如果实际方向反了，优先交换 TT 电机的 A01/A02 两根线；也可以交换 `MOTOR_IN1_GPIO` 和 `MOTOR_IN2_GPIO` 的接线/配置。

## 烧录

只需将本目录的 `main.py` 上传到 ESP32-S3 根目录，命名为 `/main.py`。本版本不需要 `netmqtt.py`、`netprov.py` 或 `umqtt.simple`。

该版本没有位置反馈和限位保护。测试时应先使用较短时间和较低 `MOTOR_DUTY_U16`，确保电机不会持续顶住窗帘机械终点。
