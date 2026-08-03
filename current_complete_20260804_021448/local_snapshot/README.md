# UniKnect 离线比赛包

本目录面向移远赛题能力测评，提供基于 MicroPython 的离线开发资料、选手基础库、通用入口、独立示例和裁判验收程序。

## 目录说明

- `START_HERE.md`：比赛电脑从零离线准备步骤。
- `使用说明.md`：比赛现场从烧录、运行命令到排错的完整操作手册。
- `函数开发入门指南.md`：给零基础用户看的函数调用、自定义函数和比赛功能编写指南。
- `easy_api接口文档.md`：整理 `starter/easy_api.py` 当前所有公开函数、别名、参数和示例。
- `UNIVERSAL_USAGE.md`：只使用一套通用代码时的命令、接线和现场策略。
- `ASSET_MANIFEST.md`：必须随包携带的固件、驱动和工具清单。
- `PIN_MATRIX.md`：板载资源、杜邦线接线和禁止连接说明。
- `starter/`：选手项目模板，上传 `config.py`、`main.py`、`universal_main.py` 和 `lib/` 即可运行。
- `starter/easy_api.py`：零基础函数封装入口，可直接 `from easy_api import *` 后调用 `guangmin(1)`、`readguangmin()` 等函数。
- `examples/`：按考核点拆分的独立示例。
- `judge/`：裁判验收入口，输出统一 PASS/FAIL/SKIP 报告。
- `tools/`：主机测试、串口辅助测试和离线 ZIP 打包脚本。
- `host_tests/`：可在 PC 上运行的基础库单元测试。

## 通用代码入口

现场不确定题目时，优先使用一套通用代码：

1. 修改 `starter/config.py` 中的功能开关、引脚和回环配置。
2. 用 Thonny 上传整个 `starter/` 目录到开发板根目录。
3. 运行 `starter/main.py`，在 `kit>` 提示符输入命令。

常用命令：

```python
preflight
led
button_led
adc
i2c
sensors
gpio
timer
pwm
uart
storage
all
```

也可以在 Thonny REPL 中直接调用：

```python
from universal_main import UniversalKit
app = UniversalKit()
app.help()
app.run("adc")
app.run_all()
```

如果是完全零基础使用，推荐直接调用简化函数：

```python
from easy_api import *

init()
guangmin(1)
i = readguangmin()
print(i)

anjian(1)
event = waitanjian()
print(event)
```

## 覆盖考核点

GPIO、定时器、PWM、I2C、SPI、ADC、UART、按键、LED、蜂鸣器、麦克风、扬声器、光敏电阻、温湿度传感器、存储卡、LCD 人机交互，以及 USB-TTL、RS232、RS485 串口模块。

网络相关能力可按赛题另行启用，但本包基础功能不依赖网络。

## 主机验证与打包

```powershell
python -B .\competition-offline-kit\tools\run_host_tests.py
powershell -NoProfile -ExecutionPolicy Bypass -File .\competition-offline-kit\tools\build_offline_zip.ps1
```

正式打包会检查固件和驱动是否齐全。仅验证目录结构时可使用 `-AllowMissingAssets`，该输出不能作为正式比赛包。
