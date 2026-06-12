# Glove Implementation Spec — FCM360W 主控（QuecPython + CLI BLE）

**Audience**: 手套固件工程师（QuecPython）+ `ar-ble-hub` 维护者（A7Z 侧需配合改动，见 §7）。
**Upstream protocol**: [`21-ble-glove-protocol.md`](21-ble-glove-protocol.md) — 帧格式/手势/校准语义全部沿用，本文只定义 FCM360W 上的**实现路径与偏差**。
**Status**: v1 — BLE 通道已在真板端到端验证（写入/notify/MTU512/稳定连接），传感器读取基于已实测的 I2C/ADC 能力；§8 列出待压测项。
**依据**: `E:\2026socchina\fcm360\FCM360W_BLE修复报告.md`（CLI GATT Server 路径打通过程与全部踩坑）。

---

## 0. TL;DR

- 主控 = **Quectel FCM360W**（Eswin ECR6600F，WiFi6+BLE5）。QuecPython 负责传感器采集与组帧；
  **BLE 走 CLI 固件的 GATT Server 命令集**（QPY 的 `addOrClearService` 是固件级死缺陷，已确认不可修，官方 EOL）。
- QPY ↔ CLI 之间用**两根飞线的 UART 桥**：QPY 从 UART2 发 `ble notify ...` 命令字符串，CLI 执行射频发送；CLI 的连接/断连/写入事件从 UART0 TX 回流给 QPY。
- 传感器：**4 路弯曲 → ADS1115（I2C 0x48）**，**第 5 路弯曲 → 板载 ADC（GPIO14/ADC0，已焊在板上）**，**MPU6050（I2C 0x68）**。
- 帧格式 = §21 的 **36 字节 raw-IMU 变体**（FCM360W 无 `math` 模块，不在端上做姿态融合，A7Z 侧跑 Madgwick），整帧 **hex-ASCII 编码**后作为 notify 数据（CLI 命令行不能携带二进制）。
- 与 §21 的强制偏差：GATT UUID 固定为 `0x180B / 0x2A2D / 0x2A2F / 0x2A2E`（CLI 写死），广播**无法携带 membership UUID**——`ar-ble-hub` 必须为手套加按名过滤例外。
- 速率：设计目标 50 Hz，**验收底线 25 Hz**（CLI 命令通道吞吐待压测，见 §8）。

---

## 1. 硬件连接

### 1.1 传感器总线

| 信号 | FCM360W 引脚 | 板边接口 | 挂载 |
|------|-------------|---------|------|
| I2C SCL | `GPIO02_I2C_SCL` | `J2-9` | ADS1115 (`0x48`, ADDR=GND) + **MPU6500** (`0x68`, AD0=GND) |
| I2C SDA | `GPIO03_I2C_SDA` | `J2-8` | 同上 |
| IMU INT | `GPIO16` | — | 可选（轮询模式不接也行） |
| 板载 ADC | `GPIO14_ADC4` | `J1-10` | flex[4]（预留，**当前空置**） |

> **实测探测结果（2026-06-12，`bletest/probe_sensors*.py`）**：
> - IMU 实为 **MPU6500**（`WHO_AM_I=0x70`，非 MPU6050 的 0x68）——寄存器兼容，
>   初始化/读取代码不变，但固件健康检查要认 `0x70`。实测数据健康（平放 Z≈1020 mg）。
> - **板载已焊的那路弯曲传感器挂在 ADS1115 `AIN0`**（1740 mV，抖动 ±3 LSB，硬分压特征），
>   不在内部 ADC 上。
> - `AIN1–3` 当前悬空（~597 mV 漂移 ±50），内部 ADC0/1/2 全空置（64 mV 死值）——
>   其余 4 路 flex 待接线。

flex 通道分配（§21 §3.1 的 `bend[]` 顺序；**bend[0] 指定为板载已焊那路**）：

| `bend[]` | 手指 | 采集路径 | 当前状态 |
|---------:|------|---------|---------|
| 0 | 拇指 thumb | ADS1115 `AIN0` | ✅ 已焊（板载），实测 1740 mV |
| 1 | 食指 index | ADS1115 `AIN1` | 待接 |
| 2 | 中指 middle | ADS1115 `AIN2` | 待接 |
| 3 | 无名指 ring | ADS1115 `AIN3` | 待接 |
| 4 | 小指 pinky | **板载 ADC（misc.ADC0，GPIO14/J1-10）** | 待接 |

