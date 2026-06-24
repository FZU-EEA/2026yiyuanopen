# rk3588-radar — RK3588 BLE 雷达生产端（AR HUD 威胁环数据源）

骑行 AR HUD（`a7z_ar/ar-hud-slint`）威胁环的**真实雷达数据**来自这台 RK3588。
本目录是从 3588（Embedfire LubanCat-5 / RK3588，内核 6.1，登录 `cat`）抓取的
**部署中雷达管线源码 + 模型/参数**快照（2026-06-24）。

## 端到端管线

```
VLP-16 LiDAR ──UDP 6699──> edge_sender.py ──UDP 127.0.0.1:9099──> ar_radar_ble_real.py
   (eth1)                  (RKNN PointPillars 车辆检测                (BLE 外设, GAP 名 ar_radar,
                            + 几何法 电动车/行人/货车,                  Notify 特征 …0006)
                            同时上传云 114.66.31.212)                       │ BLE Notify
                                                                            ▼
                                                          A7Z ar-ble-hub ──/run/ar-helmet.sock──> ar-hud 威胁环
```

帧格式：`RADAR:<帧号>,<方位角deg>,<距离m>,<类型>\n`，类型 0=车 1=电动车 2=行人 3=货车；
无目标时 ~2Hz 发 `RADAR_OK:1` 心跳。BLE 服务 UUID `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005`，Notify 特征 `…0006`。

## 文件

- `edge_sender.py` — 主生产者：VLP-16 解码 + RKNN PointPillars(裁剪FP16，多旋转覆盖360°) + 几何分类 + 跟踪，推 UDP 9099(给 BLE) 并上传云。`edge_sender_c.py` 为变体。
- `pp_crop_fp16.rknn` / `pp_crop_params.npz` — PointPillars 模型与体素化/anchor 参数（edge_sender 直接加载）。
- `ble_test/ar_radar_ble_real.py` — BLE 外设，把 UDP 9099 的检测转成 `RADAR:` 行经 BLE Notify 推出。`ar_radar_ble_min.py` 为烟雾/假数据版；`diag*.py` 诊断。
- `lidar/` — VLP-16 网络/上电/性能脚本（`setup_lidar.sh`、`lidar-eth1-up.sh`、`net-watch.sh` 等）+ `udprx.py`/`decode_board.py` 解码助手。
- `systemd/` — 板上 `/etc/systemd/system/` 的相关 unit（`ar-radar-real.service` 开机自启跑 edge_sender+BLE；lidar/net-watch）。

## 与 A7Z 对接的关键坑（已解决，记录备查）

- A7Z 用 **raw-L2CAP ATT** 连接（无 GATT 服务端），3588 的 BlueZ 默认会反向发现连入设备、发 Exchange MTU 请求等不到回应 → **30s ATT 超时主动断**（每~30s 掉一次）。
  **修复（3588 侧，板上 `/etc/bluetooth/main.conf`，不在本快照）**：`ReverseServiceDiscovery = false`，`systemctl restart bluetooth && systemctl restart ar-radar-real`。
- 详见仓库记忆 `a7z-radar-ble-pipeline`。

## 未包含

- `road1.pcap`（replay 回放数据，大；live 模式不需要）；RKNN 模型**开发/转换/调试脚本**（rk_*.py 等）；3588 上的无关项目与私有文件。

> 注：这是只读快照用于归档与复现，不是从这里部署。改动后需同步回 3588 `/home/cat/`。
