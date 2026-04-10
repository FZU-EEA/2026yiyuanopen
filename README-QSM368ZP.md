# QSM368ZP-WF Ubuntu 22.04 移植 + 智能家居中控 UI

## 项目概述

将移远 QSM368ZP-WF (RK3568) 开发板从 Buildroot 系统移植到 Ubuntu 22.04 LTS，保留全部移远独占功能，并开发了小米风格的智能家居中控 UI。

## 硬件

- **SoC**: RK3568 四核 A55 @ 2.0GHz
- **GPU**: Mali G52
- **NPU**: 1 TOPS RKNPU
- **显示**: LVDS 800x1280
- **触摸**: GT911 (I2C)
- **WiFi/BT**: RTL8821CS
- **LTE**: EC200A (Quectel)

## 目录结构

```
smart-home-ui/          # 智能家居中控 UI
├── smart-home-ui.py    # 主程序 (pygame + KMSDRM, 横屏1280x800)
├── fast_rotate.c       # C 快速旋转库 (竖屏→横屏, block-optimized)
├── touch-draw-sdl.py   # 触摸画板测试程序
└── touch-draw-fast.py  # 触摸画板 (C reader 高速版)

touch-driver/           # GT911 触摸驱动方案
├── gt911-fast.c        # C 高速 I2C 轮询 (500Hz, 通过 FIFO 输出)
├── gt911-fast          # 预编译 aarch64 二进制
├── gt911-poll.py       # Python uinput 注入服务
└── gt911-touch.service # systemd 服务文件

ubuntu-port/            # Ubuntu 移植配置
└── rtk-bt.service      # RTL8821CS 蓝牙初始化服务
```

## 智能家居 UI 功能

- **横屏显示** 1280x800, C 语言硬件级快速旋转
- **小米风格暗色主题**, 圆角卡片, 设备图标
- **左侧边栏**: 时钟/日期/天气, 房间切换, 场景快捷键, 环境信息
- **设备卡片**: 开关动画, 状态显示, 进度条
- **详情弹窗**: 滑动条调节亮度/温度/开度/音量, +/- 精调, 预设快捷值
- **场景模式**: 回家/离家/睡眠/观影 一键联动
- **触摸操作**: 点击开关, 点击卡片打开详情, 拖拽滑块调值

## 移远功能保留清单

### 库 (7个)
libcutils, libdiag, libdsutils, liblog, libtime_genoff, libql_misc, libqlwifi

### 工具 (14个)
quectel-CM, quectel-qmi-proxy, quectel-mbim-proxy, quectel-atc-proxy,
port_bridge, leprop-service, time_daemon, ql-misc-test, wifidemo,
audiotest, lcdtest, time_serviced, wifi_start.sh, rtk_hciattach

### 硬件驱动
- WiFi: 8821cs.ko (rtw_RFE_type=2)
- BT: hci_uart.ko + rtk_hciattach
- GPU: libmali (bifrost-g52)
- NPU: librknnrt.so
- LTE: EC200A (AT 正常, quectel-CM 识别)
- 触摸: GT911 用户空间轮询方案
- 显示: LVDS 800x1280 (DTS 禁用 DSI1)

## 编译

```bash
# 触摸驱动
gcc -O2 -o gt911-fast gt911-fast.c

# 快速旋转库
gcc -O3 -shared -fPIC -o libfastrotate.so fast_rotate.c
```

## 部署

```bash
# 触摸服务
cp gt911-fast /usr/local/bin/
cp gt911-poll.py /usr/local/bin/
cp gt911-touch.service /etc/systemd/system/
systemctl enable gt911-touch

# 蓝牙服务
cp rtk-bt.service /etc/systemd/system/
systemctl enable rtk-bt

# UI
cp smart-home-ui.py /usr/local/bin/
cp libfastrotate.so /usr/lib/aarch64-linux-gnu/
```

## DTS 修改

`rk3568-qtl-evb-wf.dtsi` 中禁用 DSI1 防止 display-subsystem bind 失败:
```dts
&dsi1 { status = "disabled"; };
&dsi1_in_vp0 { status = "disabled"; };
&dsi1_in_vp1 { status = "disabled"; };
&dsi1_in_vp2 { status = "disabled"; };
&route_dsi1 { status = "disabled"; };
```

## 已知问题

- GT911 内核驱动 IRQ 不触发 (INT 引脚极性不匹配), 使用用户空间 C 轮询方案替代
- persist 分区需只读挂载 (含 WiFi/BT MAC 校准数据)
