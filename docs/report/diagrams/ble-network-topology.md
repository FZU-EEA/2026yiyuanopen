## BLE 设备网络拓扑

```mermaid
flowchart TB
  subgraph CENTRAL["A7Z BLE 中枢 (唯一 central)"]
    A7Z["Cubie A7Z · hci0<br/>AIC8800D80 · 单 LE-initiator 槽<br/>裸 L2CAP ATT · MTU 247"]
  end

  MEMBER["AR 网络成员 UUID<br/>5c8e7a00-...-9d6f5b3a0000<br/>(membership · 进 ADV)"]

  HELMET["200helmet 头盔<br/>LE Random Static<br/>svc 4fafc201...914b<br/>char beb5483e...26a8 (实机 0xFFE1)<br/>Notify+Read"]
  GLOVEL["glove_L 手套<br/>00:9C:17:26:50:D0 · LE Public<br/>svc ...0001 / input ...0002 (Notify)<br/>status ...0003 / ctrl ...0004"]
  GLOVER["glove_R 手套<br/>LE Public<br/>svc ...0001 / input ...0002 (Notify)<br/>status ...0003 / ctrl ...0004"]
  RADAR["ar_radar 雷达 (RK3588)<br/>PUBLIC 地址<br/>svc ...0005 / char ...0006 (Notify/Read)<br/>ctrl ...0008"]

  GATEWAY["qsm368_home 网关 (RK3568)<br/>RTL8821CS BT4.1 · 弱广播<br/>只做 membership beacon"]

  A7Z -->|"central 链1 · KEY:value 遥测 5Hz"| HELMET
  A7Z -->|"central 链2 · 40B 帧 50Hz 手势"| GLOVEL
  A7Z -->|"central 链2 · 40B 帧 50Hz 手势"| GLOVER
  A7Z -->|"central 链3 · RADAR:/RADAR_OK 10Hz"| RADAR

  A7Z -. "按名扫描 (不连接)" .-> GATEWAY
  GATEWAY -. "membership 广播" .-> MEMBER
  MEMBER -. "同网成员标识" .-> HELMET
  MEMBER -. "同网成员标识" .-> GLOVEL
  MEMBER -. "同网成员标识" .-> RADAR

  HELMET -->|"Notify → /run/ar-helmet.sock"| A7Z
  RADAR -->|"Notify → 威胁环"| A7Z
  GLOVEL -->|"Notify → uinput 击键"| A7Z
```

A7Z（Cubie A7Z，AIC8800D80）以 hci0 独占的裸 L2CAP ATT 作为整套设备网络里唯一的 BLE central，其单个 LE-initiator 槽错峰建立三条中央链路：头盔 200helmet（LE Random Static，服务 4fafc201…914b、实机 0xFFE1 特征）以 `KEY:value` 行 5Hz 上报遥测并转发到 `/run/ar-helmet.sock`；左右手套 glove_L/glove_R（LE Public，输入特征 …0002 Notify）以 40 字节自校验帧 50Hz 上报弯曲/IMU，解算成手势注入 uinput；RK3588 全向雷达 ar_radar（PUBLIC 地址，特征 …0006 Notify/Read）以 `RADAR:`/`RADAR_OK:` 行 10Hz 驱动威胁环。qsm368_home 网关（RK3568/RTL8821CS，BT4.1 弱广播）不参与 GATT 连接，只广播成员 UUID `5c8e7a00-…-9d6f5b3a0000` 作为 membership beacon，供 A7Z 短窗口扫描做骑行/家居模式仲裁；该成员 UUID 同时是各外设进入广播的同网成员标识。
