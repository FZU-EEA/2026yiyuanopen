# smart_home_slint — QSM368ZP 智能家居 UI

Rust + Slint 实现的 64Hz 智能家居控制面板，从 Flutter 全量移植。跑在
RK3568 (Mali G52 / Cortex-A55 x4) 的 QSM368ZP-WF 开发板上，60fps 稳定，
CPU 空闲 ~70%。

---

## 性能

| 指标 | 数值 |
|---|---|
| 帧率 | **62.97 fps** avg（64 Hz LVDS 面板上限） |
| UI 进程 CPU | ~30–55% (1 核) |
| 整机 CPU idle | ~70% |
| 内存 | 399 MB / 1.9 GB |
| 启动时间 | <1 秒到首帧 |

Slint 把声明式 UI 编译成紧耦合的响应式绑定 + 扁平 scene graph；相同
硬件下 Flutter 吃不满 60fps，Slint 从容。后端（Pi5 FastAPI）完全复用
未改。

## 功能

### 主要视图

- **首页** 场景 + 家庭成员 + 音乐 + 能耗 + 活动流
- **设备** 按房间卡片（灯/空调/窗帘/音箱/插座/门锁/...），点卡切换，⋯ 开详情
- **安防** 模式切换 + 活动日志 + **两路摄像头** (见下)
- **能耗** 曲线图 + 前 5 设备功耗
- **采集** EC200U 传感器即时数据 + ASR 结果
- **设置** 主题/告警

### 对话框/浮层
- 设备详情（滑块 + 计时器）
- TV 遥控器（D-pad + 音量 + 关机）
- AC 高级面板（温度/风速/模式/省电）
- 摄像头放大
- 门铃来人
- 锁屏（天气卡 + 上滑解锁，跟手）

### 米家集成 🆕
- 通过 local FastAPI bridge 代理到小米云 MIoT API
- 识别设备：**米家插座 / 小爱音箱 / 小米电视 / REDMI 显示器**
- TV 遥控混合通路：音量/静音/关机 走云 MIoT；D-pad/home/back/menu 走 LAN HTTP (`:6095`)
- 自动注入 `米家` 房间到 state

### 双路摄像头 🆕
- **本地 CSI camera** (`:8090/stream`) → 安防页上半卡
  - gst-launch v4l2src → jpegenc @ 10fps → multipart HTTP
  - 直接出板子的 MIPI-CSI sensor
- **MaixCam Pro 云端** (`:8091/stream`) → 安防页下半卡
  - RTSP `rtsp://121.205.88.239:8554/live/maixcam` (mediamtx) → 硬件解码 → MJPEG
  - 使用 **jellyfin-ffmpeg7 + rkmpp** 硬件 H.264 解码，CPU 从 123% 降到 ~20%

---

## 架构

```
┌─────────────────────────────────────────────────────────────────┐
│                   QSM368ZP-WF (RK3568)                          │
│                                                                 │
│  ┌────────────────────────┐    ┌──────────────────────────┐     │
│  │ smart_home (Slint/Rust)│    │  xiaomi-bridge (FastAPI) │     │
│  │  - 64Hz UI             │◀───│  :8088 /health /devices  │     │
│  │  - WS /api/state       │    │  /prop/get/set /action   │     │
│  │  - 米家 room inject    │    └──────────┬───────────────┘     │
│  │  - 2 路 MJPEG 渲染     │               │                     │
│  └────────┬─────────┬─────┘               │                     │
│           │         │                     ▼                     │
│           │         │              ┌─────────────┐              │
│           │         │              │小米云 MIoT  │              │
│           │         │              │(RC4 加密)   │              │
│           │         │              └─────────────┘              │
│           ▼         ▼                                           │
│   ┌───────────┐  ┌────────────────┐   ┌──────────────────┐      │
│   │ cam-mjpeg │  │ maixcam-relay  │◀──│ mediamtx @ VPS   │      │
│   │ :8090     │  │ :8091 (rkmpp)  │   │ 121.205.88.239   │      │
│   └─────┬─────┘  └────────┬───────┘   └────────▲─────────┘      │
│         │                 │                    │                │
│         ▼                 ▼                    │                │
│   /dev/video14      H.264 → rkmpp         MaixCam Pro ──push──┐ │
│   (本地 CSI)        → MJPEG (sw enc)       (192.168.6.196)    │ │
└───────────────────────────────────────────────────────────────┼─┘
                                                                │
┌────────────────────────────┐                                  │
│ Pi5 backend (192.168.6.187)│◀───── WS + REST ──┐              │
│   FastAPI :8765            │                    │              │
│   /api/state /api/ws       │                    │              │
│   devices/scenes/rooms 等  │                    │              │
└────────────────────────────┘                    │              │
                                                   │              │
                                          smart_home 连接          │
```

