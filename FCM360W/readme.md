# FCM360W + ADS1115 + BLE 开发计划

## 1. 项目目标

使用 FCM360X 开发板上的 FCM360W 模块作为主控，运行 QuecPython 固件，通过 I2C 接入两片 ADS1115 外部 ADC，采集最多 8 路模拟量，并通过 BLE 将采样数据发送到手机或上位机。

当前开发方式：

- 固件环境：QuecPython v1.12，Thonny 已可连接 REPL。
- 脚本开发：使用 Thonny 上传和运行 Python 脚本。
- 数据采集：两片 ADS1115 通过 I2C 总线读取。
- 数据传输：FCM360W 作为 BLE GATT Server，通过 Notify 上报采样结果。

## 2. 当前硬件依据

本项目使用的开发板文档是：

```text
D:\code\quactel\FCM360W\FCM360X系列开发板产品规格及用户指导.pdf
```

不是 `FCM360W-TE-B_User_Guide` 那块开发板。

FCM360X EVB 关键引脚：

### J1

| Pin | 定义 | 计划用途 |
| --- | --- | --- |
| 1 | VCC | 3.3 V 供电输入，至少 0.6 A |
| 2 | MAIN_RXD | 主串口接收 |
| 3 | MAIN_TXD | 主串口发送 |
| 4 | GND | 地 |
| 5 | CEN | 模块使能 |
| 10 | GPIO14 | 可作内部 ADC0，备用 |
| 11 | GPIO15 | 可作内部 ADC1，备用 |
| 12 | GPIO20 | 可作内部 ADC2，备用 |

### J2

| Pin | 定义 | 计划用途 |
| --- | --- | --- |
| 4 | RXD2 | UART2 RX |
| 5 | TXD2 | UART2 TX |
| 8 | GPIO3 | I2C_SDA |
| 9 | GPIO2 | I2C_SCL |
| 10 | RESET | 硬件复位 |
| 11 | BOOT | 进入安全模式，不用悬空 |
| 12 | GND | 地 |

## 3. ADC 方案选择

FCM360W 内部有 3 路 ADC：

```text
GPIO20 -> ADC2
GPIO15 -> ADC1 / BOOTMODE1
GPIO14 -> ADC0 / BOOTMODE0
```

但本项目计划接入两片 ADS1115，因此推荐把 ADS1115 作为主要 ADC 方案：

- 两片 ADS1115 共用一组 I2C。
- 每片 4 路单端输入，总共 8 路。
- 避免占用 GPIO14/GPIO15，降低 BOOTMODE 复用引脚对启动阶段的风险。
- FCM360W 内部 ADC 可保留为备用或板载电压检测。

## 4. ADS1115 接线计划

两片 ADS1115 共用 I2C：

```text
FCM360X EVB J2 Pin 9 GPIO2  -> ADS1115 SCL
FCM360X EVB J2 Pin 8 GPIO3  -> ADS1115 SDA
FCM360X EVB GND             -> 两片 ADS1115 GND
FCM360X EVB 3.3V            -> 两片 ADS1115 VDD
```

I2C 地址配置：

| ADS1115 | ADDR 接法 | I2C 地址 |
| --- | --- | --- |
| 第 1 片 | ADDR -> GND | `0x48` |
| 第 2 片 | ADDR -> VDD | `0x49` |

ADS1115 还支持：

```text
ADDR -> SDA  地址 0x4A
ADDR -> SCL  地址 0x4B
```

注意事项：

- ADS1115 建议使用 3.3 V 供电，避免 I2C 上拉到 5 V 损坏 FCM360W。
- SDA/SCL 需要上拉到 3.3 V，常用 4.7 kΩ。
- 如果 ADS1115 模块板已自带上拉电阻，先不要额外并太多上拉。
- ADS1115 模拟输入不能超过芯片供电范围；3.3 V 供电时，AIN 输入不应超过 3.3 V。
- 测更高电压必须先做分压和保护。

## 5. ADS1115 数据读取原理

FCM360W 通过 I2C 操作 ADS1115 寄存器。

主要寄存器：

| 地址 | 名称 | 作用 |
| --- | --- | --- |
| `0x00` | Conversion Register | 读取 16 bit 转换结果 |
| `0x01` | Config Register | 配置通道、量程、采样率、单次/连续模式 |
| `0x02` | Lo_thresh Register | 比较器低阈值，当前可不用 |
| `0x03` | Hi_thresh Register | 比较器高阈值，当前可不用 |

单次采样流程：

