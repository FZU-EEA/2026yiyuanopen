# UniKnect 比赛离线包完整备份与使用说明

## 1. 这份备份是什么

本目录保存了 2026-08-04 22:17 左右的完整可恢复状态，包括 COM17 上开发板的
实际文件、本地 `easy_api` 离线包、当前 97 个积木的 HTML、由该 HTML 下载的
`main.py`、烧录工具、接口文档、硬件资料和原理图。

板上共导出 32 个文件、4 个目录，导出错误为 0。板上 `main.py` 与 HTML 下载的
`main.py` 完全一致：

```text
文件大小：5303 字节
SHA-256：B022F6B46B1430CF98FE37CF284179F4E1FF10448A1B558B780241F9D9DDA9D4
```

## 2. 目录说明

```text
current_board_builder_docs_20260804_221738/
├─ board_files_20260804_221750/       开发板实际文件的逐字节导出
│  ├─ _manifest.txt                   板上文件名、大小和导出错误清单
│  ├─ main.py                         板上当前启动程序
│  ├─ easy_api.py / easy_api_parts/   板上 easy_api
│  ├─ config.py / boot.py             板上配置和启动文件
│  └─ lib/                            板上硬件、通信和算法模块
├─ local_snapshot/
│  ├─ competition-offline-kit/        可开发、生成、测试和重新烧录的完整离线包
│  └─ docs/                           官方指导、接线图、开发板及 TFT 原理图
├─ workspace_docs/                    仓库说明、工作约定和复杂程序设计流程
├─ README_详细使用说明.md              本文档
└─ SHA256SUMS.txt                      备份内全部文件的 SHA-256 清单
```

`board_files_...` 是“板上当时究竟有什么”的证据快照。日常修改和恢复应优先使用
`local_snapshot/competition-offline-kit/`，因为其中包含生成器、starter 和烧录工具。

## 3. 最重要的文件

| 文件 | 用途 |
|---|---|
| `local_snapshot/competition-offline-kit/easy_api_main_builder.html` | 原始中文拖拽生成器；默认打开为全功能展示 |
| `local_snapshot/competition-offline-kit/judge/default_full_showcase_v2/easy_api_main_builder_configured.html` | 已保存当前 97 个积木位置和参数的 HTML，恢复当前程序时优先打开它 |
| `local_snapshot/competition-offline-kit/judge/default_full_showcase_v2/main.py` | 当前 HTML 下载出来并已烧录的程序 |
| `local_snapshot/competition-offline-kit/starter/` | 必须放在板上的 `easy_api`、配置、硬件驱动和算法模块 |
| `local_snapshot/competition-offline-kit/easy_api接口文档.md` | API 参数、返回值、放置区域和示例 |
| `local_snapshot/competition-offline-kit/零基础一小时测试指南.md` | 面向第一次使用开发板的人 |
| `local_snapshot/competition-offline-kit/函数开发入门指南.md` | 学习原有函数、自定义函数和模块结构 |
| `local_snapshot/competition-offline-kit/使用说明.md` | 烧录、串口和常见故障处理 |

## 4. 当前板上程序做什么

当前程序启用了按键、光敏 ADC、I2C、温湿度、三轴加速度、GPIO、PWM、LCD、
UART2、存储、音频和 BLE 服务端。

- 快速轮询周期：20 ms。用于按键、UART2 接收、BLE 接收、临时 LCD 消息和音频状态。
- 传感器刷新周期：1000 ms。用于读取传感器、刷新 LCD、发送 UART2/BLE 数据。
- LCD 第 1 行：温度和湿度；温度红色、湿度蓝色，保留 1 位小数。
- LCD 第 2 行：光敏原始值和百分比。
- LCD 第 3 行：X/Y/Z 加速度，三种颜色显示，保留 1 位小数。
- LCD 第 4 行：UART2 或 BLE 新接收的文字，显示 5 秒后自动清除。
- LCD 第 5 行：五向键或 USER 键的按键事件。
- LCD 第 6 行：GPIO 高电平引脚；录音或播放提示会临时占用这一行。

