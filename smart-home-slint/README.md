# smart-home-slint — 智能家居 UI (Rust + Slint)

> 从 Flutter 移植到 Rust + Slint 1.16，在 RK3568 Mali G52 (64Hz 800×1280 LVDS) 上稳定跑满面板硬件上限 62.97 fps。继任 [`smart-home-ui/`](../smart-home-ui/) (Flutter, 已过时)。

## 核心指标

| 项 | 数值 |
|---|---|
| 平均 FPS | **62.97** (min 49, max 64) |
| 面板硬件上限 | 64.5 Hz (实测 vblank) |
| 空闲 CPU | ~12% |
| 满速渲染 CPU | ~58% |
| 内存 | ~105 MB |
| 二进制大小 | 20 MB (aarch64, release, stripped 前) |
| 冷启动到首帧 | < 1 s |

相比原 Flutter：FPS 从 ~20 提升到 60，内存从 ~180MB 降到 ~105MB。

## 技术栈

- **Rust 1.95** + **Slint 1.16** (声明式 UI DSL → Rust AOT 编译)
- **FemtoVG OpenGL ES 2.0 renderer** (Mali G52 硬件加速)
- **linuxkms-noseat backend** (直读 DRM+KMS，无 X11/Wayland)
- **tokio + reqwest + tokio-tungstenite** (异步 HTTP / WebSocket)
- **Material Icons 字体**（编译期打包，codepoints 与 Flutter `Icons.*` 1:1）

## 架构

```
┌────────────────┐       WS + REST       ┌─────────────────┐
│ Slint UI       │ ←──────────────────→  │ Pi5 FastAPI     │
│ (Rust)         │   /api/state          │ (未改动)         │
│                │   /api/ws             │                 │
└────────────────┘                       └─────────────────┘
        │                                       │
        │ 读取 /dev/input/event1                │
        │ 写 DRM page-flip                      │
        ▼                                       ▼
┌────────────────┐                       ┌─────────────────┐
│ qsm368 板      │                       │ EC200U 传感器   │
│ RK3568 + G52   │                       │ (云端 :5000)    │
│ 800×1280 LVDS  │                       └─────────────────┘
└────────────────┘
```

## 60fps 是怎么达成的

实测发现：Mali G52 CPU 只用 12%、GPU 只用 25%，但 FPS 卡在 25 不动。根因是**每帧渲染 > 15.6ms** (全屏 1M 像素 + 30+ 圆角矩形 + 文字渲染)，错过 vblank 后只能等下一个 vblank，每次 miss 2-3 个 vblank 就是 25fps。

**关键优化**：Slint 的 `cache-rendering-hint: true` 把静态子树缓存到 GPU 纹理，后续帧直接 texture sample。逐步给 10+ 个静态区挂缓存后，每帧渲染降到 < 15.6ms，每次命中第一个 vblank → 稳 64fps。

FPS 进化：18 → 25 → 36 → 50 → **64**（面板物理上限）。

## 功能覆盖

全量对齐 Flutter 原版：
- **5 Tab**：首页 / 能源 / 自动化 / 安防 / 活动（底部导航栏）
- **12 对话框**：设备详情 / 场景详情 / 定时器 / TV 遥控 / 空调面板 / BLE 详情 / 摄像头 / 自动化编辑 / ...
- **顶部通知横幅**（新活动到达时滑入，4s 自动消失）
- **门铃覆盖层**（category=="doorbell" 触发，全屏 MJPEG 流 + 接听/挂断）
- **锁屏**（60s 自动触发，分时调色板，大劈分时钟 + 冒号闪烁 + 4 hero 胶囊 + 唤醒提示）

## 构建

### 交叉编译（推荐）

- 服务器：`eea@10.24.79.1:2424` (40 核)
- sysroot：`/opt/sysroot-jammy-arm64` (Ubuntu 22.04 arm64 debootstrap)
- 工具链：`aarch64-linux-gnu-gcc` + mold + sccache

```bash
sshpass -p 'eea' rsync -az --delete -e "ssh -p 2424" \
  --exclude='target/' --exclude='.git/' \
  ./ eea@10.24.79.1:/home/eea/smart_home_slint/

sshpass -p 'eea' ssh -p 2424 eea@10.24.79.1 \
  'source ~/.cargo/env && cd /home/eea/smart_home_slint && \
   cargo build --release --target aarch64-unknown-linux-gnu -j 40'
```

构建耗时：~1m45s 全量、~27s 增量。

### 本地开发（桌面）

```bash
BACKEND_URL=http://<pi5-ip>:8765 cargo run
```

## 部署到板子

```bash
# 二进制
scp target/aarch64-unknown-linux-gnu/release/smart_home \
    qsm368:/opt/smart_home_slint/smart_home

# Material Icons 字体（若首次部署）
scp -r assets/ qsm368:/opt/smart_home_slint/

# systemd unit
scp tools/smart-home.service qsm368:/etc/systemd/system/
ssh qsm368 'systemctl daemon-reload && systemctl restart smart-home'
```

## systemd 服务

```ini
[Unit]
Description=Smart Home Slint UI
Conflicts=gt911-touch.service    # Slint 直读 event1，与 gt911-poll 冲突

[Service]
Environment=SLINT_BACKEND=linuxkms-noseat
Environment=SLINT_KMS_ROTATION=90
Environment=BACKEND_URL=http://<pi5>:8765
Environment=IDLE_SECS=60
ExecStart=/opt/smart_home_slint/smart_home
Restart=always
```

开机自启。崩溃 3s 重启。日志写 `/var/log/smart_home.log`。

## 目录结构

```
smart-home-slint/
├── src/
│   ├── main.rs         # UI 引导 + callback 绑定 + state → Slint model
│   ├── api.rs          # HTTP REST + WebSocket 客户端
│   ├── camera.rs       # MJPEG 解码 task（15fps 限速）
│   ├── icons.rs        # Material Icons codepoint 映射表
│   └── models.rs       # 后端 JSON 数据结构
├── ui/
│   ├── main.slint      # AppWindow 根组件
│   ├── theme.slint     # 设计 token（暖色 iOS 主题）
│   └── components/     # 30+ 可复用组件
├── assets/
│   ├── MaterialIcons-Regular.otf    # 编译期打包
│   └── NotoSansCJK-Regular.ttc      # 中文字体
└── tools/              # 部署/构建脚本
```

## 许可

沿用原 `smart-home-ui/` 的授权。
