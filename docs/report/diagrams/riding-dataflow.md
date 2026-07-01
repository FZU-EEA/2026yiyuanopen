## 骑行模式端到端数据流

```mermaid
flowchart LR
    subgraph HELMET["头盔链路 (200helmet / F413+EC200U)"]
        HS["头盔传感器<br/>IMU/GPS/心率/光敏"]
        HB["helmet_ble<br/>GATT 0xFFE1 Notify"]
        HS -->|"KEY:value 行 5Hz"| HB
    end

    subgraph RADAR["雷达链路 (RK3588 全向雷达)"]
        VLP["VLP-16 LiDAR<br/>UDP 6699 1206B/包"]
        RK["RK3588<br/>RKNN PointPillars+跟踪"]
        RB["ar_radar BLE 外设<br/>Notify …0006"]
        VLP -->|"az/100° dist×0.002m"| RK
        RK -->|"RADAR:fid,bearing,dist 10Hz"| RB
    end

    subgraph GLOVE["手套链路 (FCM360W glove_L/R)"]
        GS["flex×5 + MPU6500 IMU"]
        GF["FCM360 逐指判定<br/>40B 帧 SOF/CRC8/EOF"]
        GB["glove BLE Notify<br/>…0002"]
        GS -->|"bend[5]+IMU"| GF
        GF -->|"信封帧 ≤50Hz"| GB
    end

    HUB["ar-ble-hub (A7Z)<br/>独占 hci0 唯一 central<br/>裸 L2CAP ATT 三路汇聚"]

    HB -->|"BLE L2CAP"| HUB
    RB -->|"BLE 裸连订阅"| HUB
    GB -->|"BLE L2CAP"| HUB

    SOCK["/run/ar-helmet.sock<br/>broadcast"]
    HUB -->|"头盔/雷达遥测转发"| SOCK

    HUD["ar-hud-slint (A7Z)<br/>Slint 软件光栅 1920×1080"]
    SOCK -->|"unix socket 消费"| HUD

    HUB -->|"雷达帧驱动"| RING["OmniThreatRingV2<br/>12扇告警环 <40m 临界"]
    RING --> HUD

    SOLVE["GestureSolver+RollSolver<br/>calib 归一化 0..1000"]
    HUB -->|"手套帧解算"| SOLVE
    SOLVE -->|"击键"| UINPUT["/dev/uinput 虚拟键盘"]
    UINPUT -->|"Space/Esc/Enter/←/→"| HUD
    SOLVE -->|"Victory 手势"| ARB["ModeArbiter<br/>骑行↔家居仲裁"]
    ARB -->|"systemctl 切换"| HUD
    ARB -.->|"家居模式"| HOME["smart-home / 家居控制"]

    GLASS["AR 眼镜<br/>USB-C DP Alt 输出"]
    HUD -->|"X11 全屏渲染"| GLASS
```

本图串起骑行模式的三条真实数据链路并汇入 AR HUD。头盔链路：200helmet(F413+EC200U)采集 IMU/GPS/心率经 helmet_ble 的 GATT 0xFFE1 以 `KEY:value` 行 5Hz Notify 上报。雷达链路：VLP-16 激光雷达经 UDP 6699 送入 RK3588 跑 RKNN PointPillars 检测跟踪，归约为方位×距离，做成 ar_radar BLE 外设以 10Hz 推送 `RADAR:` 威胁行。手套链路：FCM360W(glove_L/R)读 5 路弯曲+MPU6500 IMU，逐指判定下沉到固件后打包 40B 自校验帧(SOF 0xAB/CRC8/EOF 0x5A)经 BLE Notify 上报。三路统一汇入 A7Z 上独占 hci0 的唯一 BLE central——ar-ble-hub，它用裸 L2CAP ATT 同时持三条链：头盔/雷达遥测经 `/run/ar-helmet.sock` 广播给 ar-hud-slint 渲染并驱动 OmniThreatRingV2 全向告警环(<40m 临界)；手套帧经 GestureSolver/RollSolver 用 calib 归一化解算成手势，注入 /dev/uinput 虚拟键盘操控 HUD，Victory 手势触发 ModeArbiter 在骑行/家居模式间仲裁切换。最终 ar-hud-slint 以 Slint 软件光栅在 X11 全屏渲染 1920×1080 战术 HUD，经 USB-C DP Alt 输出到 AR 眼镜。
