## 系统总架构图

```mermaid
flowchart TB
    subgraph CLOUD["云端 114.66.31.212"]
        VOICE_SRV["小智语音服务端<br/>WSS:8000 SenseVoice/DeepSeek/火山TTS<br/>调音台/API :8003 :8095"]
        RADAR_CLOUD["雷达上云 TCP:8096<br/>zlib 帧旁路"]
    end

    subgraph WIFI["WiFi 数据平面 192.168.3.0/24"]
        subgraph A7Z["A7Z AR 眼镜端 (Radxa Cubie A7Z · 唯一 BLE central)<br/>192.168.3.203"]
            ARHUD["ar-hud-slint<br/>骑行 V2 战术 HUD<br/>1920×1080 软光栅→AR眼镜"]
            SMARTUI["smart_home_slint_a7z<br/>居家中控 UI"]
            HUB["ar-ble-hub<br/>裸 L2CAP 三路汇聚<br/>手势解算→/dev/uinput"]
            SWITCH["ar-mode-switcher<br/>骑行↔居家 仲裁"]
            SOCK["/run/ar-helmet.sock"]
        end

        subgraph GW["RK3568 家居网关 (QSM368ZP-WF)<br/>192.168.3.199:8765"]
            BACKEND["FastAPI 后端<br/>唯一真源 MQTT/MIoT/BT"]
            GWUI["网关本机 Slint UI"]
            MQTT["mosquitto :1883"]
        end

        subgraph VOICEDEV["EC800M 4G 语音端「小远」"]
            EC800M["OVKWS 本机唤醒<br/>opus 流式 + 基站/IP定位"]
        end
    end

    subgraph BLE["BLE 平面 (A7Z hci0 独占 central)"]
        HELMET["头盔主机 F413+EC200U<br/>200helmet svc 0xFFE0<br/>遥测 0xFFE1 / 灯控 0xFFE2"]
        RADAR["RK3588 全向雷达<br/>ar_radar svc …0005<br/>VLP-16→RKNN PointPillars"]
        GLOVE["FCM360W 手套 glove_L/R<br/>00:9C:17:26:50:D0<br/>40B 帧 5指+IMU svc …0001"]
        HOMEBLE["网关 qsm368_home<br/>svc …0000 弱广播"]
    end

    LIDAR["Velodyne VLP-16 LiDAR<br/>UDP:6699"]

    %% BLE 平面链路
    GLOVE -- "notify …0002 手势帧" --> HUB
    HELMET -- "notify 0xFFE1 KEY:value 遥测" --> HUB
    RADAR -- "notify …0006 RADAR: 威胁行" --> HUB
    LIDAR -- "点云 1206B/包" --> RADAR
    HOMEBLE -. "GAP 名扫描(弱)" .-> SWITCH

    %% A7Z 内部数据流
    HUB -- "遥测/雷达广播" --> SOCK
    SOCK --> ARHUD
    HUB -- "uinput 击键 + Victory 仲裁" --> SWITCH
    SWITCH -- "systemctl 起停" --> ARHUD
    SWITCH -- "systemctl 起停" --> SMARTUI

    %% WiFi 数据平面链路
    ARHUD -- "GET /api/ar/snapshot · WS /api/ar/ws" --> BACKEND
    SMARTUI -- "WS /api/ar/ws · POST /api/ar/control" --> BACKEND
    BACKEND <--> MQTT
    BACKEND --> GWUI
    RADAR -. "备选 UDP 单播 6691/6692" .-> ARHUD

    %% 云端链路
    EC800M -- "WSS opus 上下行" --> VOICE_SRV
    RADAR -- "TCP 帧旁路上云" --> RADAR_CLOUD
    HELMET -- "EC200U 4G TCP:9001 CSV 遥测" --> RADAR_CLOUD
```

融合系统采用「A7Z 为核心、双通信平面」的顶层架构。左右两大平面：BLE 平面上 A7Z(Cubie A7Z)以 hci0 独占的唯一 central 身份，用裸 L2CAP ATT 同时汇聚 FCM360W 手套(手势帧)、F413 头盔(200helmet 遥测/灯控)与 RK3588 全向雷达(ar_radar 威胁行，其上游为 VLP-16 激光雷达点云经 RKNN PointPillars 检测)三条链路；ar-ble-hub 将手套帧解算成手势注入 /dev/uinput，并把头盔/雷达帧经 /run/ar-helmet.sock 广播给 ar-hud 骑行 HUD 渲染到 AR 眼镜。WiFi 数据平面(192.168.3.0/24)上，A7Z 的骑行/居家两套 UI 通过 /api/ar/* REST+WS 访问 RK3568 家居网关(QSM368ZP-WF, 192.168.3.199:8765)这一唯一真源，网关内部独占 MQTT/MIoT/蓝牙；ar-mode-switcher 依据近场 BLE 与家庭 WiFi 迟滞仲裁骑行↔居家模式并 systemctl 起停对应 UI。云端(114.66.31.212)承载 EC800M 4G 语音端「小远」的小智服务链(WSS opus 流式 ASR/LLM/TTS)、RK3588 雷达旁路上云与头盔 EC200U 的 4G TCP 遥测上行。
