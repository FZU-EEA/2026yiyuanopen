# RK3588 全向雷达生产端 (VLP-16→RKNN→BLE)

## 1. 概述

RK3588 全向雷达生产端是骑行 AR HUD「全向威胁环」(`OmniThreatRingV2`)的**真实雷达数据源**。它把一台 Velodyne VLP-16 激光雷达的点云,在板端算成「每个方位最近多远、是什么车」,再作为一个**蓝牙 BLE 外设**(GAP 名 `ar_radar`)广播出去;A7Z(AR 眼镜中央端)主动连上来订阅,把威胁行喂给眼镜画环。

- **定位/角色**:激光雷达点云 → 目标检测/分类/跟踪 → 归约为「方位×距离×类型」→ BLE Notify 推送。它是 AR HUD 威胁环链路里唯一的**真实**(非 demo)全向感知源。
- **所属平面**:横跨「感知平面」(VLP-16 点云检测)与「AR 数据面」(BLE 威胁行)。同时还有一条**旁路上云**链路(把原始包+检测结果压缩上传云服务器 `114.66.31.212`,用于录制/回放/调参)。
- **在系统中的位置**(端到端):

```
VLP-16 LiDAR ──UDP 6699(eth1)──> edge_sender.py(RKNN PointPillars 车检 + 几何法电动车/行人/货车 + 跟踪)
                                        │                         │
                                        │ UDP 127.0.0.1:9099      │ TCP 114.66.31.212:8096(压缩原始包+JSON检测上云)
                                        ▼                         ▼
                          ar_radar_ble_real.py(BLE 外设 ar_radar)  云端录制/回放/Web 调参
                                        │ BLE Notify(…0006)
                                        ▼
                          A7Z ar-ble-hub(裸 L2CAP ATT 中央)──/run/ar-helmet.sock──> ar-hud 威胁环
```

- **本目录性质**:这是 2026-06-24 从 3588 板上抓取的**部署中源码 + 模型/参数只读快照**,用于归档与复现,**不从这里直接部署**;改动需同步回 3588 的 `/home/cat/`。

> 说明:仓库里同时存在两份「协议契约」。`rk3588-radar-ble-spec.md` 描述的是**实际部署的 BLE 被连**路径(A7Z 只有 WiFi,收不到有线段 UDP 广播,故 3588 做 BLE 外设让 A7Z 连);`40-radar-threat-frame.中文.md` 描述的是一条**备选的 WiFi UDP 单播**路径(6691/6692 端口、订阅握手),同一族 `RADAR:` 行格式,但当前生产端走的是 BLE。

---

## 2. 硬件与平台

| 项 | 值 / 型号 |
|----|-----------|
| SoC / 板卡 | RK3588(野火 Embedfire **LubanCat-5**),内核 6.1 |
| 登录账户 | 用户 `cat`,家目录 `/home/cat` |
| NPU | RK3588 内置 3 核 NPU(RKNN runtime,`core_mask` 1/2/4 三核并跑) |
| 激光雷达 | Velodyne **VLP-16**(16 线),有线以太网,UDP `6699` 广播,1206 字节/包 |
| LiDAR 接入网口 | `eth1`(直连 VLP-16);`eth0`/LiDAR 同处 `192.168.3.0/24` |
| 4G 模块 | 移远 **EC200A**,枚举为 `usb1`(4G 回程上云) |
| 蓝牙适配器 | `hci0`(BlueZ ≥5.66,Debian 12 bookworm) |
| 云服务器 | `114.66.31.212`(TCP `8096` 检测流 / HTTP `8095` 录制控制 / 反向 SSH `9022`) |
| A7Z(消费端) | `192.168.3.203`(`wlan0`,WiFi);BLE 中央,AIC8800 裸 L2CAP |
| 本机模型/参数 | `/home/cat/pp_crop_fp16.rknn`、`/home/cat/pp_crop_params.npz`、`/home/cat/libvoxelize.so` |

**VLP-16 关键固定常数**(16 线俯仰角,固定顺序):

```
OMEGA = [-15, 1, -13, 3, -11, 5, -9, 7, -7, 9, -5, 11, -3, 13, -1, 15]  (度)
```