GPIO 高电平检测只包含：

```text
PA3, PC0, PC3, PA5, PA6, PF13, PF14, PF15
```

以下引脚已排除：PB8/PB9 是 I2C1 的 SCL/SDA，空闲时由上拉电阻保持高电平；
PD14/PF12 是 LCD 的 CS/DC。它们的电平是板载外设状态，不代表杜邦线输入。

按键行为：

- USER 按下：录音 5 秒，覆盖保存为 `SD:competition_test.wav`。
- CENTER 按下：播放上述录音。
- LEFT 按下或持续按住：PWM 占空比每次减少 5%，最低 0%。
- RIGHT 按下或持续按住：PWM 占空比每次增加 5%，最高 100%。

PWM 输出位于 Arduino `D3`，对应 STM32 `PE13`，频率 1000 Hz，初始占空比 50%。

UART2 每秒发送一行完整数据，例如：

```text
T:25.2 H:54.2 L:23941 P:36% X:-1.4 Y:0.4 Z:9.2
```

BLE 名称为 `Uniknect_BLE_DEMO`。为避免超过 32 字节特征长度，BLE 每轮分开发送：

```text
T:25.2 H:54.2
L:23941 P:36%
X:-1.4
Y:0.4
Z:9.2
```

## 5. 串口不能混用

| 端口 | 用途 | 参数 |
|---|---|---|
| COM17 | MicroPython REPL、烧录、调试、板上备份 | 115200, 8N1 |
| COM43 | 比赛业务 UART2 / USART_B 收发 | 115200, 8N1 |

业务代码固定使用 `UART_ID = 2`。不要把 COM17 当成 UART2。`api.senduart()` 当前会把
同一内容镜像打印到 COM17，便于调试，但真实比赛串口仍是 COM43。

烧录前必须关闭 Thonny、串口助手、PuTTY、VS Code 串口插件和其它占用 COM17 的程序。

## 6. 不会 Python 时如何修改程序

1. 用 Chrome 或 Edge 打开
   `local_snapshot/competition-offline-kit/judge/default_full_showcase_v2/easy_api_main_builder_configured.html`。
2. 页面应恢复 97 个积木，并显示 0 错误、0 警告。
3. 启用模块、BLE 模式、UART 参数、PWM 初始参数放在“启动区”。
4. 按键、UART/BLE 接收和临时消息更新放在“快速轮询框”。
5. 传感器读取、保留小数、LCD 和周期发送放在快速框内部的“慢速刷新框”。
6. 使用 if/while 包裹积木表达条件；不要在输入框中手写整段 Python。
7. 修改后先看右侧诊断；错误和警告都为 0 后，点击“下载 main.py”。
8. 同时点击“下载已配置 HTML”，保存新的积木状态，不能只保存 `main.py`。

需要从全功能默认模板重新开始时，打开 `easy_api_main_builder.html`，清除浏览器旧自动保存，
再点击“全功能展示”。原始生成器和已配置 HTML 用途不同，不要互相覆盖。

## 7. 只更新 main.py

当板上 `easy_api` 和驱动文件没有损坏时，使用此方式最快。进入：

```powershell
cd "local_snapshot\competition-offline-kit"
```

然后执行：

```powershell
python -B .\tools\repl_upload_generated_main.py `
  --port COM17 `
  --source .\judge\default_full_showcase_v2\main.py `
  --log .\judge\default_full_showcase_v2\restore_smoke.log `
  --seconds 12
```

工具会检查 Python 语法、上传字节数、板上 SHA-256 和运行异常。测试结束会主动停止无限循环，
所以看到 `KeyboardInterrupt` 是测试工具正常结束造成的；最后按一次开发板 RESET 让程序持续运行。

## 8. 从空板或新固件恢复全部文件

先烧录 starter 中的完整板端包：

