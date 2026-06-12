## OPTIC Home OS · AR 智能家居 HUD

**定位**：嵌入式系统设计赛竞赛作品，在 Radxa Cubie A7Z (aarch64) 上通过 Chromium kiosk 运行的 AR 眼镜床头主控面板。

### 设计来源与参考规范

本项目严格遵循 `E:\2026socgit\a7z_ar\AR in home design\AR-HOME-DESIGN-CONSTRAINTS.md` (v1.0, 2026-05-26)。该规范为透视式 AR 显示（FOV 45°, 1920×1080）规定了强制约束：
- 纯黑背景 (#000000)，唯一强调色青蓝 (#7be3ff)
- 安全区 1520×840（内容必须落在 x∈[200,1720], y∈[120,960]）
- 字号最小 20px，字重 ≤ 500
- 禁止渐变、圆角矩形、阴影装饰、hover 样式

设计参考 5 类家庭场景：卧室、厨房、客厅、书房、安防；本作品专注**卧室 23:18 入睡前夜间场景**。

### 与参考设计的差异

| 维度 | 参考范围 | 本作品 |
|------|---------|-------|
| **场景** | 5 类泛家居 | 卧室夜间专用 |
| **核心设备** | 空调/冰箱/电视 | Hue 顶灯 / 米家 4 Pro 净化器 / Aqara 加湿器 |
| **场景数量** | 开放式 | 5 场景固定（起床/烹饪/影院/阅读/夜灯） |
| **装置** | 参考范例 | 完整可交互 kiosk 部署 |

### 4 屏内容速查表

| 屏序 | 文件 | 用途 | 核心内容 |
|------|------|------|---------|
| **01** | `screens/hud-main.html` | 床头主控 | 3 张设备卡（主灯/净化器/加湿器）+ voice orb + 3 chip 场景快捷 |
| **02** | `screens/scene-control.html` | 场景切换 | 5 场景径向选择器（影院激活中） + delta 预览行 |
| **03** | `screens/device-detail.html` | 净化器深度 | PM2.5 仪表盘 + 4 模式按键 + 风量调节 + 滤芯寿命 |
| **04** | `screens/energy-security.html` | 能源/安防 | 实时功率 4.62 kW + 4 安防瓦片 + 3 条事件流 |

### 安装运行

**本地预览**（无需部署，直接浏览器打开）：
```bash
# 任意浏览器打开 index.html 即可看 4 屏 iframe 嵌入
open index.html
# 或在浏览器地址栏输入 file:///路径/index.html
```

**部署到 A7Z 板子**：
```bash
# 前置：确保板子 IP 192.168.3.203，用户 radxa，密码 radxa
python tools/deploy_a7z.py
```

步骤：SFTP 推送 → systemd 安装 → chromium 启动 → 截图验证

**自检（规范符合性验证）**：
```bash
python tools/audit.py
# 输出 P0=0 P1=0 P2=0 则通过全部检查
python tools/audit.py screens/hud-main.html  # 单屏检查
```

### systemd 服务说明

文件：`service/optic-hud.service`

```ini
[Unit]
Description=OPTIC Home OS · AR HUD kiosk (Chromium)
After=lightdm.service graphical.target
WantedBy=graphical.target

[Service]
ExecStart=/usr/local/chromium/bin/chromium-browser --kiosk \
  --use-gl=egl --start-fullscreen --no-sandbox \
  file:///usr/share/optic-hud/index.html
Restart=on-failure
RestartSec=3
```

- 启动时机：lightdm 启动后，自动拉起 chromium kiosk
- 显示服务：EGL 直接输出到 USB-C DP Alt（1920×1080）
- 自动恢复：进程崩溃 3 秒后重启
- 路径：html 文件部署于 `/usr/share/optic-hud/`

### 交付自检通过证明

执行自检并捕获最后一次完整输出：

```
[OK  ] screens\device-detail.html   P0=0  P1=0  P2=0
[OK  ] screens\energy-security.html   P0=0  P1=0  P2=0
[OK  ] screens\hud-main.html   P0=0  P1=0  P2=0
[OK  ] screens\scene-control.html   P0=0  P1=0  P2=0

=== summary: 4 screen(s), total P0 = 0 ===
```

所有 4 屏 P0 = 0，符合交付条件。

### 已知限制

- **apt 源**：板子已切换至阿里云 mirrors.aliyun.com（因官方源访问困难）
- **依赖库**：chromium 需要 `libnss3` / `libnspr4` / `fonts-liberation`；deploy_a7z.py 未包含依赖安装，请自行确保板子已备齐
- **缩放**：HTML 内置 fit() 脚本自适应视口，保证任意分辨率 0% 失真
- **本地推理**：所有数据处理在本地完成，无外网依赖，隐私安全
- **重启恢复**：systemd `Restart=on-failure` 配置确保进程自动恢复，但需要 lightdm 已启动

### 文件结构

```
optic-home-hud/
├── README.md               # 本文档
├── index.html              # 评审版总览（iframe 嵌 4 屏）
├── screens/
│   ├── hud-main.html       # 01 · 床头主控
│   ├── scene-control.html  # 02 · 场景切换
│   ├── device-detail.html  # 03 · 净化器详情
│   ├── energy-security.html# 04 · 能源/安防
│   └── [4 屏均自包含样式与脚本]
├── tools/
│   ├── audit.py            # P0/P1/P2 规范自检 + 重叠检测
│   └── deploy_a7z.py       # paramiko SFTP + systemd + 截图
└── service/
    └── optic-hud.service   # systemd 单元文件（graphical.target 绑定）
```

**所有屏幕均为独立完整 HTML**（自包含 CSS + JS），可单独在浏览器打开；index.html 通过 `<iframe>` 组织预览。

---

**版本**：v2.4.1 · **竞赛组别**：嵌入式系统设计赛 · **提交日期**：2026-05-26 · **硬件**：Radxa Cubie A7Z (Allwinner A733, aarch64) · **协议栈**：Matter 1.3 · Zigbee 3.0 · BLE Mesh · Wi-Fi 6