**引脚/接口说明**:本子系统不涉及 GPIO/I2C/USART 逐脚接线——传感器与回程全部走**以太网 UDP**(VLP-16→eth1)、**USB**(EC200A 4G→usb1)、**BLE**(hci0)、**TCP/WiFi**(上云)。

---

## 3. 软件架构与关键模块

### 3.1 `edge_sender.py` — 主生产者(检测/分类/跟踪/上云/推 BLE)

单进程多线程 Python。加载 `pp_crop_params.npz`(PFN 权重 `pfn_W/pfn_b`、`anchors`、点云范围 `pcr`、BEV 网格 `nx/ny/Hd/Wd`)与 `pp_crop_fp16.rknn`。核心线程/职责:

- **主循环 `feed()`**:`live` 模式收 VLP-16 UDP(`live_recv`),`replay` 模式回放 pcap(`replay`)。按**方位角回绕**(本包首方位 < 上包首方位 − 180°)切「一整圈」,每圈一个 raw blob。
- **`decode_xyzr(blob)`**:用 numpy 结构化 dtype 一次性解一整圈。方位 `az/100.0`(0.01° 单位),距离 `dist×0.002`(2mm 单位),第 2 次 firing 用半角插值 `az+Δaz/2`;`x=d·cosΩ·sin(az)`,`y=d·cosΩ·cos(az)`,`z=d·sinΩ`;过滤 `d>0.5`。
- **`voxelize(k)`**:PointPillars 体素化 + PFN。有纯 numpy 实现(reduceat maxpool,注释称比 32 填充快约 7×、结果 bit 一致),部署实际调用 **C 扩展 `/home/cat/libvoxelize.so`**(`voxelize_c`)加速。体素大小 `vx=vy=0.16`,`zoff=-1.0`,`MAXP=32`。
- **`_rot_infer` / `process`**:cropped-FP16 PointPillars 只能看到 `model_x>=0` 的**前向半平面**,所以对点云做**多次 90° 旋转**再合并覆盖 360°:`ROTS=(0,2)`(as-is 后向 + 180° 前向),满 360° 为 `(0,1,2,3)`。旋转/反旋转由 `rot_k`/`unrot` 精确整数变换完成。3 核 NPU 用 `corepool`(空闲核池)抢占式分配,`SCORE=0.20` 阈值,`merge_cars` 做中心距 >2m 的贪心 NMS。
- **`car_ok(sx,sy,P3)`**:去鬼影 + 拒树/杆——中心 1.8m 内点数 <5 判幻影;近处 2.6m 内点云若 `zr.max()>3.0` 或 22% 以上点高于 2.2m,判为树/杆/墙而非车。
- **`geo_worker` / `detect_geo` / `cls_geo`**:独立线程跑**几何法** 360° 检测(电动车/货车/行人),把 GIL 重的聚类**移出** NPU/车检路径。3D 体素占据 + `ndimage.label` 连通域,按尺寸/高度/垂直填充率 `dens`/悬空 `can`/贴地率 `fl` 分类:
  - `truck`:长 5–18m、宽 1.6–3.5m、高 1.7–4.6m、点数 ≥25
  - `ebike`:长 0.85–2.5m、宽 0.40–1.05m、高 1.15–2.05m、点数 ≥10、`dens≥0.9`(排除细杆)
  - `ped`:长 <1.05m、宽 0.25–1.0m、高 1.0–2.0m、点数 ≥5
- **`upd` / `tracker`**:贪心最近邻跟踪器,门限随目标 age 扩张(`2.5+0.3·age`),age>4 剔除;只输出**已确认目标**(`n>=3` 且 `age<=2`),类别取投票众数。跟踪结果 JSON `[{c,x,y}]` 经 UDP 推 `127.0.0.1:9099`(给 BLE 外设),同时进 `latest` 供上云。
- **`sender`**:单序发送线程,永远发**最新**处理帧、丢积压;每帧 `zlib.compress(raw,1)` + JSON 检测,`struct.pack('>II',len_cb,len_j)+cb+j` 经 TCP 上云。`upflag` 关时只发心跳(省 4G 流量)。发送失败 `os._exit(1)` 交给 systemd 重启。
- **`rec_ctl`**:轮询云端 `http://SERVER:8095/rec/state`,受控开/关**无损 pcap 录制**(录每一圈,`frame_of` 把 1206B 载荷封成标准 eth/ip/udp 帧),并回报 `8095/rec/report`。同时读 `up` 字段控制上云开关。