---

## 板上部署

### 路径

```
/opt/smart_home_slint/
  smart_home                          # aarch64 binary
  assets/MaterialIcons-Regular.otf    # (bundled in binary via slint-build)

/opt/xiaomi-bridge/
  app.py                              # FastAPI entry
  miot_cloud.py                       # sync MIoT cloud client (ported from HA xiaomi_miot)
  login_cli.py                        # interactive login (captcha + 2FA)

/opt/cam-stream/
  cam-mjpeg-server.py                 # 本地 CSI → MJPEG
  maixcam-relay.py                    # RTSP → MJPEG fan-out

/var/lib/xiaomi-bridge/
  session.json                        # MIoT cloud session (service_token)

/etc/systemd/system/
  smart-home.service
  cam-mjpeg.service
  maixcam-relay.service
  xiaomi-bridge.service
  xiaomi-bridge.service.d/secrets.conf    # MI_ACCOUNT_USER/PASS env
```

### 启动

```bash
# 四个服务全部 enabled，开机自启
systemctl status smart-home cam-mjpeg maixcam-relay xiaomi-bridge
```

### 重登米家（service_token 过期时）

```bash
MI_ACCOUNT_USER=<phone> MI_ACCOUNT_PASS=<pw> MI_REGION=cn \
  python3 /opt/xiaomi-bridge/login_cli.py
# 会出图形验证码 (data URL) + 短信 2FA
systemctl restart xiaomi-bridge
```

---

## 开发

### 本地 dev

```bash
cd /home/ysara/work/smart_home_slint
BACKEND_URL=http://192.168.6.187:8765 cargo run
```

### 交叉编译 (给板子)

```bash
# 自动 rsync 到 build server (10.24.79.1:2424 eea/eea) + aarch64 编译
tools/build-remote.sh aarch64

# 或手动
cargo build --release --target aarch64-unknown-linux-gnu
```

### 部署到板子

```bash
scp target/aarch64-unknown-linux-gnu/release/smart_home \
  root@192.168.6.195:/opt/smart_home_slint/smart_home
ssh root@192.168.6.195 systemctl restart smart-home
```

---

## 依赖

### 板上运行时

```
Ubuntu 22.04 aarch64
kernel: 4.19.232 (BSP)
/dev/mpp_service  # Rockchip VPU 驱动
ffmpeg 4.4.2                          # system, 备份
jellyfin-ffmpeg7 7.1.3-5               # HW accel via rkmpp
python3 + fastapi + uvicorn + micloud + python-miio
```

### 构建依赖

```
rust 1.95+
slint 1.16 (bundled fonts, femtovg-gl, linuxkms-noseat backends)
aarch64 sysroot: /opt/sysroot-jammy-arm64 (Ubuntu 22.04 aarch64)
```

---

## 性能调优记录

### Slint UI 加速（2026-04-18）

- `cache-rendering-hint: true` 在 DeviceCard / SecurityPage 等静态子树
  上开 GPU texture 缓存 → 每帧渲染 <15.6ms，命中每个 vblank。