> 板载那路与 ADS1115 的位宽/满量程不同（12-bit vs 15-bit有效），**不需要在原始值层面对齐**——
> §21 §6 的开合校准会把每路独立映射到 `0..1000`，量纲在校准后天然统一。

### 1.2 QPY↔CLI UART 桥（本方案的关键飞线）

| 方向 | 从 | 到 | 作用 |
|------|----|----|------|
| 命令上行 | UART2 TX `GPIO13` (`J2-5`) | UART0 RX `GPIO5` (`J1-2`) | QPY 发 `ble ...` 命令给 CLI |
| 事件下行 | UART0 TX `GPIO6` (`J1-3`) | UART2 RX `GPIO17` (`J2-4`) | CLI 的 OK/ERROR、连接/断连、Client 写入事件回流 QPY |

两端均 **115200 8N1**（CLI 控制台固定波特率）。

> ⚠️ **开发/部署冲突**：CH342 的 A 口同样驱动 UART0 RX。调试时插 USB 就不能接"命令上行"飞线
> （两个驱动源打架）。建议把 J2-5→J1-2 这根线做成**跳线帽/可插拔**：调试拔掉、部署插上。
> 事件下行线（J1-3→J2-4）与 CH342 不冲突，可常接——调试时 PC 和 QPY 同时旁听 CLI 输出。

---

## 2. 数据读取（QuecPython 侧）

### 2.1 已实测的平台约束（来自修复报告，写代码前必读）

1. `I2C.read()` **必须 `stopBit=1`**，`stopBit=0` 恒返回 -1（固件 quirk，官方未文档化）。
2. **没有 `math` 模块**（`ImportError`）——一切浮点三角函数不可用，姿态融合不在端上做。
3. 无 `@micropython.native`、无 `machine.bitstream`；纯解释执行，循环里避免无谓函数调用。
4. GPIO20-25 不可用（`Pin()` 直接崩溃），引脚规划绕开。
5. 可用模块：`machine`(I2C/UART/Timer/ExtInt)、`misc`(ADC)、`ustruct`、`ubinascii`、`utime`、`_thread`、`osTimer`。

### 2.2 ADS1115（4 路弯曲）

- 模式：**单次转换 + 轮换 MUX**（连续模式切 MUX 仍要等一个转换周期，单次更可控）。
- 数据率配置 **860 SPS**（DR=0b111），单次转换 ≈1.2 ms；PGA ±4.096 V（FSR 覆盖 3.3 V 分压）。
- 单通道一次读取的真实耗时 ≈ `写config(~0.5ms) + 等待(1.5ms) + 读conversion(~0.5ms)` ≈ **2.5–3 ms**，
  四通道全读 ≈ **10–12 ms**——这是 50 Hz 帧周期(20 ms)里最大的开销。
- **轮换采样策略（推荐）**：每帧只读 2 个 ADS 通道（round-robin），单指更新率 25 Hz、帧率保 50 Hz。
  手指弯曲的机械带宽 <10 Hz，25 Hz/指足够；`bend[]` 中未更新的通道沿用上一次值。

```python
# ADS1115 读单通道（已实测可用的寄存器路径, stopBit=1!）
import ustruct
from machine import I2C

i2c = I2C(I2C.I2C0, I2C.STANDARD_MODE)
ADS = 0x48

def ads_read(ch):                       # ch: 0..3 -> AIN0..3 vs GND
    cfg = 0x8000 | ((0x4 | ch) << 12) | (0x1 << 9) | (0x7 << 5) | 0x0003
    #     OS=1     MUX=100+ch single     PGA=±4.096   DR=860SPS    单次模式
    w = bytearray(ustruct.pack('>H', cfg))
    i2c.write(ADS, bytearray([0x01]), 1, w, 2)
    utime.sleep_ms(2)                   # 860SPS 一次转换 ~1.2ms
    buf = bytearray(2)
    i2c.read(ADS, bytearray([0x00]), 1, buf, 2, 1)   # 最后一个参数 stopBit 必须为 1
    v = ustruct.unpack('>h', buf)[0]
    return v if v > 0 else 0            # 负值（接地噪声）截到 0
```