1. 写 `Config Register`，选择 ADS1115 地址、通道、量程和采样率。
2. 等待转换完成。
3. 读取 `Conversion Register` 的 2 字节结果。
4. 将 16 bit 有符号原始值换算成电压。
5. 打包为文本或 JSON，通过 BLE Notify 上报。

量程换算示例：

```text
±4.096 V: voltage = raw * 4.096 / 32768
±2.048 V: voltage = raw * 2.048 / 32768
```

## 6. BLE 通信计划

FCM360W 作为 BLE GATT Server。

计划参数：

```text
广播名: FCM360W_ADC_BLE
Service UUID: 0xFFF0
Characteristic UUID: 0xFFF1
特征能力: Read / Write / Write No Response / Notify
```

手机或上位机连接后：

- 打开 `0xFFF1` 的 Notify。
- FCM360W 周期上报 ADS1115 采样数据。
- 手机可向 `0xFFF1` 写命令控制采样。

建议命令：

| 命令 | 作用 |
| --- | --- |
| `READ` | 立即读取全部 ADS1115 通道并上报一次 |
| `START` | 开始周期上报 |
| `STOP` | 停止周期上报 |
| `PERIOD=1000` | 设置上报周期，单位 ms |
| `GAIN=4096` | 设置 ADS1115 满量程为 ±4.096 V |

建议上报格式，先用文本，方便 nRF Connect 调试：

```text
ads0.a0=1234mV,ads0.a1=1200mV,ads0.a2=0mV,ads0.a3=3300mV,ads1.a0=...
```

后续如果接入 App 或上位机，再改为 JSON 或二进制帧。

## 7. 运算能力评估

FCM360W 只负责 I2C 配置、读取 ADS1115 结果、简单换算和 BLE 上报，运算负载很低。

两片 ADS1115 共 8 路，假设每路 10 Hz：

```text
8 路 * 10 Hz = 80 次/秒
```

这个量级对 FCM360W 足够。实际瓶颈主要是：

- ADS1115 最大采样率 860 SPS。
- I2C 总线速度 100 kHz 或 400 kHz。
- QuecPython 调度延迟。
- BLE Notify 频率和手机接收能力。

建议首版目标：

```text
每路 1~10 Hz，先保证稳定性。
```

## 8. 软件实施步骤

1. 在 Thonny 中确认 QuecPython 环境：

```python
import ble
```

2. 确认 I2C API 可用。需要在实机 REPL 中测试 QuecPython 的 I2C 模块名称和初始化方式。

3. 编写 ADS1115 驱动：

- `ADS1115(address=0x48)`
- `read_channel(channel)`
- `read_all()`
- 支持 `0x48` 和 `0x49` 两片。

4. 在 Thonny 中先做 I2C 扫描，确认能扫到：

```text
0x48
0x49
```

5. 单独测试 ADS1115 读数。

6. 集成到 BLE GATT Server。

7. 使用 nRF Connect 验证：

- 能扫描到 `FCM360W_ADC_BLE`。
- 能连接。
- 能打开 Notify。
- 能收到两片 ADS1115 的采样值。
- 能写入 `READ/START/STOP/PERIOD=...` 命令。

## 9. 当前风险和待确认项

- QuecPython v1.12 在 FCM360W 上的 I2C API 具体名称需要实机确认。
- GPIO2/GPIO3 复用 I2C 来自 FCM360W 硬件设计手册；开发板文档只标为 GPIO，需要通过脚本验证。
- ADS1115 模块若自带 5 V 上拉，不能直接接 FCM360W，必须改成 3.3 V 上拉或加电平转换。
- 如果 BLE 自定义 GATT Server 在当前固件上注册失败，需要更换 QuecPython 固件版本，或改成 FCM360W 作为 BLE Client/串口输出。
- 模拟输入端需要按实际信号范围设计分压、滤波和保护。

## 10. 下一步任务清单

- [ ] 确认 ADS1115 模块供电和 I2C 上拉是否为 3.3 V。
- [ ] 接线：J2 Pin 9 -> SCL，J2 Pin 8 -> SDA，GND 共地，3.3 V 供电。
- [ ] 配置两片 ADS1115 地址为 `0x48` 和 `0x49`。
- [ ] 在 Thonny REPL 中确认 I2C API。
- [ ] 编写并测试 I2C 扫描脚本。
- [ ] 编写 ADS1115 驱动。
- [ ] 集成 BLE Notify 上报。
- [ ] 使用 nRF Connect 做端到端验证。
