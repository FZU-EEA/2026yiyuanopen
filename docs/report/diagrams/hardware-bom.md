## 硬件分层 / BOM 总览

```mermaid
flowchart TB
  subgraph A7Z["A7Z 显示 / BLE 中枢 (Cubie A7Z · Allwinner A733 · aarch64)"]
    A1["Radxa Cubie A7Z 主控<br/>8核 big.LITTLE + IMG BXM GPU"]
    A2["USB-C DP Alt 光波导<br/>AR 眼镜 1920x1080"]
    A3["ET7304 TypeC PD/TCPC<br/>I2C 0x4e"]
    A4["AIC8800D80 BLE 5.4<br/>hci0 唯一 central"]
    A1 --> A2
    A1 --> A3
    A1 --> A4
  end

  subgraph RK["RK3588 全向雷达 (LubanCat-5)"]
    R1["RK3588 + 3核 NPU<br/>RKNN PointPillars"]
    R2["Velodyne VLP-16 LiDAR<br/>16线 UDP 6699"]
    R3["EC200A 4G 模组"]
    R2 --> R1
    R1 --> R3
  end

  subgraph HELM["头盔主机 (NUCLEO-F413ZH + UniKnect Gen1-PRO)"]
    H1["STM32F413ZH<br/>定制 MicroPython"]
    H2["EC200U 4G 模组"]
    H3["AHT20 温湿度 0x38"]
    H4["LIS2DH12 G-Sensor 0x19"]
    H5["MAX30105/30102 心率 0x57"]
    H6["GL5528 光敏 ADC PC5"]
    H7["WS2812 转向灯条 PG8"]
    H8["PF6 PWM 头照灯"]
    H1 --> H2
    H1 --> H3
    H1 --> H4
    H1 --> H5
    H1 --> H6
    H1 --> H7
    H1 --> H8
  end

  subgraph GLV["双手手套 (FCM360W)"]
    G1["FCM360W / ECR6600F<br/>WiFi6 + BLE5"]
    G2["ADS1115 4路 ADC 0x48"]
    G3["MPU6050/6500 IMU 0x68"]
    G4["压感/弯曲 5路传感"]
    G5["CH342 双口 USB转串"]
    G2 --> G1
    G3 --> G1
    G4 --> G2
    G1 --> G5
  end

  subgraph GW["网关中控 (QSM368ZP · RK3568)"]
    W1["RK3568 + Mali G52<br/>FastAPI 8765"]
    W2["GT911 触摸控制器"]
    W3["RTL8821CS WiFi5/BT4.1"]
    W4["EC200A 4G 模组"]
    W1 --> W2
    W1 --> W3
    W1 --> W4
  end

  subgraph VOC["语音助手 (EC800M-CNLE)"]
    V1["EC800M-CN-LE 4G Cat.1<br/>OVKWS 本机唤醒"]
    V2["MIC 拾音"]
    V3["喇叭 + PA 功放 GPIO33"]
    V2 --> V1
    V1 --> V3
  end

  HELM -->|"BLE 200helmet 遥测<br/>0xFFE1 KEY:value"| A4
  GLV -->|"BLE 40B 帧<br/>SOF/CRC8 手势"| A4
  RK -->|"BLE ar_radar<br/>RADAR: 威胁行"| A4
  A4 -->|"/run/ar-helmet.sock"| A1
  GW -->|"WiFi HTTP/WS<br/>/api/ar/*"| A1
  VOC -->|"WSS Opus 流<br/>114.66.31.212:8000"| CLOUD["自建小智服务端<br/>SenseVoice / DeepSeek / TTS"]
  RK -.->|"TCP 8096 压缩上云"| CLOUD
  HELM -.->|"4G TCP 9001 CSV"| CLOUD
```

本图按运行平台把整套「智能骑行头盔 + AR 眼镜融合系统」的硬件分为六层。A7Z(Cubie A7Z, Allwinner A733)是显示与 BLE 汇聚核心, 经 USB-C DP Alt 驱动光波导 AR 眼镜, 并以 AIC8800D80 独占 hci0 作为唯一 BLE central; RK3588 把 VLP-16 激光雷达点云跑 RKNN 归约成威胁行; 头盔主机(NUCLEO-F413ZH + UniKnect Gen1-PRO)集成 EC200U 4G、温湿度/加速度/心率/光敏传感与 WS2812 转向灯、PF6 头照灯; 双手手套(FCM360W + ADS1115 + MPU6050 + 压感 + CH342)采集弯曲/压感与 IMU; 网关中控(QSM368ZP/RK3568 + GT911 + RTL8821CS + EC200A)跑家居后端; EC800M-CNLE 承载 4G 蜂窝语音。实线为板间实时数据流(头盔/手套/雷达三路 BLE 汇入 A7Z, 再经 unix socket 送 HUD; 网关走 WiFi HTTP/WS), 虚线为向云端的旁路上报。
