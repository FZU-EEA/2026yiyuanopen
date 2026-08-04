# 第二轮 10 道高难综合题

## 执行约束

- 每题从原始 `easy_api_main_builder.html` 的空白工作区开始。
- 只能通过真实点击、输入、下拉选择和拖拽嵌套生成 `main.py`；不得注入积木状态、拼接 Python 源码或修改下载文件。
- 业务串口固定为 UART2 / USART_B（电脑端预期 COM43）；COM17 只用于 REPL 烧录和调试。
- 每题保存浏览器下载的 `main.py`、已配置 HTML、全页截图、操作日志、恢复验证和板测日志。
- 传感器数值保留两位小数；经纬度保留原值。快速轮询处理按键和接收，慢速刷新处理传感器和展示。

## Q01 多传感器环境黑匣子

实时读取光照百分比、温湿度和三轴加速度，同页 LCD 展示并向 UART2、BLE 发汇总。USER 每按一次记录光照，累计 10 次后升序排序并计算最大、最小、平均值，保存到 `SD:q01_env.txt` 后清零。CENTER 读取文件并临时显示 10 秒，同时发送到 UART2/BLE。光照大于 50% 且尚未报警时红灯亮、蜂鸣并非阻塞 TTS；恢复后红灯灭。LEFT/RIGHT 录音 5 秒，UP/DOWN 播放录音。

## Q02 姿态越界安全终端

实时读取 X/Y/Z，分别求绝对值并计算三轴绝对值之和。总值大于 2.50 时启动 D3 的 2 kHz/80% PWM、红灯亮、蜂鸣、TTS，并把告警保存到 SD；回落到 1.20 以下时停止 PWM、红灯灭。LCD、UART2、BLE持续展示三轴和总值。USER 记录 8 次总值，完成后降序排序并保存；CENTER 读取并广播记录。UART2 或 BLE 收到 `RESET` 时清空列表、计数和报警状态，并临时显示 10 秒。

## Q03 温室闭环控制器

实时读取光照、温度、湿度。温度高于 30 度时 D3 PWM 3 kHz/70% 模拟风扇；低于 27 度停止。湿度低于 40% 时绿灯亮并 TTS 提醒；高于 45% 时灭灯并解除提醒。光照大于 70% 时蜂鸣一次。慢速区执行 I2C 扫描和 SPI 发送 `Q03`，将全部结果显示到 LCD 并发 UART2/BLE。USER 累计 10 次温度，计算平均值并写 SD；CENTER 读回广播。UART2/BLE 收到 `STATUS` 时临时显示当前汇总。

## Q04 UART2-BLE 双向网关

快速轮询 UART2 和 BLE 新消息。UART2 收到内容后计算文本长度、判断是否包含 `SAVE`，转发到 BLE、LCD 临时显示 10 秒；包含 `SAVE` 时写入 SD 并绿灯闪烁提示。BLE 收到内容后同样计算长度、转发 UART2、临时显示；包含 `PLAY` 时非阻塞播放 SD 录音，包含 `TTS` 时播报提示。USER 开始/停止录音，CENTER 播放，LEFT 删除保存文件，RIGHT 读取并广播。慢速区展示 LTE/BLE 状态、收发计数、最近消息和 SD 内容。

## Q05 GNSS/LBS 应急定位台

同步轮询 GNSS/LBS，GNSS 无定位时自动使用 LBS。LCD 同页显示来源、完整 Lat/Lon、LTE、光照、温湿度，并向 UART2/BLE发送。USER 保存当前定位摘要到 SD；CENTER 读回并广播。光照大于 60% 时 TTS 播报低能见度且红灯亮，恢复后灭灯。LEFT/RIGHT 录制 5 秒现场音频，UP/DOWN 播放。UART2 或 BLE 收到 `LOC` 时把当前定位临时显示 10 秒并发送两端。

## Q06 SD 音频巡检记录仪

实时展示光照、温湿度和音量。LEFT 开始录音，RIGHT 停止录音，CENTER 非阻塞播放，UP 停止播放，DOWN 播放 TTS。USER 采集一次环境摘要并写入 `SD:q06_env.txt`。UART2/BLE 收到 `READ` 时读回文件并广播；收到 `DELETE` 时删除文件；收到 `VOLUP`/`VOLDOWN` 时设置音量 10/4。快速区持续调用音频更新，所有接收消息临时显示 10 秒，慢速区 UART2/BLE/LCD 展示环境摘要和 SD 内容。

