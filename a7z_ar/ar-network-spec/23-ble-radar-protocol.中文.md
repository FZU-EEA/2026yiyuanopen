# AR 雷达(全向威胁)—— BLE GATT 协议

> 本文是 `23-ble-radar-protocol.md` 的中文版,内容一一对应。
> 这是雷达威胁帧(`40-radar-threat-frame.md`)的 **BLE 传输变体**:全向威胁源做成一个
> **BLE 外设**,由 A7Z 以中央身份连接,而非走 WiFi UDP 推送。**帧内容不变**(仍是 40 §2 的
> 方位模型),只把载体从 UDP 数据报换成 **GATT Notify**。

---

## 1. 角色
- **外设** = 雷达生产端(RK3588 + VLP-16)。GATT server,GAP 名 **`ar_radar`**。
- **中央** = A7Z,**唯一 BLE 中央**(`ar-ble-hub` / `ar-glove` hub 独占 hci0)。它连
  `ar_radar`、订阅 Notify,**把行流经 `/run/ar-helmet.sock` 转发给 `ar-hud`** →
  `ParseState` 的 `RADAR` 分支 → `OmniThreatRingV2`。

## 2. 为什么用 BLE(相对 40 的 WiFi UDP)
- A7Z 本就是头盔+手套的唯一 BLE 中央;雷达就当**第 4 个外设**,套同一套成员-UUID / 按名锚定
  模型 —— A7Z 端不需要新增传输栈。
- 不依赖 WiFi/AP,**没有有线→无线广播转发的坑**(40 §1)。
- **在线检测白送**:BLE 链路 up/down ⇔ 雷达在线/离线;断开即 hub 让环 fail-render,无需心跳超时。
- 代价:带宽比 WiFi 低,且共用 AIC8800 的**单 LE-initiator** 调度(多一个要按名重连的设备)。
  12 扇威胁帧(10 Hz 下 ≤ ~300 B)远在 BLE 吞吐之内。

## 3. 服务 / 特征 UUID
从 AR 网络族 `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a00XX` 分配;扩展
`00-network-architecture.md` §3.3 的注册表。

| 角色 | UUID | 属性 |
|------|------|------|
| 网络成员标记(广播里带) | `5c8e7a00-…-0000` | ADV 广播 |
| 雷达**服务** | `5c8e7a00-…-0005` | — |
| 雷达**威胁行**特征 | `5c8e7a00-…-0006` | **Notify**(+ Read 兜底) |
| 雷达**控制**特征(可选,预留) | `5c8e7a00-…-0008` | Write |

**一个** Notify 特征(`…0006`)承载整条行流 —— `RADAR:` 与 `RADAR_OK:` 行都走它,
和头盔的单根遥测特征一模一样。中央连上后立即订阅 Notify;若 Notify 不可用则按 500 ms 轮询
Read(沿用头盔 `ble.rs`)。

## 4. 帧格式(Notify 负载)
文法与 `40-radar-threat-frame.md` §2 完全一致 —— UTF-8、`\n` 结尾:

```
RADAR:<frame_id>,<bearing_deg>,<dist_m>,<closing_kmh>[|<bearing_deg>,<dist_m>,<closing_kmh> …]\n
RADAR_OK:<0|1>\n
```

- `bearing_deg`:相对车头,`0`=正前,顺时针(`90`右/`180`后/`270`左),`[0,360)`。
  `dist_m`:该方位最近回波,米。`closing_kmh`:可选,未知填 `0`(无多普勒)。
- 一行 ≤ **12** 条(每 30° 一扇);生产端先做「每方位取最近」归约。
- 可选行尾 `*HH` 异或校验(规则同 20 §2.2.5);**校验不过整行丢弃**。

### 4.1 MTU 与分片
- 连上后中央协商更大的 **ATT MTU**(BT 5.4 / AIC8800D80 支持 ≥ 247)。一个 Notify(ATT_HVN)
  最多 `MTU − 3` 字节。
- 一行超过单个 Notify 时,**拆到连续多个 Notify 包**;中央的 `ParseState` 缓存原始字节、
  只按 `\n` 切帧,所以**不需要应用层分片头** —— `\n` 是唯一帧边界。文法纯 ASCII,包边界可落在任意处。
- 外设**应**在 MTU 允许时把每条 `RADAR:` 控制在单个 Notify 内(限制威胁条数);否则可任意拆。

## 5. 节流
| 行 | 频率 |
|----|------|
| `RADAR:`(仅有 ≥1 威胁时) | **10 Hz** |
| `RADAR_OK:` 心跳 | **≥ 2 Hz**(且 0↔1 跳变时立即发) |

连接间隔 **15–30 ms** 足以承载 10 Hz Notify(参考手套输入间隔,`10-ble-connection-scheme.md` §6)。