### 3.2 `edge_sender_c.py` — 变体

与 `edge_sender.py` 几乎逐行相同,差异仅在 `ROTS=(0,)`(单旋转,只后向、约 2× 帧率省算力),其余检测/跟踪/上云逻辑一致。

### 3.3 `ble_test/ar_radar_ble_real.py` — BLE 外设(生产)

`asyncio` + `bluez-peripheral`。广播 GAP 名 `ar_radar`,注册 GATT 服务 `…0005` + Notify/Read 特征 `…0006`。`feeder` 绑 UDP `127.0.0.1:9099` 收 edge_sender 推的检测 JSON:

- 10Hz 循环,**排空**到最新一包检测。
- 目标按距离**由近及远**排序,**一帧所有目标批成一个 Notify**(而非每目标一个)。每目标一行 `RADAR:<fid>,<bearing>,<dist>,<type>\n`:`bearing = atan2(右x, 前y) 度 mod 360`,`dist = hypot(x,y)`,`type` 由 `CLSID`(car0/ebike1/ped2/truck3)映射。payload 超 240 字节即截断(留 ATT MTU 余量),`fid` 每行 `+1 & 0xFFFF`。
- 每 0.5s(~2Hz)发 `RADAR_OK:1\n` 心跳,保活链路。

> 注意:实际 BLE 行的第 4 字段是**类型码**(0/1/2/3),而 `rk3588-radar-ble-spec.md` 规范里第 4 字段是 `closing`(接近速度)。生产实现把该位复用为类型,由 A7Z 端解析器对齐消费。

### 3.4 `ble_test/ar_radar_ble_min.py` — 极简冒烟版

无 VLP-16、无 numpy、无分片、无校验。推一个**绕圈假威胁**(`bearing=(fid·3)%360`,`dist` 在 20–130m 正弦扫过颜色带)+ 心跳。用于**先验证 BLE 链路通不通**:眼镜上看到一段弧绕圈移动、颜色随距离变即链路通。含关键 workaround:`RadarAdvert` 暴露 READ-WRITE 的 `TxPower`(int16 dBm),否则 BlueZ 注册广播失败;广播只带 NAME(legacy LE 广播 31 字节放不下两个 128-bit UUID,`includes=NONE`),成员/服务 UUID 连上后经 GATT 发现。

### 3.5 `ble_test/diag.py` / `diag2.py`

BLE 广播注册诊断:打印 `GetSupportedIncludes` / `ActiveInstances` / `SupportedInstances`,验证带/不带 UUID、`includes=NONE`+RW TxPower 组合能否注册成功,以及 `timeout=60` 广播实例数。

### 3.6 `lidar/` — 网络/上电/性能/解码助手

- `lidar-eth1-up.sh`:拉起 eth1、关 `rp_filter`(否则内核把广播当「错网口到达」丢)、放大 UDP 接收缓冲。
- `net-watch.sh`:按**真实联网可达性**在 eth0>wlan0>usb1(4G)间选上云链路。
- `setup_lidar.sh` / `setup_autostart.sh`:写 systemd unit 并 enable。
- `lidar-perf.sh`:CPU/DMC/NPU 调 performance governor。
- `udprx.py`:探测某 UDP 端口是否收到 VLP-16 包(计数 + `0xFFEE` 头校验)。
- `decode_board.py`:在 3588 本机把 pcap 解成点云 `.npy`(clip_all/clip_off),供板上仿真/回放。

---

## 4. 关键文件清单