## Q07 总线与 IO 综合诊断台

慢速区读取 GPIO D3、五向键 ADC、I2C 地址并完成 SPI `Q07_BUS` 收发，LCD、UART2、BLE展示结果。UP 启动 D3 的 1 kHz/25% PWM，DOWN 改为 4 kHz/75%，CENTER 停止 PWM，LEFT 拉高 D3，RIGHT 拉低 D3，USER 蜂鸣并把诊断结果写 SD。累计 6 次 ADC 后计算最大、最小、平均值并排序保存，随后清零。UART2/BLE 收到 `REPORT` 时读回文件并临时显示、双端发送。

## Q08 算法化环境统计站

每次慢速刷新记录光照百分比、温度和湿度，分别累计 10 个样本。满 10 次后对光照升序排序，计算三组平均值及光照极差（最大减最小），全部保留两位小数并保存 SD，同时 UART2/BLE广播和 LCD 临时显示 10 秒，然后三组列表与计数清零。光照平均值大于 50 时 TTS，温度平均值大于 30 时 PWM 告警。CENTER 随时读取历史统计，USER 强制立即展示当前样本数，LEFT 删除历史，RIGHT 播放提示音频。

## Q09 BLE Client 设备巡检器

以 BLE client 模式连接目标 `Uniknect_BLE_DEMO`：启动后扫描、连接、发现服务，并把三个结果保存为变量。慢速区读取 LTE、定位来源及完整经纬度、光照和温湿度，UART2/LCD展示 client 状态和环境。USER 重新扫描，CENTER 重新连接，UP 发现服务，DOWN 读默认句柄，LEFT 向句柄 1 写 `Q09_PING`，RIGHT 把当前摘要发送 BLE。每次操作结果写 `SD:q09_ble.txt`；UART2 收到 `REPORT` 时读回并临时显示。

## Q10 全资源应急决策终端

启用按键、LED、光敏、温湿度、加速度、GPIO、定时器、PWM、蜂鸣器、I2C、SPI、LCD、UART2、SD、音频、LTE、BLE server、GNSS/LBS。快速区处理 UART2/BLE 命令与六种按键；`ALARM` 启动 PWM/红灯/TTS，`CLEAR` 停止并清状态。USER 采样综合风险值，累计 10 次后排序并计算最大/最小/平均值写 SD；CENTER 读回并广播；LEFT/RIGHT 录音；UP/DOWN 播放/停止。慢速区读取全部传感器、定位和网络状态，执行 I2C/SPI，将风险值、定位、通信和历史统计同页 LCD 展示并向 UART2/BLE发送。

## 验收矩阵

| 题号 | 快慢轮询 | 传感器 | GPIO/PWM/总线 | UART2/BLE | SD/音频 | 算法 | 定位/LTE |
|---|---|---|---|---|---|---|---|
| Q01 | 是 | 光温湿三轴 | LED/蜂鸣 | 双发送 | 排序文件/录放/TTS | 排序/三统计 | - |
| Q02 | 是 | 三轴 | GPIO/PWM/LED | 双向命令 | 告警文件/TTS | abs/加法/排序 | - |
| Q03 | 是 | 光温湿 | PWM/I2C/SPI | 双向命令 | 平均值文件/TTS | 平均/阈值 | LTE |
| Q04 | 是 | - | LED | 双向网关 | 文件/录放/TTS | 长度/包含 | LTE |
| Q05 | 是 | 光温湿 | LED | 双向命令 | 文件/录放/TTS | 拼接/阈值 | GNSS/LBS/LTE |
| Q06 | 是 | 光温湿 | - | 双向命令 | 完整音频/文件 | 文本包含 | LTE |
| Q07 | 是 | 按键 ADC | GPIO/PWM/I2C/SPI | 双向命令 | 诊断文件 | 排序/三统计 | - |
| Q08 | 是 | 光温湿 | PWM | 双发送 | 统计文件/播放/TTS | 列表/极差/平均 | - |
| Q09 | 是 | 光温湿 | - | BLE client/UART2 | 状态文件 | 文本拼接 | GNSS/LBS/LTE |
| Q10 | 是 | 全部 | GPIO/PWM/I2C/SPI | 双向命令 | 文件/录放/TTS | 综合运算/排序统计 | GNSS/LBS/LTE |
