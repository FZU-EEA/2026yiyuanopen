## 手套手势识别与控制管线

```mermaid
flowchart TD
  subgraph GLOVE["FCM360W 手套 (ECR6600F · C 固件)"]
    ADS["ADS1115×4 (I2C 0x48)<br/>+ 板载 AUX ADC (GPIO14)"]
    IMU["MPU6050/6500 IMU<br/>(I2C 0x68 burst 0x3B)"]
    BEND["5 路弯曲 / 压感通道"]
    NORM["judge_norm 归一化 0..1000<br/>(open→0 / fist→1000)"]
    SCH["Schmitt 滞回判定<br/>进 575 / 出 425 · 逐指布尔"]
    MAP["finger_map 落位 thumb..pinky<br/>bend[i]=0/1000"]
    PACK["打包 28/40B 帧<br/>SOF 0xAB · LEN · payload · CRC8 · EOF 0x5A"]
    FLOW["双重流控<br/>信用 2 帧 + 25ms 地板 (≤40Hz)"]
  end

  ADS --> BEND
  BEND --> NORM
  NORM --> SCH
  SCH --> MAP
  MAP --> PACK
  IMU -->|原始 accel/gyro 直传| PACK
  PACK --> FLOW
  FLOW -->|BLE Notify 特征 ...0002| BLECH["BLE 输入特征<br/>5c8e7a00-...-9d6f5b3a0002"]

  BLECH -->|裸 L2CAP ATT Notify 0x1b| HUB

  subgraph HUB["A7Z ar-ble-hub (唯一 BLE central · hci0)"]
    RX["帧接收 buf[3..]"]
    CRC{"CRC-8/SMBUS<br/>校验 (poly 0x07)"}
    CALIB["Calib.norm 归一化<br/>clamp((raw-open)*1000/(fist-open))"]
    GEST["GestureSolver 分类<br/>open<250 / fist>700<br/>pinch / victory · 稳定 N 帧"]
    ROLL["RollSolver 腕滚<br/>quat → STEP_RAD 0.20"]
    SINK["KeySink → /dev/uinput"]
  end

  RX --> CRC
  CRC -->|失败整帧丢弃| DROP["丢弃"]
  CRC -->|通过| CALIB
  CALIB --> GEST
  CALIB --> ROLL
  GEST --> SINK
  ROLL --> SINK

  SINK -->|"Open→SPACE 57"| UI["当前 UI (X11 FocusScope)"]
  SINK -->|"Pinch/Tap→ENTER 28"| UI
  SINK -->|"Fist→ESC 1"| UI
  SINK -->|"roll± → Left 105 / Right 106"| UI
  GEST -->|Victory 手势| ARB["ModeArbiter<br/>骑行↔家居 粘性锁"]
  ARB -->|systemctl 切换| MODE["ar-hud.service ↔ smart-home.service"]

  subgraph CAL["glove_calib 校准回路 (一次性引导)"]
    C1["采集: 张开 / 逐指握拳 / 水平"]
    C2["写 /etc/ar-glove/calib.json<br/>open[5] · fist[5] · imu_level[3]"]
  end

  BLECH -.-> C1
  C1 --> C2
  C2 -.->|mtime 热重载| CALIB
```

说明: 该图刻画从 FCM360W(ECR6600F) 智能手套到 A7Z ar-ble-hub 的端到端手势识别与控制链路。手套端由 ADS1115×4(I2C 0x48) 加板载 AUX ADC(GPIO14) 采集 5 路弯曲/压感, MPU6050/6500(I2C 0x68) 采 IMU; C 固件把逐指判定下沉到板上, 经 judge_norm 归一化(0..1000) 与 Schmitt 滞回(进 575/出 425) 得到逐指布尔, 再按 finger_map 落位并打包成含 SOF 0xAB / LEN / CRC8 / EOF 0x5A 的 28/40 字节帧, 经双重流控(信用 2 帧 + 25ms 地板) 由 BLE Notify(特征 ...0002) 上报。A7Z 侧 ar-ble-hub 作为唯一 BLE central 走裸 L2CAP ATT 收帧, CRC-8/SMBUS 校验后经 Calib.norm 归一化, 交 GestureSolver 分类(open<250/fist>700/pinch/victory) 与 RollSolver 解算腕滚, 最终经 KeySink 注入 /dev/uinput 虚拟键盘(Open→SPACE、Pinch/Tap→ENTER、Fist→ESC、腕滚±→Left/Right) 驱动当前 UI; Victory 手势则交 ModeArbiter 在 ar-hud 与 smart-home 服务间粘性切换。glove_calib 一次性引导工具采集张开/逐指握拳/水平三姿势写入 /etc/ar-glove/calib.json(open[5]/fist[5]/imu_level[3]), ar-ble-hub 按 mtime 热重载, 形成闭合校准回路。
