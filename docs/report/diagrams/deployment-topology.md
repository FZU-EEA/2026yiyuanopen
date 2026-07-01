## 部署与网络地址拓扑

```mermaid
flowchart TB
  subgraph DEV["开发主机 (Windows PowerShell)"]
    PUSH["部署脚本<br/>push_mode_switcher.py / deploy_arhud.py<br/>patch_dtb_bugs23.py / deploy_f413.py / deploy.py<br/>(paramiko SSH·SFTP / 串口 raw-REPL)"]
  end

  subgraph LAN["局域网 192.168.3.0/24"]
    subgraph A7Z["A7Z 主控 192.168.3.203 (wlan0)"]
      A7Z_SVC["systemd 服务<br/>ar-hud.service / smart-home.service<br/>ar-glove.service(ar-ble-hub, 独占 hci0)<br/>ar-mode-switcher.service"]
      A7Z_SOCK["/run/ar-helmet.sock<br/>UDP 雷达 6691 / SUB 6692"]
    end

    subgraph GW["网关 qsm368zp 192.168.3.199:8765"]
      GW_BE["FastAPI 后端 (唯一真源)<br/>REST /api/* + WS /api/ws + /api/ar/ws"]
      GW_MQTT["mosquitto MQTT :1883"]
    end

    subgraph RK["RK3588 全向雷达网关 (.199 网段, eth0)"]
      RK_SVC["ar_radar_ble_real.py (systemd)<br/>VLP-16 UDP 6699 → RKNN → BLE ar_radar"]
    end
  end

  subgraph CLOUD["语音服务器 生产机 114.66.31.212"]
    XZ["xiaozhi.service (systemd)<br/>WSS :8000 语音 / HTTP·API :8003 (KWS·VAD 调音台)"]
    HELMET_SRV["头盔云端<br/>TCP :9001 CSV 遥测 / HTTP :5000 音频上传"]
    RADAR_SRV["雷达上云<br/>TCP :8096 帧 / HTTP :8095 录制控制"]
    FRP["FRP 隧道 + 反向 SSH :9022"]
    GPU["RTX 5090 (自建监控线, 已弃)"]
  end

  subgraph CELL["蜂窝设备 (4G)"]
    EC800M["EC800M 语音助手 小远<br/>OVKWS 本机唤醒 + Opus 流"]
    HELMET["头盔 F413ZH + EC200U<br/>200helmet BLE / GNSS / 1Hz CSV"]
  end

  PUSH -->|"SFTP 192.168.3.203"| A7Z_SVC
  PUSH -->|"串口 COM40 raw-REPL"| HELMET
  PUSH -->|"SSH deploy.py"| XZ

  A7Z_SVC <-->|"BLE hci0<br/>手套/头盔/雷达"| A7Z_SOCK
  A7Z_SVC -->|"GATEWAY_URL http://192.168.3.199:8765<br/>REST + WS(token)"| GW_BE
  RK_SVC -->|"BLE Notify ar_radar<br/>裸 L2CAP"| A7Z_SOCK
  RK_SVC -->|"备选 WiFi UDP 6691/6692"| A7Z_SOCK
  GW_BE <--> GW_MQTT

  RK_SVC -->|"4G(EC200A) TCP 8096 上云<br/>反向 SSH 9022"| RADAR_SRV
  EC800M -->|"4G WSS ws://114.66.31.212:8000"| XZ
  HELMET -->|"4G TCP 114.66.31.212:9001<br/>HTTP :5000/upload"| HELMET_SRV
  FRP -.->|"内网穿透"| XZ

  classDef lan fill:#0b3d2e,stroke:#7df5b4,color:#e6fff2;
  classDef cloud fill:#1a2a4d,stroke:#7be3ff,color:#eaf6ff;
  classDef dev fill:#3d2a0b,stroke:#ffd166,color:#fff7e6;
  classDef cell fill:#3d0b2a,stroke:#ff7a7a,color:#ffe6f0;
  class A7Z_SVC,A7Z_SOCK,GW_BE,GW_MQTT,RK_SVC lan;
  class XZ,HELMET_SRV,RADAR_SRV,FRP,GPU cloud;
  class PUSH dev;
  class EC800M,HELMET cell;
```

本图给出「智能骑行头盔 + AR 眼镜融合系统」的部署与网络地址拓扑。局域网 192.168.3.0/24 内以 A7Z 主控(192.168.3.203, wlan0)为 AR 显示与 BLE 中枢，独占 hci0 汇聚手套/头盔/雷达三路，通过 /run/ar-helmet.sock 与 UDP 6691/6692 分发数据，并以 GATEWAY_URL http://192.168.3.199:8765 访问 qsm368zp 网关的 FastAPI 后端(唯一真源, REST + WS + MQTT :1883)。RK3588 全向雷达网关在同网段把 VLP-16(UDP 6699)推理为威胁帧，经裸 L2CAP BLE(或备选 WiFi UDP)喂给 A7Z。公网侧生产机 114.66.31.212 运行 xiaozhi.service，对外开放语音 WSS :8000、KWS/VAD 调音台与外部 API :8003、头盔遥测 TCP :9001 与音频 HTTP :5000、雷达上云 TCP :8096 / HTTP :8095，并以 FRP 隧道 + 反向 SSH :9022 打通内网(RTX5090 自建监控线已弃)。EC800M 语音助手与 F413ZH+EC200U 头盔经 4G 蜂窝直连生产机；开发主机通过 push_*.py / deploy_*.py 脚本以 SFTP/SSH/串口向 A7Z、头盔与语音服务器分发固件与二进制。
