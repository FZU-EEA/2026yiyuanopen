# E54-24LD12D 毫米波雷达 多目标轨迹追踪 —— 程序备份 (2026-07-02)

亿佰特 E54-24LD12D 24GHz 毫米波雷达（最多 3 目标定位/轨迹）+ ESP32 读取转发 +
电脑端实时扇形图显示（稳定编号 + 移动轨迹）。

## 目录结构
```
device/                     ESP32 设备端 (MicroPython)
├── main.py                 ★当前正式版: 读雷达→解析→发CSV, 开机自动进多目标模式
├── README.md               设备端接线/烧录说明
└── 其他版本/
    ├── esp32_wroom32_radar_print.py       在ESP32上直接打印可读结果(调试用)
    ├── esp32_wroom32_micropython_bridge.py 纯透传桥(不解析)
    └── esp32_micropython_bridge.py         ESP32-S3 版透传桥(历史)
pc/                         电脑端 (Python)
├── radar_view.py           ★当前正式版: 多目标轨迹追踪显示(matplotlib)
├── radar_monitor.py        命令行解析/hex查看
├── radar_usbttl_test.py    USB-TTL直连"模块体检"脚本(判断模块好坏)
└── test_radar.py           最早的原始hex抓取(历史)
arduino_platformio/         Arduino/PlatformIO 版本(备查, 未走通改用MicroPython)
├── esp32_wroom32_bridge.ino
├── esp32s3_radar_bridge.ino
├── platformio.ini
└── src_main.cpp
```

## 当前硬件方案
- **主控**: ESP32-WROOM-32D（经典ESP32，比 ESP-12F/8266 更适合：多路硬件UART、能跑256000）
- **雷达**: E54-24LD12D（256000bps / 8N1 / TTL / 3.6~5.5V / 10Hz / 最多3目标 / ±60°）

### 接线 (UART2)
| ESP32-WROOM-32D | 雷达(认丝印) |
|---|---|
| 5V / VIN | 5V |
| GND | GND |
| GPIO16 (RX2) | **TXD** ★(不是 DEBUG/DP/DM) |
| GPIO17 (TX2) | RXD |

> 血泪教训: 信号线必须接模块丝印的 **TXD**。之前一直乱码就是接到了 DEBUG/DP/DM。

## 通信协议 (手册第5章, 小端)
- 帧(30字节): `AA FF 03 00` + 目标1(8B) + 目标2(8B) + 目标3(8B) + `55 CC`
- 每目标8字节: x坐标(int16) y坐标(int16) 速度(int16) 像素距离值(uint16)
- x/y/速度编码: **最高位=符号(1正/0负), 低15位=绝对值**; x,y=mm, 速度=cm/s(靠近为负)
- 由 x(横向)、y(前向) 换算: 距离=√(x²+y²), 角度=atan2(x, y)
- 切多目标模式命令: `FD FC FB FA 02 00 90 00 04 03 02 01` (掉电不保存, main.py已开机自动发)

## 使用步骤
1. **接线**(见上表)。
2. **烧录**: Thonny 连 ESP32(MicroPython, family=ESP32), 把 `device/main.py` 另存到设备为 `main.py`, 复位。
   - 验证在发数据: Thonny Shell 看到滚动的 `$,-782,1713,-16,0,0,0,0,0,0`。
3. **运行显示**: 关闭Thonny(释放串口), 电脑执行:
   ```
   python pc/radar_view.py --list          # 看COM口
   python pc/radar_view.py --port COM8      # 运行(默认115200)
   ```
4. 常用参数: `--trail 秒` 轨迹长度, `--gate 米` 关联门限, `--smooth 0~1` 平滑, `--hold 秒` 保持。

## 排错速查
| 现象 | 处理 |
|---|---|
| `目标:0` 且 `帧:0` | 口/波特率/接线; 经典ESP32 MicroPython 输出为 **115200** |
| `行`涨但`帧:0` | 收到的不是 `$,` 开头(可能烧成了打印版main.py) |
| 打开串口失败 | Thonny 还占着口, 先关 |
| 画面不动 | 已修(FuncAnimation需赋值给变量) |
| 中文方块 | 已设微软雅黑; 仍不行改英文 |
| 跳动/漏测/鬼影 | 安装问题: 竖挂1.5m、朝空旷、固定牢、避反射面和背后干扰 |
| Brownout | 换短粗好线/机箱后置USB口 |

## 进度 (截至 2026-07-02)
- ✅ 硬件连通、协议解析、ESP32→电脑CSV
- ✅ 实时空间位置扇形图显示
- ✅ 多目标(最多3, 自动进多目标模式)
- ✅ 稳定编号(电脑端就近匹配跟踪器) + 轨迹拖尾
- ⏳ 待解: **横向(左右/角度)不灵敏** —— 朝向已排除, 待测三点角度值判断是"RX那一路硬件"还是"显示比例"问题
- ⏳ 现实调优: 挂壁安装与环境

## 相关资料(在上级目录, 未纳入本备份)
- `E54-24LD12D_UserManual_CN_v1.0.pdf` 官方手册
- `RF_Setting_E54_D_V1.0/` 官方上位机(串口256000, 编辑 Radar_Config.ini 里 COMPort)