| 路径(相对仓库根) | 作用 |
|---|---|
| `a7z_ar/rk3588-radar/README.md` | 子系统总览、端到端管线、坑记 |
| `a7z_ar/rk3588-radar/edge_sender.py` | 主生产者:VLP-16 解码 + RKNN PointPillars 车检(双旋转 360°)+ 几何法 e-bike/truck/ped + 跟踪 + 推 UDP 9099 + 上云 |
| `a7z_ar/rk3588-radar/edge_sender_c.py` | 变体:`ROTS=(0,)` 单旋转(省算力) |
| `a7z_ar/rk3588-radar/pp_crop_fp16.rknn` | cropped-FP16 PointPillars RKNN 模型(约 12.6MB) |
| `a7z_ar/rk3588-radar/pp_crop_params.npz` | PFN 权重/anchors/点云范围/BEV 网格参数(约 4.1MB) |
| `a7z_ar/rk3588-radar/ble_test/ar_radar_ble_real.py` | BLE 外设(生产):9099 检测→`RADAR:` 行 Notify 推出 |
| `a7z_ar/rk3588-radar/ble_test/ar_radar_ble_min.py` | BLE 冒烟版:假绕圈威胁,验证链路 |
| `a7z_ar/rk3588-radar/ble_test/diag.py` / `diag2.py` | BLE 广播注册诊断 |
| `a7z_ar/rk3588-radar/ble_test/ar-radar-min.service` | 冒烟版 systemd unit(与 systemd/ 同内容) |
| `a7z_ar/rk3588-radar/ar-radar-real.service` | 生产 BLE 外设 systemd unit(与 systemd/ar-radar-real.service 同) |
| `a7z_ar/rk3588-radar/systemd/ar-radar-real.service` | 生产 BLE 外设 unit(connectable on + 快广播 + 拉起 real.py) |
| `a7z_ar/rk3588-radar/systemd/ar-radar-min.service` | 冒烟 BLE unit |
| `a7z_ar/rk3588-radar/systemd/lidar-edge.service` | 边缘检测+上云+录制(live),拉起 edge_sender |
| `a7z_ar/rk3588-radar/systemd/lidar-eth1.service` | 起 eth1 直连 VLP-16 |
| `a7z_ar/rk3588-radar/systemd/lidar-4g.service` | EC200A 4G 上行(oneshot) |
| `a7z_ar/rk3588-radar/systemd/net-watch.service` | 自动上云链路选择器 |
| `a7z_ar/rk3588-radar/lidar/lidar-eth1-up.sh` | eth1 up + rp_filter=0 + 大 rx buffer |
| `a7z_ar/rk3588-radar/lidar/net-watch.sh` | eth0>wlan0>4G 按真实联网可达性切换 |
| `a7z_ar/rk3588-radar/lidar/setup_lidar.sh` / `setup_autostart.sh` | 写 unit 并 enable(含反向 SSH 隧道) |
| `a7z_ar/rk3588-radar/lidar/lidar-perf.sh` | CPU/DMC/NPU performance governor |
| `a7z_ar/rk3588-radar/lidar/udprx.py` | 探测 UDP 端口是否收到 VLP-16 包 |
| `a7z_ar/rk3588-radar/lidar/decode_board.py` | 板上把 pcap 解成点云 .npy |
| `a7z_ar/ar-network-spec/rk3588-radar-ble-spec.md` | BLE 发送规范(自包含交付文档) |
| `a7z_ar/ar-network-spec/40-radar-threat-frame.中文.md` | 威胁帧方位模型 + 备选 WiFi UDP 单播契约 |

---

## 5. 协议与数据格式

### 5.1 VLP-16 UDP 包(输入,1206 字节)

头 `0xFF 0xEE`。结构 = 12 个 block,每 block:`flag(u16) + az(u16) + 32 通道×(dist(u16)+refl(u8))`,末尾 `ts(u32)+factory(u2)`。32 通道 = 2 次 firing × 16 激光线。换算:方位 `az/100.0`(度),距离 `dist×0.002`(米),俯仰按 `OMEGA` 表,`z=dist·sinΩ`。整圈 = 本包首方位 < 上包首方位 − 180° 时切一圈。

### 5.2 BLE GATT / 广播