### 2.3 MPU6500（原始 6 轴；实测 `WHO_AM_I=0x70`，寄存器兼容 MPU6050）

- 健康检查：读 `0x75` 期望 **`0x70`**（MPU6500）；以下寄存器与 MPU6050 完全同址。
- 初始化：`PWR_MGMT_1(0x6B)=0x01`（PLL 时钟）、`GYRO_CONFIG(0x1B)=0x08`（±500°/s）、
  `ACCEL_CONFIG(0x1C)=0x00`（±2g）、`CONFIG(0x1A)=0x03`（DLPF 44Hz，抑制手部抖动高频）。
- 每帧从 `0x3B` **burst 读 14 字节**（accel 6 + temp 2 + gyro 6），单次 I2C 事务 ≈1–2 ms。
- 上电做 **gyro 零偏校准**：静置取 200 帧整数平均，存 RAM（漂移参数不必持久化）；
  校准期间 `flags.IMU_OK=0`。
- 单位换算成 §21 §3.3 线格式（**纯整数运算**）：
  - `acc(mg) = raw * 1000 // 16384`（±2g 档）
  - `gyr(0.01°/s) = raw * 100 * 500 // 32768`（±500°/s 档，即 `raw*25//164` 的近似可用）

### 2.4 板载 ADC（flex[4]）

```python
from misc import ADC
adc = ADC()
raw = adc.read(ADC.ADC0)     # GPIO14/J1-10, 返回 mV（0..3300 量级）
```

每帧直读，开销 <1 ms。该通道量纲（mV）与 ADS1115（LSB）不同——见 §1.1 注，校准后统一。

### 2.5 手势与校准（端上整数实现）

- §21 §3.1 的 `gesture` 由 `bend[]`（校准后 0..1000）阈值判定：>650 视为屈、<350 视为伸，
  中间为迟滞带；连续 3 帧（≈60 ms）一致才切换，并置 `flags.GESTURE_STABLE`。
- `TAP` 用加速度模方近似：`|a|² = ax²+ay²+az²`（mg²，64-bit 整数安全），
  超过 `(2500 mg)²` 记一次冲击，`aux` 上报本帧峰值 `min(|a|peak, 32767)`。
- 开合校准（§21 §6 命令 0x02/0x03/0x04）记录每路 min/max，**持久化到 `/usr/bend_cal.json`**
  （`ujson` + `uos`，FCM360W 文件系统可用）；映射 `bend = (raw-min)*1000//(max-min)`，越界截断。

### 2.6 主循环时间预算（50 Hz / 20 ms 帧）

| 步骤 | 预算 |
|------|-----:|
| ADS1115 ×2 通道（轮换） | ~6 ms |
| MPU6050 burst 14B | ~2 ms |
| 板载 ADC | ~1 ms |
| 组帧 + CRC8 + hexlify（§3） | ~2 ms |
| UART2 发送命令（~98 字节 @115200） | ~8.5 ms |
| 余量（解释器/GC 抖动） | ~0.5 ms |

合计 ≈20 ms——**理论刚好够 50 Hz，无冗余**。因此：
- UART 发送与下一帧采样**重叠**（发送是阻塞写 FIFO，实际可在写完后立即开始采样；或 `_thread` 双线程：采样线程 + 发送线程，队列深度 2，满则丢旧帧）。
- 若实测撑不住，按 §8 降到 25 Hz（`SET_RATE` 同样支持）。

---

## 3. 蓝牙传输（CLI GATT Server 路径）

### 3.1 通道模型

```
传感器 ──I2C/ADC──> QuecPython 组帧(§21 格式, hex编码)
   └─ UART2 ──飞线──> UART0/CLI: "ble notify <conn> <handle> <hex>"
        └─ CLI 固件 ecr_ble_gatts_value_notify() ──BLE──> A7Z (ar-ble-hub)
A7Z 写 0x2A2D ──BLE──> CLI 打印 "Char handle:0x10, write_data:<hex>" ──UART0 TX──飞线──> UART2 RX ──> QPY 解析控制命令
```

### 3.2 GATT 布局（CLI 固件写死，不可改）

`ble init 0` 注册 3 个相同结构的服务；**本方案只使用服务 0**，服务 1/2 闲置。

