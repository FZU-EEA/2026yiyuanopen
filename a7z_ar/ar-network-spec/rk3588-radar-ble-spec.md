# RK3588 雷达 BLE 发送规范(交付给负责 3588 的同学)

> **一句话**:3588 把 VLP-16 激光雷达点云算成「每个方向最近多远」,做成一个**蓝牙 BLE 外设**
> 广播出去;A7Z(AR 眼镜)会主动连上来订阅,你只管**发**。
>
> 本文**自包含**,做 3588 不需要再翻别的文档。权威规范(若想深入)= 同目录
> `23-ble-radar-protocol.md`、`40-radar-threat-frame.md`;参考实现 =
> `ref/ar_radar_ble_peripheral.py`(可直接跑/改)。

---

## 0. 角色与数据流

```
 VLP-16 激光雷达 ──UDP 6699──▶ 【你:3588】解码 → 每30°扇区取最近 → BLE Notify
                                                                      │
                                                          A7Z(中央)连上来订阅
                                                                      ▼
                                                      眼镜上画一圈「全向告警环」
```

- 你 = **BLE 外设(peripheral / GATT server)**。用板子正常的 BlueZ(`bluetoothd` 要在跑、适配器 powered)。
- A7Z = **BLE 中央**,会按名字 `ar_radar` 主动连你、订阅、断了重连。**你不要去连 A7Z**。

---

## 1. 你要做的事(checklist)

- [ ] 广播一个 BLE 外设,**GAP 名 = `ar_radar`**,广播里带上**成员 UUID** 和**雷达服务 UUID**(见 §2)。
- [ ] 开一个 GATT 服务 `…0005`,里面一个 **Notify 特征 `…0006`**(见 §2)。
- [ ] 绑 UDP `6699` 收 VLP-16,解码 → 去地面/近身 → 每 30° 扇区取最近(见 §5)。
- [ ] 把结果拼成 **`RADAR:` 文本行**,通过 `…0006` 的 **Notify 推**给中央(见 §3)。
- [ ] 即使没目标,也要 **≥2Hz 发 `RADAR_OK:1` 心跳**(见 §4);雷达转停就发 `RADAR_OK:0`。
- [ ] 行太长就**拆成多个 Notify 包**(见 §3.3)。
- [ ] 断开后 **1 秒内恢复广播**,让 A7Z 能重连(见 §6)。

直接照 `ref/ar_radar_ble_peripheral.py` 改最快(Python + `bluez-peripheral` + numpy)。

---

## 2. 蓝牙广播 / GATT 规范

**GAP 名**:`ar_radar`(大小写敏感;这是 A7Z 认你的唯一锚,地址随机变没关系)。

**广播内容**:在 ADV 或 scan-response 里带这两个 128-bit UUID,A7Z 靠它过滤认成员:

| 用途 | UUID |
|------|------|
| 网络成员标记(必带) | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000` |
| 雷达服务 | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005` |

**GATT 结构**:

| 角色 | UUID | 属性 |
|------|------|------|
| 雷达服务 | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005` | — |
| 威胁行特征 | `5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0006` | **Notify**(建议再加 Read 兜底) |

> **一个特征 `…0006` 走全部** —— `RADAR:` 和 `RADAR_OK:` 两种行都从这一个 Notify 推。
> 中央连上后会立刻订阅它(写 CCCD 0x2902 = 0x0001)。

---

## 3. 帧格式(你要发的字节,完整在此)

UTF-8 文本,**每行 `\n` 结尾**。两种行:

```
RADAR:<frame_id>,<bearing>,<dist>,<closing>[|<bearing>,<dist>,<closing> …]\n
RADAR_OK:<0|1>\n
```

### 3.1 字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `frame_id` | 无符号整数,十进制,**0–65535 回绕** | **每发一行 `RADAR:` 必须 +1**。A7Z 会丢弃"比上一帧旧"的帧,不递增会被丢! |
| `bearing` | 浮点(度) | **相对车头方位**:`0`=正前方,**顺时针**(`90`=右、`180`=正后、`270`=左),范围 `[0,360)` |
| `dist` | 浮点(米) | 该方位**最近**的目标距离 |
| `closing` | 浮点(km/h) | 接近速度,正=在逼近。**可选,不会算就填 `0`**(当前眼镜不渲染它) |

- 一行最多 **12 条**威胁(每 30° 一扇,见 §5),用 `|` 分隔。
- **只列有目标的扇区**(稀疏);没目标的扇不用写。
- `bearing` 用**扇区中心**(`扇号×30`,如 0/30/60/…/330)即可 —— A7Z 会按 `((bearing+15)/30) mod 12` 重新分扇,扇区中心能原样落回同一扇。

### 3.2 可选校验 `*HH`
行尾可加 `*HH`:`HH` = `*` 之前**整行所有字节的异或**,2 位十六进制(大小写都行)。
A7Z **只在有 `*` 时**校验,不过的整行直接丢。例:
```
RADAR:1025,135.0,29.8,19.2*4B\n
```
（算法:`x=0; for b in 行字节(到*前): x^=b; 输出 "*%02X"%x`）

### 3.3 MTU 与分片(重要)
- 连上后中央会协商较大的 **ATT MTU**(支持到 ~247)。一个 Notify 最多 `MTU-3` 字节。
- **一行超过单个 Notify 时,拆成连续多个 Notify 包发**。A7Z 按 `\n` 重组,**不需要你加分片头** —— `\n` 是唯一边界。文法纯 ASCII,任意处切都行。
- 实用做法:把整行(含 `\n`)按固定块大小(参考实现默认 **180 字节**)切片,逐个 Notify。**若中央没把 MTU 抬上来,把块大小设到 20** 最稳。
- 稀疏行通常很短(1–4 个目标 ≈ 几十字节),一般一个 Notify 就够;12 满扇才需要拆。

### 3.4 样例
```
RADAR:1024,135.0,30.4,18.0|180.0,95.0,0.0|225.0,62.1,8.0\n
        └右后 30.4m → 眼镜右下红弧
                      └正后 95m → 正下绿弧
                                  └左后 62m → 左下琥珀弧
