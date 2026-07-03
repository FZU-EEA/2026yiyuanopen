# ESP32-WROOM-32D 设备固件 (main.py)

烧到 ESP32-WROOM-32D 上运行的 MicroPython 程序。读取 E54-24LD12D 雷达，
解析目标，通过 USB 串口发送 CSV 给电脑端 `radar_view.py` 做多目标轨迹显示。

## 文件
- `main.py` —— **正式版**，用 Thonny 另存到设备根目录、命名为 `main.py`。
  - 功能：开机自动进多目标模式 → 解析帧(AA FF 03 00 … 55 CC) → 换算成**走廊二维坐标(米)** →
    每帧发送 `$M,x1,y1,v1,x2,y2,v2,x3,y3,v3`(米/米每秒, 保留2位, 0,0,0=该目标不存在)。
  - 坐标系：传感器贴墙、位于走廊一侧【中点】=原点；X=沿走廊(左右±)、Y=离墙距离、V=速度(靠近为负)。
  - (旧版曾输出毫米 `$,…`；radar_view 两种都兼容。)
- `backup/` —— 历史备份，按日期命名。改动前先把当前 `main.py` 复制一份进来。

## 接线 (UART2)
| ESP32-WROOM-32D | 雷达(认丝印) |
|---|---|
| 5V / VIN | 5V |
| GND | GND |
| GPIO16 (RX2) | TXD |
| GPIO17 (TX2) | RXD |

## 烧录 / 运行
1. Thonny 连上 ESP32(MicroPython)，把本目录 `main.py` 另存到设备命名为 `main.py`；
2. 按 RST/Ctrl-D 复位；
3. 关闭 Thonny，电脑端运行：`python ..\radar_view.py --port COMx`
   (经典 ESP32 的串口输出为 115200，radar_view 默认即 115200)

## 备份约定
改 `main.py` 前，先 `cp main.py backup/main_说明_YYYY-MM-DD.py`。