| 角色 | UUID | Handle（实测） | §21 对应 |
|------|------|---------------:|----------|
| Primary service | `0x180B` | 14 | ~~`...0001`~~（偏差） |
| Control（A7Z→手套） | `0x2A2D` write / write-no-rsp | **16** | Control `...0004` |
| **Input frame**（notify） | `0x2A2F` notify / indicate | **19** | Input `...0002` |
| Status（读写） | `0x2A2E` read / write | **22** | Status `...0003`（降级：无 Notify，见 §3.6） |

- 特征 value 上限 252 字节；MTU 协商 512——hex 编码后的 80 字节帧绰绰有余。
- A7Z 订阅 notify 时，CLI 会在 UART0 打印 CCCD 写入事件 `Char handle:0x14, write_data:`
  （0x14=20 = notify 特征的 CCCD）——**QPY 以此判定"已订阅"，开始推流**。

### 3.3 上电初始化序列（QPY `_main.py` 经 UART2 发送）

```text
<等待 CLI 启动喷完 boot 日志，UART2 RX 静默 ≥1 s>
echoclose                       # 关回显，省下行带宽（实测 CLI help 中存在）
ble_switch_mode ecr_ble_cmd     # 解锁 BLE CLI（非持久，每次上电必须）
ble init 0                      # slave 角色，注册 GATT 表
ble set_dev_name glove_L        # 仅首次烧录执行（写 NV 持久化；glove_R 同理）
ble start_adv 1 0x30 0x30 7     # adv_type=1(可连接), interval 0x30(=30ms), 全信道
```

每条命令等 UART2 RX 出现 `OK`（超时 2 s 重发一次，再失败置 `flags` 故障位并重启流程）。

### 3.4 运行时状态机（QPY 侧，由 UART2 RX 行驱动）

| CLI 输出行（匹配子串） | 动作 |
|------------------------|------|
| `Connect Success, conn_handle = 0xNN` | 记录 `conn=NN`，进入 connected 态 |
| `Char handle:0x14, write_data:` | A7Z 已订阅 → 开始 50 Hz 推流 |
| `Char handle:0x10, write_data:<hex>` | A7Z 控制命令（§3.7），解码执行 |
| `Disconnect_Reason` | 停止推流，**立即重发 `ble start_adv 1 0x30 0x30 7`**（§21 §9 要求 1 s 内恢复广播；固件断连后自动停广播，必须补发） |
| `ERROR` / 超时无 `OK` | 计数；连续 5 次失败 → 整链路重新走 §3.3 |

### 3.5 Input 帧的线上编码（对 §21 §3 的封装偏差）

1. 按 §21 §3.0/§3.1/§3.3 组**36 字节 raw-IMU 变体** payload（`LEN=36`，`SET_RAW_IMU` 视为恒开），
   加 SOF/LEN/CRC8/EOF 信封 → **40 字节二进制**。
   - `quat_w..z` 填单位四元数 `(32767,0,0,0)` 占位，**姿态由 A7Z 用 §3.3 的 raw 字段融合**
     （FCM360W 无 math，端上不做 Madgwick）；`flags.IMU_OK` 仅表示 raw 数据有效。
2. `ubinascii.hexlify()` → **80 字符小写 hex ASCII**（CLI 命令参数不能含空格/控制字符/NUL，
   hex 是唯一稳妥编码；base64 含 `+/=`，不冒险）。
3. 经 UART2 发送：`ble notify <conn> 19 <80-hex>\r\n` —— 整条 ≈98 字节，@115200 ≈8.5 ms。
4. **A7Z 收到的 notify payload = 这 80 字节 ASCII**。hub 先 `unhexlify` 还原 40 字节，
   再走 §21 §3.0 的 SOF/CRC 校验——信封逻辑完全复用，只多一层 hex 解码。

```python
import ustruct, ubinascii

def crc8(d):                                  # CRC-8/SMBUS，与 §21 §3.0 一致
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c

def build_cmd(conn, seq, gesture, flags, bend, acc, gyr, aux):
    hdr = (0x1 << 4) | HAND                   # HAND: 0=glove_L, 1=glove_R
    payload = ustruct.pack('<BBBB5H4hh6h', hdr, seq & 0xFF, gesture, flags,
                           bend[0], bend[1], bend[2], bend[3], bend[4],
                           32767, 0, 0, 0,    # quat 占位（A7Z 侧融合）
                           aux,
                           acc[0], acc[1], acc[2], gyr[0], gyr[1], gyr[2])
    body = bytes([len(payload)]) + payload
    frame = b'\xab' + body + bytes([crc8(body), 0x5a])
    return b'ble notify %d 19 ' % conn + ubinascii.hexlify(frame) + b'\r\n'
```

