## RK3588 全向雷达处理管线

```mermaid
flowchart TB
    VLP["VLP-16 16线激光雷达<br/>UDP :6699 / 1206B包 / 头0xFFEE"]

    subgraph RK["RK3588 生产端 (LubanCat-5, 内核6.1)"]
        RECV["live_recv<br/>按方位角回绕切一整圈 raw blob"]
        DEC["decode_xyzr 点云解码<br/>方位=az/100°<br/>距离=dist×0.002m<br/>俯仰=OMEGA 16线 / d>0.5m 过滤"]
        VOX["voxelize 体素化 (libvoxelize.so)<br/>vx=vy=0.16 / zoff=-1.0 / MAXP=32"]
        RKNN["RKNN PointPillars 推理<br/>pp_crop_fp16.rknn + params.npz<br/>双旋转 _rot_infer / 3核NPU core_mask 1·2·4 / SCORE=0.20"]
        GEO["geo_worker 几何检测<br/>电动车 / 货车 / 行人 (并行)"]
        MERGE["merge_cars + car_ok 出车检"]
        TRK["tracker 贪心最近邻跟踪<br/>放行 n>=3 且 age<=2"]
        REDUCE["方位×距离×类型 归约<br/>bearing=(az-az0)%360 / 12扇×30°<br/>类型 car0·ebike1·ped2·truck3"]
        EDGE["edge 本机汇聚<br/>UDP 127.0.0.1:9099 JSON [{c,x,y}]"]
        BLEP["ar_radar_ble_real.py<br/>批成 RADAR:<fid>,<bearing>,<dist>,<type> 行"]
    end

    subgraph GATT["BLE 外设 ar_radar (bluez-peripheral)"]
        NOTIFY["GATT Notify 特征 …0006<br/>svc …0005 / 成员 …0000<br/>威胁帧 10Hz + RADAR_OK 心跳 ≥2Hz"]
    end

    CLOUD["云端旁路<br/>TCP 114.66.31.212:8096<br/>zlib压缩 struct '>II'"]

    subgraph A7Z["A7Z 消费端 192.168.3.203 (AIC8800 裸L2CAP)"]
        SUB["按名 ar_radar 裸 L2CAP 连接订阅<br/>写CCCD 0x0001 开 Notify"]
        HUD["ar-hud OmniThreatRingV2<br/>12扇威胁环 / <40m CRITICAL"]
    end

    VLP -->|"eth1 广播 1206B"| RECV
    RECV --> DEC --> VOX --> RKNN
    DEC --> GEO
    RKNN --> MERGE --> TRK
    GEO --> TRK
    TRK --> REDUCE --> EDGE
    EDGE -->|"确认目标 JSON"| BLEP
    EDGE -.->|"压缩上云"| CLOUD
    BLEP --> NOTIFY
    NOTIFY -->|"BLE GATT Notify"| SUB
    SUB -->|"/run/ar-helmet.sock RADAR分支"| HUD
```

雷达处理管线以 Velodyne VLP-16 激光雷达为源，经 eth1 以 UDP 6699 端口广播 1206 字节点云包（帧头 0xFFEE）。RK3588 生产端先按方位角回绕切出一整圈原始数据，再 decode_xyzr 解码为三维点云（方位 az/100 度、距离 dist×0.002 米、俯仰取 OMEGA 16 线表、d>0.5m 过滤）。点云经 libvoxelize.so C 扩展做 PointPillars 体素化（vx=vy=0.16、zoff=-1.0、MAXP=32）后送 pp_crop_fp16.rknn 模型跨 3 核 NPU 双旋转推理出车检；同时 geo_worker 并行几何法出电动车/货车/行人。检测结果经贪心最近邻 tracker（n>=3 且 age<=2 才放行）确认后，归约为方位×距离×类型帧（bearing=(az-az0)%360、12 扇 30°），本机经 UDP 127.0.0.1:9099 汇聚到 BLE 外设，批成 RADAR: 行以 GATT Notify（特征 …0006、服务 …0005）10Hz 推送加 RADAR_OK 心跳 ≥2Hz；A7Z 端 AIC8800 用裸 L2CAP 按名 ar_radar 连接订阅，经 /run/ar-helmet.sock 驱动 ar-hud OmniThreatRingV2 全向威胁环。检测结果另有一路 zlib 压缩经 TCP 8096 旁路上云。