- 性能进化：**18 → 25 → 36 → 50 → 64 fps**。
- 关掉 `cache-rendering-hint` 降到 39fps；加回 62.48fps。

### MaixCam 视频硬件解码（2026-04-23）

- 原：software ffmpeg 4.4.2 → `h264` 软解 + `mjpeg` 软编 = **123% CPU**
- 改：jellyfin-ffmpeg7 + `-hwaccel rkmpp -c:v h264_rkmpp` + SW scale = **20.6% CPU** (6× ↓)
- RGA scale filter 因驱动版本不匹配（librga 1.10.4 vs driver 空）fallback 到 libswscale
- 升级 RGA 驱动可进一步降到 <10% CPU

### 其他关键修

- 两路摄像头独立取消标志，避免 tab 切换泄漏 task
- xiaomi bridge 独立 tick (10s)，脱离 Pi5 WS 的抖动
- 米家 TV LAN `power` keyevent 能替代云 off action（延迟 5ms vs 70ms）
- Slint `MIN_FRAME_GAP=66ms` 限 15fps，足够视觉平滑且挡 GPU 过载

---

## 已知限制

| 问题 | 原因 | 绕过 |
|---|---|---|
| MaixCam stream 间歇 404 | 设备侧 rtmp_live app 未启动 | SSH MaixCam 手动拉起 app |
| 小米电视云不支持开机 | 固件 MIoT spec 只暴露 off action | 物理遥控或 IR 网关 |
| 蜂窝 SIM 上传/下载 6 Mbps cap | 运营商套餐限速 | 换大流量卡 |
| 跨运营商 peering 差 | 移动 ↔ 电信 互联带宽窄 | BBR 已显著改善 |
| MaixCam 冷启动 4s 首帧 | RTSP probe + 等 I-frame | ffmpeg 常驻，避免重启 |
| Slint 1.16 kernel 4.19 无 BBR 模块 | Quectel 魔改 BSP 缺模块 | VPS 单侧 BBR 已大幅受益 |

---

## 归档

- **板上**：`/userdata/smart_home_slint-archive/` (源码 tar + git bundle + 二进制 + unit + README)
- **服务器**：`eea@10.24.79.1:2424:/mnt/backup/ysara/smart_home_slint/`
- **交叉编译树**：`/home/eea/smart_home_slint/` (可直接 `cargo build --release`)
- **远端 MaixCam 接入文档**：`github.com/stongry/2026yiyuan` branch `darken_neko` `maixcam-cloud-push/INTEGRATION_CONTEXT.md`

---

## 目录结构

```
src/
  main.rs       # 入口 + Slint 事件循环 + tokio 运行时 + 所有 UI 回调
  api.rs        # Pi5 HTTP + WebSocket 客户端
  camera.rs     # MJPEG 解码主循环 (primary / cam2 / doorbell 三路)
  xiaomi.rs     # 米家云 + LAN HTTP 混合路由，4 设备 curated list
  icons.rs      # Material Icons code points
  models.rs     # serde 结构 (Pi5 state JSON)
ui/
  main.slint
  theme.slint
  components/
    glass-card.slint
    device-card.slint  sensor-card.slint  room-row.slint
    scene-tile.slint   favorite-tile.slint
    music-card.slint   family-strip.slint
    security-page.slint  (含 CameraTile ×2)
    energy-page.slint    (Flickable 内容)
    lock-screen.slint    (手势 + 天气卡 + 星座)
    tv-remote-dialog.slint   (混合路由按键 + 灰态)
    ac-panel-dialog.slint
    device-detail-dialog.slint
    camera-dialog.slint  doorbell-overlay.slint
    bottom-nav-bar.slint (6 tabs)
    ... etc
  assets/MaterialIcons-Regular.otf
tools/
  build-remote.sh         # 交叉编译 helper
  smart-home.service      # systemd 模板
```