### 3.6 Status 帧（对 §21 §4 的降级偏差）

CLI 的 0x2A2E 特征**没有 Notify 属性**，1 Hz 主动状态推送改为两条腿：
- QPY 每秒执行 `ble set_char_value <conn> 22 <16-hex>`（§21 §4 的 8 字节帧 hex 编码），
  A7Z **按需 Read** 0x2A2E 获取；
- 同时把 `flags`/`rate_hz` 已经随每条 Input 帧上报，Bike 模式下 A7Z 不依赖独立 Status 流。

### 3.7 Control 背道（A7Z → 手套，§21 §7 命令集）

- A7Z 把 §21 §7 命令帧 **hex 编码后**写 0x2A2D（write-no-rsp）。
  二进制裸写不可行：CLI 用 `%s` 打印 write_data，NUL 截断、不可见字符丢失。
- CLI 打印 `Char handle:0x10, write_data:0540...` → QPY `unhexlify` 后按 §7 表执行
  （`HAPTIC`/校准三连/`ZERO_IMU`→改为透传给 A7Z 无效，见下注/`SET_RATE`/`SLEEP`/`WAKE`）。
- 偏差注记：`ZERO_IMU(0x05)` 在本实现中由 **A7Z 侧融合器自己处理**（姿态在 A7Z 算），
  手套收到后仅回置 `aux` 峰值检测基线；`SET_RAW_IMU(0x07)` 恒开、忽略。

### 3.8 吞吐与时序结论

| 项 | 值 |
|---|---|
| 单帧命令长度 | ~98 字节（含命令前缀+80 hex+CRLF） |
| UART2 上行占用 | 8.5 ms/帧 @115200 → **理论上限 ~117 帧/s** |
| CLI 执行耗时 | 待压测（§8-1）；功能验证中单条 notify 往返 <100 ms 含脚本开销，纯执行预计 ~ms 级 |
| 设计速率 | 50 Hz；`SET_RATE` 支持 20–100 范围内调整，**>60 Hz 预计撞 UART 上限** |
| 验收底线 | **25 Hz**（A7Z 控制环可接受的最低输入率） |

---

## 4. 与 §21 协议的偏差清单（A7Z/hub 同学只看这张表）

| # | §21 要求 | FCM360W 实现 | 原因 |
|--:|---------|--------------|------|
| 1 | 128-bit 项目 UUID（`...0001/2/3/4`） | 固定 16-bit：svc `0x180B`，ctl `0x2A2D`，input `0x2A2F`，status `0x2A2E` | CLI 固件写死 |
| 2 | ADV 携带 membership UUID `...0000` + glove svc UUID | **广播只有 Flags + 设备名**，无法携带任何 service UUID | CLI 广播内容由固件按 NV 设备名生成 |
| 3 | notify 载荷 = 28/40 字节二进制帧 | = 56/80 字符 **hex ASCII**（解码后即 §21 二进制帧，信封校验照旧） | CLI 命令行无法携带二进制 |
| 4 | 端上四元数（Madgwick） | quat 恒为单位四元数占位，**恒发 raw-IMU 变体（LEN=36）**，A7Z 融合 | QPY 无 math 模块 |
| 5 | Status 特征 Notify 1 Hz | Status 改 Read-on-demand（QPY 每秒刷新特征值） | 0x2A2E 无 Notify 属性 |
| 6 | Control 写二进制命令 | Control 写 **hex ASCII** 命令 | CLI 事件以文本回流 |
| 7 | 50 Hz 默认 | 50 Hz 目标 / 25 Hz 底线，待压测定稿 | CLI 命令通道串行开销 |
| 8 | 连接参数 15–30 ms | 接受固件协商结果（实测 interval 0x0C=15 ms→0x30=60 ms 漂移），hub 端可发 conn param update 收紧 | CLI 侧无参数接口 |