| 用途 | UUID / 值 |
|------|-----------|
| GAP 名 | `ar_radar`(大小写敏感;A7Z 按名认,地址随机变没关系) |
| 网络成员标记 | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` |
| 雷达服务 | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005` |
| 威胁行特征(Notify+Read) | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006` |
| 本机检测 UDP(edge→BLE) | `127.0.0.1:9099`(JSON `[{c,x,y}]`) |

CCCD `0x2902`=0x0001 订阅;一个特征 `…0006` 走 `RADAR:` 与 `RADAR_OK:` 两种行。

### 5.3 威胁行文本帧(BLE Notify 载荷,UTF-8,`\n` 结尾)

```
RADAR:<frame_id>,<bearing>,<dist>,<type|closing>[|<bearing>,<dist>,<field> …]\n
RADAR_OK:<0|1>\n
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `frame_id` | u16 十进制,0–65535 回绕 | 每发一行 `RADAR:` +1;A7Z 丢弃比上帧旧的帧 |
| `bearing` | 浮点(度) | 相对车头,`0`=正前,**顺时针**(90=右/180=后/270=左),`[0,360)` |
| `dist` | 浮点(米) | 该方位最近目标距离 |
| 第 4 字段 | — | **规范**为 `closing`(km/h,正=逼近);**生产 BLE 实现**复用为**类型码** 0=车 1=电动车 2=行人 3=货车 |

- 一行最多 12 条(每 30° 一扇),`|` 分隔,只列有目标的扇。
- 扇区分桶:`扇号 = floor((bearing+15)/30) mod 12`,A7Z 侧 `((bearing+15)/30) mod 12` 对齐。
- 可选行尾 `*HH` 异或校验:`x=0; for b in 行字节(到*前): x^=b; "*%02X"%x`。
- MTU 分片:一个 Notify 最多 `MTU-3`;超长按 `\n` 边界拆多个 Notify(参考实现块大小默认 180B,MTU 没抬时用 20B 最稳);生产 real.py 用 240B 上限单包批量。

### 5.4 上云 TCP 帧(edge→114.66.31.212:8096)

每帧:`struct.pack('>II', len(zlib压缩的原始圈), len(JSON检测)) + 压缩原始包 + JSON`。上云暂停时发心跳 `struct.pack('>II',0,0)`(每 4s)。

### 5.5 备选 WiFi UDP 单播契约(40 号文档,当前未走)

- A7Z 雷达监听 / SUB 源端口:`udp/6691`(`AR_RADAR_PORT`)。
- RK3588 订阅监听端口:`udp/6692`(`AR_RADAR_SUB_PORT`)。
- 模式 A(订阅驱动):A7Z 每 3s 从 6691 发 `AR-RADAR-SUB v1\n` 到 `<rk3588-ip>:6692`,3588 学到来源回流帧;10s 无续订剔除。模式 B(静态推送):固定推 `192.168.3.203:6691`。
- 节流:`RADAR:` 10Hz(有目标)、`RADAR_OK:` 2Hz;A7Z 1s 无数据报 fail-render。

### 5.6 云端录制控制 HTTP(edge↔114.66.31.212:8095)

- `GET /rec/state` → `{on, up}`(录制开关 / 上云开关)。
- `GET /rec/report?file=&size=&on=` 回报录制状态。

---

## 6. 数据流与工作流程

**live 生产路径**(按序):

1. VLP-16 经 eth1 UDP `6699` 广播 1206B 包;`lidar-eth1-up.sh` 已关 `rp_filter`、放大 rx 缓冲。
2. `live_recv` 收包,按方位回绕切「一整圈」raw blob。
3. 若录制开,`rec_ctl` 无损写 pcap(每圈)。
4. 有空闲 worker 则 `process` 提交:`decode_xyzr` 解点云 → `voxelize`(C 加速) → 双旋转 `_rot_infer` 跨 3 NPU 核推 PointPillars → `merge_cars`+`car_ok` 出车检;`geo_worker` 并行出 e-bike/truck/ped。
5. `tracker` 贪心最近邻跟踪,只放行 `n>=3 & age<=2` 的确认目标,类别取投票众数。
6. 确认目标 `[{c,x,y}]` 经 UDP 推 `127.0.0.1:9099`;同时 `sender` 压缩上云 `8096`。
7. `ar_radar_ble_real.py` 收 9099,按距离排序批成 `RADAR:` 行,10Hz 经 BLE Notify(`…0006`)推;2Hz 发 `RADAR_OK:1` 心跳。
8. A7Z 按名 `ar_radar` 裸 L2CAP 连上、订阅、解析,驱动眼镜全向威胁环。