## 6. 中央(A7Z)行为
- **hub**(`ar-ble-hub` / `ar-glove`)—— 不是 `ar-hud` —— 独占电台。它把 `{成员, 雷达服务}`
  加进 BlueZ discovery filter,**按 GAP 名**连 `ar_radar`(MAC 会变 → 名字是锚),协商 MTU,
  订阅 `…0006` 的 Notify,**把原始行流转发到 `/run/ar-helmet.sock`**(和头盔遥测同一根管)。
- `ar-hud` 的 `ParseState` 已经会解析 `RADAR:` / `RADAR_OK:` → `radar_threats` →
  `OmniThreatRingV2`,所以 **`ar-hud` 零改动**;只有 hub 要加一个雷达 reader(头盔 reader 的兄弟,
  在 `l2cap.rs`)。
- **在线检测**:BLE 断开时 hub 发 `RADAR_OK:0`(或停转发)→ 环 fail-render;重连即恢复。
  单 initiator 说明:雷达重连用与头盔相同的协作让渡 / 按名重扫。
- **预算**:头盔 + 2 手套 + 雷达 = **4 路 LE 连接**(共 ~14,见 10 §6)—— 余量充足。

## 7. 外设(RK3588)行为
- 广播 **connectable**,GAP 名 `ar_radar`,在 ADV / scan-response 里带上**成员 UUID**
  (和雷达服务 UUID),好让 hub 的 filter 看到。
- 帧内容完全按 `40-radar-threat-frame.md` §4 / §7.6 生产(解 VLP-16 → 去地面/近身 →
  `bearing = (az − az0) mod 360` → 分 12 扇取最近)。**只有传输不同**(GATT Notify vs UDP)。
- 连上后:支持 **ATT MTU 交换**(建议 ≥ 185);按 §5 节流在 `…0006` Notify 推行。
- LE 随机地址即可(名字是锚)。断开后 1 s 内恢复广播(头盔 §4),好让 hub 重新发现。

## 8. 注册表增项(→ `00-network-architecture.md`)
- GAP 名:**`ar_radar`**(雷达外设)。
- 服务 `…0005`;威胁行特征 `…0006`(Notify);可选控制特征 `…0008`(Write)。

## 9. 断开 / 错误
- 掉链 ⇒ 雷达离线 ⇒ 环 fail-render;外设 1 s 内重广播;中央按名重连。链路上除 Notify 外无
  ACK/心跳(BLE 链路层本就逐 PDU 重传 ACK;`*HH` 校验挡的是固件/重组错,不是空中改坏已送达包)。

## 10. BLE 还是 WiFi-UDP(40)—— 怎么选
| | BLE(本文) | WiFi UDP(40) |
|--|-----------|--------------|
| A7Z 依赖 | BLE 中央(本就有) | WiFi + 已知 A7Z IP |
| 广播问题 | 无 | 用单播规避 |
| 在线检测 | 白送(链路态) | 心跳 + 1 s 超时 |
| 带宽 | 较低(只送威胁级) | 较高(可送更丰富/原始数据) |
| 调度 | 共用 AIC8800 单 initiator(第 4 链) | 与 BLE 无关 |
| 消费端代码 | hub 雷达 reader → 现成 socket + `ParseState` | `radar_udp.rs` |

想要一套统一 BLE 设备、且不依赖 WiFi → 选 **BLE**;生产端本就接在 WiFi、且以后可能送更丰富数据
→ 选 **WiFi-UDP**。

## 附录 —— 可选紧凑二进制帧
带宽紧张时可改用二进制 Notify(那中央就要写二进制解析,而非行 `ParseState`):

```
u16 frame_id | u8 flags(bit0 = radar_ok) | u8 count |
count × { u8 bearing_half(度/2, 0..179) ; u16 dist_cm ; i8 closing_kmh }
```

≈ `4 + 4×count` 字节(12 条 ≈ 52 B → 单个 Notify、无需分片)。为复用解析器**优先 ASCII**;
确有性能需要再上二进制。

## 11. 参考实现(外设端)
`ref/ar_radar_ble_peripheral.py` —— 可部署的 RK3588 外设:`bluez-peripheral` GATT server
(广播 `ar_radar` + 成员 UUID,服务 `…0005`,Notify 特征 `…0006`)+ numpy 版 VLP-16 解码
(UDP 6699 → 去地面/近身 → `bearing = (az − az0) mod 360` → 12 扇取最近),按 10 Hz / 2 Hz 推
稀疏 `RADAR:` / `RADAR_OK:` 行、按 MTU 分片。解码/分扇已与 A7Z 消费端 `nearest_per_sector`
对齐校验(同 `((bearing+15)/30) % 12`)。BLE 部分需在板子上 + `pip install bluez-peripheral
numpy` + 接 VLP-16 才能实测。环境变量:`AR_RADAR_AZ0`(前向安装方位)、`AR_RADAR_ZMIN`(地面门)、
`AR_RADAR_CHUNK`(MTU 未抬则设 20)、`AR_RADAR_CHECKSUM`、`LIDAR_UDP`。
