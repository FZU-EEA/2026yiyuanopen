## 智能家居网关数据流

```mermaid
flowchart LR
    subgraph A7Z["A7Z 居家 UI (smart_home_slint_a7z)"]
        UI["Rust+Slint 软渲染中控<br/>WiFi client 192.168.3.203"]
    end

    subgraph GW["qsm368 网关 (QSM368ZP / RK3568)"]
        API["FastAPI 后端 :8765<br/>0.0.0.0 生产 192.168.3.199"]
        STORE["StateStore 唯一真源<br/>state.json 原子持久化"]
        MQ["mosquitto Broker :1883<br/>192.168.3.200"]
    end

    subgraph AND["Android 配套 App (OPTIC)"]
        APP["Kotlin/Compose<br/>MQTT5 + BLE"]
    end

    subgraph DEV["设备 / 传感"]
        LAMP["DSLamp 台灯<br/>lamp/+/state · lamp/SUF/cmd"]
        MIOT["米家 MIoT 云桥 :8088"]
        EC["EC200U 4G 传感<br/>/data/latest · /latest"]
        CAM["MJPEG 摄像头 :8090"]
    end

    UI -- "GET /api/ar/snapshot (Bearer token)" --> API
    UI -- "WS /api/ar/ws?token= 投影帧" --> API
    UI -- "POST /api/ar/control op=scene/device" --> API
    API -- "inventory+hello+device_changed/telemetry/alert" --> UI

    APP -- "订 optic/snapshot(QoS1)+optic/delta(QoS0)" --> MQ
    APP -- "发 optic/cmd/scene 场景切换" --> MQ
    APP -. "BLE 配网/HUD 遥控" .-> UI
    MQ <--> API

    API <--> STORE
    STORE -- "device_update 广播全 WS 订阅者" --> API

    STORE -- "lamp/SUF/cmd (QoS0)" --> LAMP
    LAMP -- "lamp/+/state retained → lamps_update" --> STORE
    STORE <-- "prop/get·prop/set·action" --> MIOT
    EC -- "2s 轮询 → ec_metrics/asr_update" --> STORE
    CAM -- "multipart MJPEG 15fps" --> UI
```

网关采用前后端分离架构：qsm368zp(RK3568) 上的 FastAPI 后端独占 MQTT/米家/EC200U 并作为唯一真源(StateStore)，对内本机 UI 与设备联动，对外向 A7Z 居家 UI 投影瘦身的 /api/ar/* 接口。A7Z 居家 UI 作为 WiFi 客户端，用 Bearer/`?token=` 鉴权，经 GET /api/ar/snapshot 拉全量快照、WS /api/ar/ws 收 inventory+hello 及 device_changed/telemetry/alert 投影帧、POST /api/ar/control 回落同一 StateStore 下发控制。Android 配套 App 走另一条链路：通过网关 mosquitto broker(192.168.3.200:1883) 订阅 optic/snapshot+optic/delta 并发布 optic/cmd/scene 控场景，同时可用 BLE 给 A7Z 配网与遥控 HUD。任一入口的写操作最终都汇聚到 StateStore，经 device_update 广播给所有订阅者并驱动真实 DSLamp/米家/EC200U 设备，实现多端一致的家居控制。