```powershell
cd "local_snapshot\competition-offline-kit"
python -B .\tools\repl_flash_verify.py --port COM17 --skip-verify
```

`starter/main.py` 不是当前全功能展示程序，因此完整包烧录后必须再执行第 7 节命令，用
`judge/default_full_showcase_v2/main.py` 覆盖板上的 `main.py`。最后按 RESET。

本次核对表明：板上 32 个文件与 `starter/` 对比，只有 `main.py` 不同；其它 31 个文件一致。
因此“烧 starter，再烧 HTML 生成的 main.py”可以恢复当前板上状态。

## 9. 如何重新备份开发板

在 `local_snapshot/competition-offline-kit` 下执行：

```powershell
python -B .\tools\repl_backup_board.py --port COM17 --dest-root "D:\code\quactel\综测代码\backups"
```

成功结果必须包含：

```text
[BACKUP][FILES] ...
[BACKUP][ERRORS] 不能出现
[BACKUP][PASS]
```

打开新目录中的 `_manifest.txt`，再次确认 `errors=0`。备份工具进入 REPL 时会停止当前程序，
备份完成后按 RESET 恢复运行。

## 10. 手工验收清单

1. 上电后 LCD 六行布局正常，温湿度、光敏和 X/Y/Z 每秒变化。
2. COM43 以 115200 打开后，每秒收到一行完整传感器数据。
3. 手机或电脑连接 `Uniknect_BLE_DEMO`，订阅 FFF1 通知，连续收到五类短包。
4. 向 UART2 或 BLE 发送短文字，LCD 第 4 行显示约 5 秒后清除。
5. 按五向键，LCD 第 5 行显示方向及 press/short/long/repeat/release 状态。
6. USER 按下后 LCD 显示 `Recording...`，约 5 秒结束并在 SD 中生成 WAV。
7. CENTER 按下后 LCD 显示 `Playing...`，扬声器播放刚才录音。
8. 用示波器或逻辑分析仪测 Arduino D3：约 1 kHz、初始 50% 占空比。
9. LEFT/RIGHT 改变占空比时，波形周期基本不变，高电平比例每次变化约 5%。
10. 给允许检测的 GPIO 接 3.3 V 时，第 6 行出现引脚名；断开后消失。
11. PB8、PB9、PD14、PF12 不再显示，即使其板载外设信号为高电平。

不要把 D3 直接接 5 V、GND 或另一个推挽输出。测试 GPIO 时只使用 3.3 V 逻辑，并先确认
引脚没有被 LCD、I2C、SPI、UART、按键或其它板载外设占用。

## 11. 常见问题

### COM17 无法打开

关闭所有串口程序，拔插 USB 后重试。仍失败时在设备管理器确认端口号是否变化。

### LCD 只显示启动信息或停止刷新

先看 COM17 是否出现 traceback。确认 `main.py` 已覆盖 starter 示例，并检查 LCD 屏、排针和供电。

### BLE 连接后主循环变慢

确认使用当前版本，传感器数据必须分为五个短包，不能恢复为
`api.sendble(sensor_text)` 的长包。长包超过当前 32 字节特征配置可能阻塞底层调用。

### GPIO 总显示某些板载引脚

不要把外设复用信号当普通 GPIO。当前已经排除 I2C 的 PB8/PB9 和 LCD 的 PD14/PF12。

### 录音或播放失败

检查 SD 卡是否安装、是否能写入，并确认扬声器和麦克风模块连接。重复录音会覆盖同名 WAV。

## 12. 校验备份是否损坏

在本备份根目录执行：

```powershell
Get-Content .\SHA256SUMS.txt -Encoding UTF8 | Select-Object -First 10
```

需要核对单个文件时：

```powershell
Get-FileHash .\local_snapshot\competition-offline-kit\judge\default_full_showcase_v2\main.py -Algorithm SHA256
```

结果应与第 1 节记录的主程序哈希一致。`SHA256SUMS.txt` 本身不包含自己的哈希。