**`ar-ble-hub` 必要改动**（§2 偏差直接后果）：
1. discovery filter 增加**按名例外**：GAP 名 `glove_L`/`glove_R` 直接放行（membership UUID 缺位）。
   名字在 NV 持久化、不带 MAC 后缀，仍满足 §21 §12 的身份锚定。
2. glove profile 增加 FCM360W 变体：按 §4 表 1/3/5/6 适配 UUID 与 hex 解码层。
   解码后的帧进既有 §3.0 校验管线，**上层(uinput/手势)零改动**。

> Windows 调试机注意（A7Z/BlueZ 不受影响）：连接前 `await BleakClient(addr).unpair()` 并加
> `winrt=dict(use_cached_services=False)`，否则撞上"残留配对记录 300ms 断链 + GATT 缓存"双坑
> （修复报告 §5.3）。

---

## 5. 上电到出流的完整时序

```
t0      FCM360W 上电，CLI 与 QPY 双子系统启动
t0+3s   QPY _main.py: UART2 静默检测过 → 发 §3.3 解锁序列（逐条等 OK）
t0+5s   ble start_adv OK → 广播中（名 glove_L，interval 30ms）
        并行：MPU6050 gyro 零偏校准（静置 200 帧，~2s）
t0+Xs   A7Z 扫描命中（按名）→ connect → CLI 报 "Connect Success conn_handle=0x01"
t0+X+1s A7Z 订阅 0x2A2F → CLI 报 CCCD 写入（handle 0x14）→ QPY 开始 50Hz 推流
之后    断连 → QPY 1s 内补发 start_adv → A7Z 自动重连（§21 §9 语义保持）
```

---

## 6. 故障语义（对 §21 §9 的映射）

| 故障 | 行为 |
|------|------|
| ADS1115 I2C 失败 | 对应 `bend[]` 沿用旧值，`flags.CALIBRATED` 不变；连续 1 s 失败 → `gesture=UNKNOWN(255)` |
| MPU6050 失败 | raw 字段发 0，`IMU_OK=0`，bend/gesture 照常（§21 §9 第 3 条） |
| CLI 命令 ERROR/超时 | 丢当前帧（`seq` 出现空洞，消费端本来就容忍）；连续 5 次 → 重走 §3.3 |
| UART2 RX 桥线脱落 | 检测不到 OK/事件 → 同上重试循环 + 板载 LED 慢闪告警 |
| 断连 | 1 s 内恢复广播（§3.4） |

---

## 7. 资产与参考

| 内容 | 位置 |
|------|------|
| BLE 修复全过程/命令序列/踩坑 | `E:\2026socchina\fcm360\FCM360W_BLE修复报告.md` |
| CLI Server 端到端验证脚本（可复跑） | `E:\2026socchina\fcm360\bletest\cli_ble_test.py` + `pc_ble_cli_probe.py` |
| Eswin SDK（cmd_ble.c = CLI 命令真源码；bluetooth.h = 底层 API） | `E:\2026socchina\fcm360\ecr6600_sdk\` |
| QPY 固件存档（V0001 终版 + SHA256，刷回保险） | `E:\2026socchina\fcm360\firmware_archive\` |
| 引脚/分区/平台 quirk 总表 | `E:\2026socchina\fcm360\测试报告，待验证.md` §2/§14 |

---

## 8. 待验证项（按优先级）

- [ ] **1. CLI notify 吞吐压测**（定 50 vs 25 Hz）：飞线接好后用
  `bletest/cli_ble_test.py` 改造为连发 1000 帧测实际帧率与丢帧率。**本规范唯一的硬风险项。**
- [ ] 2. `echoclose` 后 CLI 事件行是否仍输出（订阅/写入检测依赖它；若被一并关掉则不能用 echoclose）。
- [ ] 3. 双手套并发：两块 FCM360W 同时连 A7Z（CLI 路径单板已验证，双板并发未测）。
- [ ] 4. `ble set_char_value` 在无连接时的行为（Status 刷新是否需要 connected 前置）。
- [ ] 5. 功耗：`ql_set_sleep_mode` 与 BLE CLI 模式共存性（`SLEEP/WAKE` 命令的实现路径）。
- [ ] 6. 振动马达 PWM 引脚选型（GPIO 可用集 = 6–10, 12–16, 19，避开 GPIO20+ 崩溃区）。
