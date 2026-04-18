# ⚠️ DEPRECATED — Flutter UI 已过时

**日期**: 2026-04-18
**替代项目**: [`smart-home-slint/`](../smart-home-slint/)

此目录包含 Flutter + flutter-pi 实现的智能家居 UI，**已停止维护**。

## 为什么过时

Flutter on Mali G52 实测性能不足：
- Gaussian blur / drop-shadow 在 Mali G52 上 fill-rate 代价很高
- 多层透明卡片叠加导致 overdraw 严重
- flutter-pi 的 atomic commit 链路无法稳定命中 64Hz vblank

全量重写到 Rust + Slint 1.16 + FemtoVG OpenGL ES 2.0 后：
- 实测 62.97fps 平均（64Hz 面板硬件上限）
- CPU 12% 空闲
- 内存 ~105MB（原 Flutter 约 180MB）
- 所有静态子树通过 `cache-rendering-hint: true` 缓存到 GPU 纹理

## 继任项目

请使用 [`smart-home-slint/`](../smart-home-slint/)：
- 100% 功能对齐（5 Tab + 12 对话框 + 锁屏 + 门铃覆盖层）
- UI/主题/布局 1:1 还原 Flutter 原设计（Material Icons 字体打包、iOS 暖色 pastel 主题）
- 后端兼容：同一套 Pi5 FastAPI `/api/*` + `/api/ws`，未改动
- 板上 systemd 服务：`smart-home.service`（替代原 flutter-pi 启动方式）

## 历史价值

此目录保留作为：
- 设计参考（theme.dart 的 AppColors / AppMetrics 是 Slint 主题的 source of truth）
- 后端接口契约参考（api.dart 的 wire 格式）
- 不再接受 PR、不再发布新版本
