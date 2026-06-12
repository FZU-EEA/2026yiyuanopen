# smart-home-slint — QSM368ZP 网关本机智能家居 UI

Rust + Slint 重写的智能家居中控 UI，跑在 QSM368ZP-WF（RK3568, Mali G52）网关板
本机屏幕上，64Hz LVDS 面板实测 **62.97 fps** 平均（继任已弃用的 Flutter 版
`smart-home-ui/`，对比数据见其 `DEPRECATED.md`）。

## 为什么用 Slint

Flutter 在 Mali G52 + A55 组合上 CPU 受限（弱 CPU 上的 Skia 命令生成、每帧多次
树遍历、Dart GC 停顿）。Slint 把声明式 UI 编译成细粒度响应式绑定 + 扁平
scene graph，同一块板子从 ~20fps 提到贴满面板上限。

## 架构（Phase 8，前后端分离）

UI **只**和同板的 FastAPI 后端（[`smart-home-backend/`](../smart-home-backend/)，
`127.0.0.1:8765`）通信；mosquitto / NetworkManager / BlueZ / MIoT / EC200U
轮询全部归后端独占。

> 注意：`src/main.rs` 里的 `DEFAULT_BACKEND` 常量仍是早期 Pi5 开发期的
> `192.168.6.187:8765`，**部署时由 service 文件的 `BACKEND_URL=127.0.0.1:8765`
> 覆盖**，裸跑 `cargo run` 需自行设 `BACKEND_URL`。

## 布局

```
src/
  main.rs       入口、事件循环、状态桥
  api.rs        HTTP + WebSocket 客户端
  models.rs     /api/state JSON 的 serde 结构
  camera.rs     MJPEG 摄像头流解码
  icons.rs      Material Icons 字形映射
ui/             main.slint + theme.slint + components/
tools/
  smart-home.service   systemd 单元（linuxkms-femtovg, KMS_ROTATION=90）
  mali-perf.conf       Mali G52 governor 锁频（→ /etc/tmpfiles.d/，否则掉到 ~50fps）
  build-remote.sh      远程构建脚本
MIGRATION_PLAN.md / -v2.md   移植阶段记录
```

## 部署

部署在网关 `/opt/smart_home_slint/`，`Restart=always`，日志
`/var/log/smart_home.log`。要点（详见 `tools/smart-home.service` 内注释）：

- 后端环境变量（MQTT_BROKER、XIAOMI_BRIDGE_URL、SENSOR_URL 等）**已迁入
  Python 后端**，不要加回 UI 单元。
- `Conflicts=gt911-touch.service` — Slint 直接读输入设备，与
  [`touch-driver/`](../touch-driver/) 的 uinput 注入互斥。
- 记得拷 `tools/mali-perf.conf` 到 `/etc/tmpfiles.d/`。

## 相关项目

- 前身（Flutter，已弃用）：`smart-home-ui/`
- A7Z 眼镜端客户端变体：`a7z_ar/smart_home_slint_a7z/`（X11/winit，远程连本后端）
- 冲刺期 scratch 副本（冻结）：`new/`