```mermaid
flowchart TD
  VLP["VLP-16 LiDAR<br/>UDP 6699 / eth1"] --> RECV["live_recv 按方位回绕切圈"]
  RECV --> DEC["decode_xyzr<br/>az/100, dist x0.002, OMEGA"]
  DEC --> VOX["voxelize (libvoxelize.so)"]
  VOX --> NPU["双旋转 PointPillars<br/>3 NPU 核 (core_mask 1/2/4)"]
  NPU --> CAR["merge_cars + car_ok 车检"]
  DEC --> GEO["geo_worker 几何法<br/>电动车/货车/行人"]
  CAR --> TRK["tracker 贪心最近邻<br/>n>=3 & age<=2 确认"]
  GEO --> TRK
  TRK -->|"UDP 127.0.0.1:9099 JSON"| BLE["ar_radar_ble_real.py<br/>BLE 外设"]
  TRK -->|"TCP 114.66.31.212:8096"| CLOUD["云端录制/回放/调参"]
  BLE -->|"BLE Notify …0006<br/>RADAR: / RADAR_OK:"| A7Z["A7Z 裸 L2CAP 中央"]
  A7Z --> RING["ar-hud OmniThreatRingV2 威胁环"]
```

---

## 7. 关键技术与攻坚

- **A7Z 裸 L2CAP 连入触发 3588 每 ~30s 主动断链**
  根因:A7Z 用 raw-L2CAP ATT(无 GATT 服务端),3588 的 BlueZ 默认会反向发现连入设备、发 Exchange MTU 请求,等不到回应 → 30s ATT 超时主动断。
  解决:3588 侧 `/etc/bluetooth/main.conf` 设 `ReverseServiceDiscovery = false`,重启 bluetooth + ar-radar-real。

- **A7Z 在拥挤 RF 里连不上(2026-06-21 头号坑)**
  根因:BlueZ 默认广播间隔 ~1.28s 且 connectable 默认**关**;A7Z 的 AIC8800 裸 L2CAP 连接期扫描在 300+ 设备的 RF 里抓不到慢广播 → `LE Create Connection` 超时(HCI `Unknown Connection Identifier 0x02`,偶尔 `0x3e`)。
  解决:systemd `ExecStartPre` 里 `btmgmt -i hci0 connectable on` + `echo 96 > adv_min_interval` 与 `adv_max_interval`(~60ms,起广播前设;debugfs 重启会丢,故每次启动重设)。设快后裸连一次成功、稳定流(实测 frames=256+)。

- **BlueZ 拒绝注册广播(缺 TxPower 属性)**
  根因:bluez-peripheral 0.1.7 的 Advertisement 无 `TxPower`,但 BlueZ ≥5.66 注册时既 Get 又 Set 它,缺失或只读则注册失败。
  解决:`RadarAdvert` 暴露 READ-WRITE 的 `TxPower`(int16 dBm)。

- **Legacy LE 广播 31 字节放不下两个 128-bit UUID**
  根因:两个 128-bit UUID(32B)+ 名字溢出 31B 上限("Advertising data too long")。
  解决:广播**只带 NAME**(`includes=NONE`),成员/服务 UUID 连上后经 GATT 发现;A7Z 按 GAP 名认。

- **BLE Notify 队列溢出、约每 37s 掉本机链路**
  根因:原来每目标一个 Notify → 最多 17 目标×10Hz=170 notify/s,而 50ms 链路只能发 ~20/s,BlueZ 队列持续增长溢出。
  解决:**一帧所有目标批成一个 Notify**,封顶 ~10 notify/s,link 有余量。

- **cropped-FP16 模型只看前向半平面 → 侧后向漏检**
  根因:裁剪模型只见 `model_x>=0`。
  解决:对点云做多次 90° 精确旋转推理再合并(`ROTS=(0,2)` 覆盖前后 + 侧向到 ~30m;满 360° 用 `(0,1,2,3)`),`corepool` 空闲核抢占喂满 3 核 NPU。