RADAR_OK:1\n     （心跳,无目标也发)
RADAR_OK:0\n     （雷达转停 → 眼镜整环熄灭)
```

---

## 4. 节流 / 心跳

| 行 | 频率 |
|----|------|
| `RADAR:`(仅有 ≥1 目标时发) | **10 Hz** |
| `RADAR_OK:` 心跳 | **≥2 Hz**(且 0↔1 跳变立即发) |

> ⚠️ **心跳是硬要求**:A7Z 端 **4 秒**没收到任何 Notify 就认为链路死了、断开重连。
> 所以哪怕一直没目标,也要至少每 <1 秒发点东西(发 `RADAR_OK:1` 即可)。
> 连接间隔(conn interval)做到 **15–30ms** 才扛得住 10Hz。

---

## 5. 怎么从 VLP-16 算出 `bearing` / `dist`(生产逻辑)

VLP-16 UDP 包:**1206 字节**,头 `0xFF 0xEE`。结构 = 12 个 block,每 block:
`flag(u16) + az(u16) + 32 通道 ×(dist(u16) + refl(u8))`,末尾 `ts(u32)+factory(u2)`。32 通道 = 2 次 firing × 16 激光线。

换算:
- **方位角**:`az_度 = az / 100.0`(0.01° 单位);第 2 firing 用插值半角 `az + Δaz/2`。
- **距离**:`dist_米 = dist × 0.002`(2mm 单位)。
- **俯仰角**(16 线固定):`OMEGA = [-15,1,-13,3,-11,5,-9,7,-7,9,-5,11,-3,13,-1,15]°`;高度 `z = dist_米 × sin(OMEGA)`。

处理:
1. **过滤**:丢地面(`z < ZMIN`,按安装高度调,参考默认 -1.0m)、丢近身(`r < 0.5m`)、丢超距(`r > 200m`)。
2. **转车头系**:`bearing = (az_度 − az0) mod 360`。**`az0` = VLP-16 朝车头方向的安装方位角**(必须标定;台架朝前则 `az0=0`)。**把你用的 `az0` 记下来。**
3. **分 12 扇取最近**:`扇号 = floor((bearing+15)/30) mod 12`(扇 0 居中于 0°,与 A7Z 一致);每扇保留**最小** `dist`。
4. 整圈(方位回绕,即本包首方位 < 上一包首方位 − 180)算一次,发一行 `RADAR:`。
5. `closing` 选填:逐圈对同一扇 `−Δdist/Δt`;不做就 `0`。

（这段逻辑参考实现已写好且与 A7Z 消费端对齐校验过,直接用。)

---

## 6. 连接生命周期

- 广播 **connectable**,timeout=0(常驻)。LE 随机地址 OK(A7Z 按名认)。
- 只服务一个中央(A7Z)。连上后支持 **MTU 交换**(建议 ≥185)。
- **断开后 1 秒内恢复广播**,让 A7Z 重新发现重连。
- 无需配对/绑定(just-works);A7Z 不写你、不需要回 ACK(BLE 链路层自带)。

---

## 7. 验收标准(A7Z 侧怎么算你做对了)

A7Z 那边会:① 按名 `ar_radar` 连上你;② 订阅 `…0006`;③ 把你的行喂给眼镜的解析器画环。
对的话:
- A7Z 日志出现 `radar L2CAP ATT connected` + `radar threat-line char located` + `radar notify enabled`。
- 持续收到 `radar frame stream alive`(说明 Notify 在流)。
- 你发 `RADAR_OK:1` 但没威胁 → 眼镜环是**淡的常驻一圈**(在线但无目标)。
- 你发某扇威胁(如 `RADAR:N,90,30,0`)→ 眼镜**右侧(3 点钟)亮一段弧**,<40m 红、40–89m 琥珀、≥90m 绿,且会随 `bearing` 移到对应方向。
- 断你电 → A7Z 几秒后环熄灭(fail-render),再上电会自动重连。

---

## 8. 常见坑

- **🔴 广播太慢 / connectable 关 → A7Z 连不上(实测头号坑,2026-06-21)**:BlueZ 默认广播间隔 ~1.28s 且 connectable 默认**关**;A7Z 的 AIC8800 裸 L2CAP 连接期扫描在拥挤 RF(300+ 设备)里抓不到慢广播 → `LE Create Connection` 超时(HCI `Unknown Connection Identifier 0x02`,偶尔 `0x3e`)。**必须**:(1) `btmgmt -i hci0 connectable on`;(2) 广播间隔设快(~60ms):`echo 96 > /sys/kernel/debug/bluetooth/hci0/adv_min_interval` 并同样设 `adv_max_interval`,**在起广播前设**(放进 systemd `ExecStartPre`;debugfs 重启会丢)。设快后裸连一次成功、稳定流(实测 frames=256+)。头盔/手套天生广播快所以一直能连;bluez-peripheral 必须手动设这两项。
- **不能用广播/组播发数据** —— A7Z 是 WiFi-only 收不到雷达的有线 UDP 广播,所以才走 BLE 被连。你就是 GATT Notify。
- **frame_id 不递增 → 帧被丢**(A7Z 按序号丢旧帧)。
- **不发心跳 → 4s 被判死、反复重连 churn**。
- **`bearing` 方向搞反**:务必 0=正前、顺时针。`az0` 标定错会整体偏转。
- 板上 `bluetoothd` 没跑 / 适配器没 powered → 广播不出来。
- 长行没拆、MTU 又没抬 → Notify 被截断丢字节。

---

## 9. 起步

**第 0 步:先跑极简冒烟版,验证 BLE 链路**(无 LiDAR、无 numpy,推一个绕圈假威胁;眼镜上看到一段弧绕圈移动、颜色随距离变 = 链路通):
```bash
sudo pip install bluez-peripheral
sudo python3 ref/ar_radar_ble_min.py
```

**接真雷达**(冒烟通过后):
```bash
sudo pip install bluez-peripheral numpy
sudo AR_RADAR_AZ0=<你的前向安装方位> python3 ref/ar_radar_ble_peripheral.py
# 可选:AR_RADAR_ZMIN(地面门)、AR_RADAR_CHUNK(MTU没抬设20)、AR_RADAR_CHECKSUM=1、LIDAR_UDP
```
参考实现已实现 §2–§6 全部;你主要需要:确认 GATT/广播在你板子的 BlueZ 上注册成功、标定 `az0`、按实际安装高度调 `ZMIN`。