- **车检鬼影 / 把树杆墙误判为车**
  根因:低分阈值(`SCORE=0.20`)带来杂波与高结构误检。
  解决:`car_ok` 几何后验(中心点数门 + 高度分布拒高物)+ 跟踪确认(`n>=3`)双层过滤。

- **GIL 争抢拖慢 NPU 推理**
  根因:几何聚类(`ndimage.label`)与体素化都吃 GIL,和 NPU 路径抢。
  解决:几何检测独立 `geo_worker` 线程、只在**新帧**上重算;体素化下沉 C 扩展 `libvoxelize.so`;in-flight 帧数用信号量(=4)限流,减少 GIL 抖动;NPU 核用空闲池而非轮询分配。

- **内核把 LiDAR 广播当「错网口到达」丢弃**
  根因:eth0 与 LiDAR 同 `192.168.3.0/24`,`rp_filter` 反向路径校验丢广播。
  解决:`lidar-eth1-up.sh` 关 `rp_filter`(all/eth1/default=0),并把 `net.core.rmem_max` 提到 32MB 以支撑 16MB UDP rx 缓冲(无损抓包)。

- **4G 流量与断线自愈**
  上云失败即 `os._exit(1)` 交 systemd 重启;`upflag` 关时只发 4s 心跳省流量;`net-watch.sh` 按真实 HTTP 可达性在 eth0>wlan0>4G 间切换,切换即重启 edge 服务把 TCP 迁到新链路。

---

## 8. 部署 / 运行 / 状态

**板上路径**:源码与模型部署在 3588 `/home/cat/`;BLE 脚本在 `/home/cat/ble_test/`。

**systemd 单元**(`/etc/systemd/system/`):

- `lidar-eth1.service`(oneshot)→ `lidar-eth1-up.sh`:拉起 eth1。
- `lidar-edge.service`:`python3 -u /home/cat/edge_sender.py 114.66.31.212 live`,`Restart=always`,`After=lidar-eth1 network-online`。
- `ar-radar-real.service`:`ExecStartPre` 设 connectable + 快广播,`ExecStart` 跑 `ar_radar_ble_real.py`,`Restart=always RestartSec=3`,`After/Wants=bluetooth.service`。
- `ar-radar-min.service`:冒烟版(跑 `ar_radar_ble_min.py`)。
- `lidar-4g.service`(oneshot)→ `lidar-4g-up.sh`:EC200A usb1 4G 上行。
- `lidar-tunnel.service`:`sshpass` 反向 SSH `-R 9022:localhost:22 root@114.66.31.212`(板 22→服务器 9022),`ServerAliveInterval=20`。
- `net-watch.service`:上云链路自动选择,`Restart=always`。

**启用**:`setup_lidar.sh`(live:eth1+edge)与 `setup_autostart.sh`(4G+edge+tunnel)写 unit 并 `systemctl enable`。`lidar-perf.sh` 手动把 CPU/DMC/NPU 调 performance。

**运行模式**:`edge_sender.py <SERVER> <live|replay>`。`live` 由传感器 10Hz 定速,`replay` 回放 `/home/cat/road1.pcap` 需 `time.sleep(0.1)` 定速(road1.pcap 未包含在快照)。

**验收信号**(A7Z 侧日志):`radar L2CAP ATT connected` + `radar threat-line char located` + `radar notify enabled` + 持续 `radar frame stream alive`;发威胁 → 眼镜对应方向亮弧,<40m 红 / 40–89m 琥珀 / ≥90m 绿;断电 → 几秒后 fail-render 熄环,再上电自动重连。

**状态**:2026-06-24 板上部署验证通过(BLE 裸连稳定、frames 持续流;A7Z 消费端 `cargo test` 14/14 + 眼镜实拍可视验收)。本目录为只读归档快照,非部署源。

**未包含**:`road1.pcap`(回放数据,大)、RKNN 模型转换/调试脚本(`rk_*.py`)、`libvoxelize.so`(板上 C 扩展)、`lidar-4g-up.sh`、`/etc/bluetooth/main.conf`(在板上,不在快照)。
