# FCM360W 智能手套固件 (QuecPython + C 下沉判定)

> 子系统 id: `gloves-fw`　仓库根: `E:/2026socgit`　深挖目录: `esp_gloves/`
> 状态: 2026-06-13 端到端验证通过 —— 5 指 + IMU 实时,C 固件 ~28fps 流控有界延迟,0 丢帧。
> 生产路径 = 方案 C(Eswin SDK 自编 C 固件);QuecPython 路径为等价备份实现。

---

## 1. 概述

FCM360W 智能手套是骑行头盔融合系统中的**手势/弯曲输入外设平面**。左右各一只:

- **左手 `glove_L`** —— 弯曲(flex)手套,5 路电阻式弯曲传感器。
- **右手 `glove_R`** —— 压感(pressure)手套,5 路压力传感器。

两只手套硬件板完全相同(同一块 FCM360X EVB + 同一块传感扩展板:ADS1115×4 + 片上 AUX ADC + MPU6500/6050),**唯一差别是校准数据**(`calib_L.json` / `calib_R.json`)与固件里 `#define GLOVE_HAND`。

在系统中的位置(数据链):

```
手套 FCM360W(采集 + 逐指判定) --BLE notify--> A7Z ar-ble-hub(只融合 IMU + 组合手势)
                                              --> /run/ar-helmet.sock --> ar-hud
```

**架构核心分工(A7Z 架构约定)**:判定"每根手指是否弯曲/按下"这件事**下沉到手套端**完成。手套只上报**逐指布尔量(bend[i]=0 或 1000)+ 原始 IMU**;`FLAG_CALIBRATED` 标志位告诉 A7Z 这些 bend 值已是最终结论、无需再归一化(见 ar-ble-hub `main.rs`)。A7Z 只做 IMU 姿态融合与手势组合,不碰弯曲判定。归一化/姿态融合/平滑对上位机可视化 (`bletest/pc_glove_viz.py`) 而言仍全在 GUI 侧,但对生产 A7Z 链路,弯曲已在手套判好。

本子系统实际交付了**三条并行技术路线**(见 §7):
- **方案 C(生产)**: Eswin SDK 自编 C 固件 `glove_fw_c/`,寄存器直驱传感器 + 原生 128-bit UUID GATT Server。
- **方案 A(备份/PoC)**: QuecPython 采集 + CLI 固件隐藏 GATT Server,经 UART2→UART0 飞线桥接 (`glove_fw/`)。
- **PC 桥(开发期)**: `bletest/pc_glove_bridge.py` 在开发期替代板上飞线,把 REPL 判定帧转发进 CLI notify。

---

## 2. 硬件与平台

### 2.1 模组 / 芯片 / 固件

| 项 | 值 |
| --- | --- |
| 模组 | Quectel **FCM360W**(WiFi + BLE 二合一) |
| 主芯片 | Eswin **ECR6600F**(Andes NDS32 内核,工具链 `nds32le-elf-mculib-v3s`) |
| 板型 | **FCM360X EVB V1.3 / QTMF0129DP** |
| QuecPython 固件(OCPU) | `FCM360WAAR02A01M04_OCPU_QPY`(v1.12,banner `Wed_Jun_5_2024_4:11:04_PM`,Release 1.13.0,QPY V0001) |
| CLI 固件 | `FCM360WAAR11A02_CC.bin` |
| 底层 SDK | `ECR6600F_v2.1.64_yiyuan`(BLE 栈为预编译库 `libs/libps_ble.a` + 头文件 `include/PS/ble/bluetooth.h`) |
| SN | `P1N25AA0Y00192508` |
| USB 转串 | **CH342 双口**(A 口 = CLI 控制台,B 口 = QuecPython REPL) |

### 2.2 MAC 地址

| 接口 | 地址 |
| --- | --- |
| STA | `00:9c:17:26:50:d0`(手套设备主 MAC,记忆库中 glove_L addr) |
| AP | `00:9c:17:26:50:d1` |
| BLE | `00:9c:17:26:48:59` |

### 2.3 串口 / 波特率

| 口 | CH342 端 | 用途 | 波特率 |
| --- | --- | --- | --- |
| **COM88 / COM61** | A 口 | CLI 独立控制台(AT 类命令) | 115200(烧录 921600) |
| **COM89 / COM60** | B 口 | QuecPython REPL(raw REPL) | 115200 |

> 左手默认 A=88 / B=COM89;右手默认 A=61 / B=COM60。校准工具默认 `--port COM60 --hand R`。

### 2.4 传感器与关键引脚(C 固件实际使用)

| 传感器 | I2C 地址 | 通道/寄存器 | 说明 |
| --- | --- | --- | --- |
| **MPU6500/6050**(IMU) | `0x68` | WHO_AM_I `0x75`(期望 `0x70`);burst 从 `0x3B` 读 14 字节 | 原始加速度 + 陀螺 |
| **ADS1115**(4 路弯曲/压力) | `0x48` | AIN0..3 轮询;config 寄存器 `0x01`,conversion 寄存器 `0x00` | 单端 vs GND |
| **片上 AUX ADC**(第 5 路) | — | `DRV_ADC_A_INPUT_GPIO_0`,pad `IO_MUX_GPIO14`/`FUNC_GPIO14_AUX_0` | 第 5 指,返回**微伏** |

| 信号 | 引脚 | 备注 |
| --- | --- | --- |
| I2C SCL | **GPIO2**(J2-9,`I2C_SCL_USED_GPIO2`) | 与 SPI0 主路互斥 |
| I2C SDA | **GPIO3**(J2-8,`I2C_SDA_USED_GPIO3`) | 与 SPI0 主路互斥 |
| 第 5 路 AUX ADC 输入 | **GPIO14**(J1-10,AUX_0) | 单端读**必须** `signal_b = VREF_BUFFER` |
| UART2 TX(QPY 桥) | **GPIO13**(J2-5) | 飞线 → UART0 RX |
| UART2 RX(QPY 桥) | **GPIO17**(J2-4) | 飞线 ← UART0 TX |
| UART0 TX(CLI) | **GPIO6**(J1-3) | CH342-B / 飞线 |
| UART0 RX(CLI) | **GPIO5**(J1-2) | CH342-B / 飞线 |
| BOOT(救砖) | **J2-11** 短接 **J2-12(GND)** | 进下载模式 |

> I2C 需外接上拉(推荐 4.7kΩ 接 3V3)。GPIO2/GPIO3 SPI0 与 I2C0 主路共用不可同时启用。ADC 通道 ADC0 = GPIO4(J1-9),量程 0~3.3V。

---

## 3. 软件架构与关键模块

### 3.1 C 固件(生产,`glove_fw_c/`)

`src/glove_app.c`(722 行,应用全部逻辑)是整套生产固件核心,原生实现 ar-network-spec §21:

- **带超时寄存器级 I2C 层**(`gi2c_*`):自己驱动 ATCIIC100 寄存器(`glove_i2c_regs_t` 映射到 `MEM_BASE_I2C`),**开中断**并按微秒超时轮询 `Status`(`gi2c_wait`,步进 `os_usdelay(20)`),超时即清 FIFO/清标志并限速打印(1/64)。规避 SDK 驱动关中断死等导致的看门狗复位。
- **AUX ADC + RF 寄存器快照/恢复**(`flex4_read_mv`):读 ADC 前快照 `0x203000`/`0x20307C`(AUX_ADC_0)/`0x203080`(AUX_ADC_1)/`0x203098`(RF_CTRL_38),`hal_adc_get_single()` 后逐一写回,并重申 I2C 引脚复用。
- **逐指判定**(`judge_norm` + Schmitt):把每通道 raw 归一化到 0..1000(open→0,fist→1000),再用滞回 Schmitt(进 `JUDGE_HI=575`,出 `JUDGE_LO=425`,容差带 150)得稳定布尔,经 `s_slot[]` finger_map 落到 thumb..pinky。
- **BLE GATT Server**:3 特征(input notify / status notify / ctrl write),128-bit UUID,membership UUID 进 ADV;`glove_gap_cb`/`glove_gatt_cb` 回调**只置标志、绝不 printf**。
- **主任务** `glove_task`:传感器扫描 → 判定 → notify 双重流控(信用 2 帧 + 25ms 时间地板)→ 1Hz 状态帧与日志。
- 顶部 `#define GLOVE_HAND 0/1` 切左右手,重编即得 `glove_L`/`glove_R`。

`src/main.c`:对 SDK standalone 板 `main.c` 的改动 —— demo apps 剥离,`ble_main()` 后调 `glove_app_init()`(创建 `glove_app` 任务,优先级 `BLE_APPS_PRIORITY`,栈 `BLE_APPS_STACK_SIZE`);保留 `drv_adc_init()`+`get_volt_calibrate_data()`(hal_adc 依赖),WiFi 事件全走默认处理。
`src/Make.defs` / `defconfig`:把 `app/src/glove_app.c` 加入 `CSRCS`,配置 BLE。

### 3.2 QuecPython 固件(备份/PoC,`glove_fw/`)

按 spec 22 走 CLI 桥接路径(QPY 自己的 BLE API 在本模组损坏):

| 文件 | 职责 |
| --- | --- |
| `_main.py` | 启动编排:BLE bring-up → 订阅后按 `RATE_HZ`(默认 25,可升 50)推 input 帧 → 1Hz status → control 分发;`ble.cmd_fail_streak>=5` 触发全量重init。 |
| `glove_ble.py` | `BleCli` 类:独占 UART2、维护 CLI BLE 状态机;`_reader` 后台线程(栈 8KB)解析 CLI 事件行(Connect/Disconnect/CCCD/write_data);`notify()` fire-and-forget 发 `ble notify <conn> 19 <hex>`。 |
| `glove_sensors.py` | `Sensors` 类:I2C0 FAST_MODE 读 ADS1115×4 + ADC0 + MPU6050,与 C 固件同款判定(HI=575/LO=425 滞回),`read_judged()` 返回 thumb..pinky bend + raw acc/gyr。 |
| `glove_frame.py` | spec 21/22 帧编解码:`build_input`(36B raw-IMU payload)/`build_status`/`parse_control`,CRC-8/SMBUS。 |
| `wifi_ap.py` | 可选调试 WiFi AP。 |
| `host_test_frame.py` | 主机侧帧测试。 |

`glove_fw_judged.py`(仓库根):独立的 REPL 注入版判定流,打印 `F,<80-hex>,<bits>`,供 PC 桥转发。

### 3.3 校准与桥接工具(PC 侧,Python)

| 文件 | 职责 |
| --- | --- |
| `calibrate_gloves.py` | 命令行引导校准(raw/baseline/finger/fist/level/save),自动发现"哪个通道对应哪根手指"(按相对静息偏差最大者),输出 `calib_<hand>.json`。 |
| `glove_calib_server.py` | 可视化校准服务器(8770 端口,内嵌单页终端风 HTML),实时 5 通道柱状 + IMU + 引导校准 + 自动通道映射。 |
| `bletest/pc_glove_bridge.py` | 开发期 PC 桥:COM89 REPL 判定帧流 → COM88 CLI `ble notify`,**原样转发 hex**,不做归一化。含 REPL 聋自愈(reboot 重试)。 |
| `bletest/stream_sensors_repl.py` | 注入到 REPL 的快速传感器流(~15Hz,`D,ax,ay,az,gx,gy,gz,b0..b4`)。 |

---

## 4. 关键文件清单

| 路径 | 作用 |
| --- | --- |
| `esp_gloves/glove_fw_c/src/glove_app.c` | **生产 C 固件全部逻辑**(I2C/ADC/判定/BLE/主任务) |
| `esp_gloves/glove_fw_c/src/main.c` | SDK 板 main 改动(挂 `glove_app_init`) |
| `esp_gloves/glove_fw_c/src/Make.defs` / `defconfig` | 构建配置 |
| `esp_gloves/glove_fw_c/build_scripts/build_glove.sh` | WSL 全量构建 |
| `esp_gloves/glove_fw_c/build_scripts/make_cpuonly2.sh` | 打 cpu-only allinone 镜像(无 uboot) |
| `esp_gloves/glove_fw_c/build_scripts/find_pc.sh` | 崩溃 PC→函数定位 |
| `esp_gloves/glove_fw_c/flash/do_flash.py` | 免按键烧录(COM88 敲 + COM89 软复位) |
| `esp_gloves/glove_fw_c/flash/recover_loop2.py` | 救砖循环(配 BOOT 跳线) |
| `esp_gloves/glove_fw_c/images/cpuonly_glove_allinone.bin` | 手套固件镜像 |
| `esp_gloves/glove_fw_c/images/cpuonly_official_allinone.bin` | QPY 一键回滚镜像 |
| `esp_gloves/glove_fw/*.py` | QuecPython 备份固件(_main/ble/sensors/frame/wifi_ap) |
| `esp_gloves/glove_fw_judged.py` | REPL 注入判定流(输出 `F,<hex>,<bits>`) |
| `esp_gloves/calibrate_gloves.py` | 命令行引导校准工具 |
| `esp_gloves/glove_calib_server.py` | 可视化校准服务器(8770) |
| `esp_gloves/calib_L.json` / `calib_R.json` | 左/右手校准数据 |
| `esp_gloves/bletest/pc_glove_bridge.py` | 开发期 PC BLE 桥 |
| `esp_gloves/FCM360W_BLE修复报告.md` | GATT 修复全过程 + 五条军规 |
| `esp_gloves/FCM360W_引脚功能表.md` | EVB 引脚对照 |
| `esp_gloves/device_info.md` | 模组能力/MAC/GPIO 摸底 |
| `esp_gloves/firmware_archive/` | 官方固件存档 + SHA256 |

---

## 5. 协议与数据格式

### 5.1 128-bit UUID(spec 21 §2.1,little-endian uuid128[])

模板 `GLOVE_UUID_BYTES(b0)` = `{ b0,0x00,0x3a,0x5b,0x6f,0x9d,0x10,0x9a, 0x3e,0x4c,0x21,0x9b,0x00,0x7a,0x8e,0x5c }`,b0 区分成员:

| 角色 | b0 | 用途 |
| --- | --- | --- |
| Membership | `...0000` | 进 ADV(完整 128-bit 列表,`0x11 0x07`) |
| Service | `...0001` | Primary Service,进 SCAN RSP |
| Input | `...0002` | notify + read,input 帧(value_len 64) |
| Status | `...0003` | notify + read,状态(value_len 16) |
| Ctrl | `...0004` | write / write-no-rsp(value_len 32) |

> CLI 桥接备份路径用的是固定 16-bit UUID:服务 `0x180B`(handle 14),写 `0x2A2D`(h16),notify `0x2A2F`(h19,CCCD h20=0x14),读写 `0x2A2E`(h22)。

### 5.2 Input 帧(40 字节二进制,spec 21 §3/§4)

```
偏移  字段
[0]   SOF   = 0xAB
[1]   LEN   = 36
[2]   hdr   = (0x1<<4)|hand      (协议版本 1 | 手 0/1)
[3]   seq   (0..255)
[4]   gesture (设备恒 0,手势在 A7Z 组合)
[5]   flags = FLAG_IMU_OK(0x01) | FLAG_CALIBRATED(0x02)
[6..15]  bend[5]  int16 LE,每指 0 或 1000(已判定布尔)
[16..23] quat 占位: 32767,0,0,0(单位四元数;A7Z 融合)
[24..25] aux  int16
[26..31] acc[3] int16 (mg)
[32..37] gyr[3] int16 (0.01 dps)
[38]  CRC8  = crc8_smbus(f[1..37])   (poly 0x07,init 0x00,MSB-first)
[39]  EOF   = 0x5A
```

> 加速度换算 `acc_mg = raw*1000/16384`(±2g);陀螺 `gyr01 = raw*50000/32768`(±500dps→0.01dps)。over CLI 桥时整帧再 hex 编码(80 字符小写)。

### 5.3 Status 帧(8 字节,1Hz)

`[0]电量% [1]flags [2]温度(0x80=n/a) [3]FW_VER [4..5]uptime_s LE [6]rate_hz [7]hand`。

### 5.4 Control 命令(spec 21 §7,ctrl 特征写)

| 命令 | 值 | 处理 |
| --- | --- | --- |
| CMD_HAPTIC | `0x01` | TODO PWM 马达 |
| CMD_CALIB_START | `0x02` | 重启 auto-learn(min/max 复位) |
| CMD_CAPTURE_OPEN/FIST | `0x03`/`0x04` | 预留 |
| CMD_ZERO_IMU | `0x05` | 融合在 A7Z,仅 aux 基线复位 |
| CMD_SET_RATE | `0x06` | 参数 20..100 Hz 生效 |
| CMD_SET_RAW_IMU | `0x07` | 恒开、忽略 |
| CMD_SLEEP / WAKE | `0x08`/`0x09` | 暂停/恢复推流 |

### 5.5 校准 JSON schema(`calib_<hand>.json`)

```json
{ "hand":"R", "open":[5], "fist":[5], "imu_level":[3],
  "finger_map":[5 个手指名], "finger_pressed":{手指:按下值} }
```
通道顺序 = ADS AIN0..3 然后片上 ADC0。左手 open=[232,499,451,404,873] fist=[1,59,38,37,123],map=[thumb,index,pinky,ring,middle];右手 open=[24,55,27,23,33] fist=[8354,18122,16415,16353,2046],map=[ring,pinky,thumb,index,middle]。

### 5.6 CLI BLE 命令序列(每次上电执行一次,非持久)

```text
ble_switch_mode ecr_ble_cmd    # 解锁隐藏 GATT Server(重启还原)
ble init 0                     # 0=slave 注册 GATT 表
ble set_dev_name glove_L       # 写客户 NV(持久)
ble start_adv 1 0x30 0x30 7    # type=1 可连接,30ms,ch 37/38/39
ble notify 1 19 <hex>          # 推 input 帧
ble set_char_value 1 22 <hex>  # 更新状态
```

---

## 6. 数据流与工作流程

C 固件主循环(`glove_task`,`glove_app.c`):

1. `os_msleep(5000)` 等 BLE 栈稳定 → `sensors_init()`(I2C init + MPU 唤醒配置 + AUX pad 复用) → ADS 4 通道预热。
2. 设名 → `glove_gatt_register()`(注册 3 特征)→ `glove_adv_data_set()` → `glove_adv_start()`(adv 30~50ms,ch 0x07)。
3. 循环(周期 `1000/rate_hz`,I2C 错误 >200 降到 250ms 保活):
   - `mpu_read_burst` 读 IMU → 换算 mg / 0.01dps;
   - 读 ADS 当前通道(拒 `<-2000` 噪声尖峰)→ 轮换 mux 到下一通道;
   - 每 4 loop 读一次 AUX ADC(第 5 指)并重申 I2C pad;
   - 逐通道 `judge_norm` + Schmitt 滞回 → bend[slot];
   - 流控:`s_input_on && !s_paused && s_tx_credit>0 && tx_gap_ms>=25 && link_ok` 才 `send_input_frame`;
   - 每 ~1s 发 status 帧 + 打日志。
4. 断连回调即重启广播(<1s)。

```mermaid
flowchart LR
  subgraph GLOVE["手套 FCM360W(ECR6600F)"]
    SENS["ADS1115 x4 + AUX ADC + MPU6500"]
    JUDGE["逐指判定 judge_norm + Schmitt 滞回"]
    FRAME["40B 二进制帧 SOF/LEN/CRC8/EOF"]
    FLOW["双重流控 信用2帧 + 25ms 地板"]
    SENS --> JUDGE --> FRAME --> FLOW
  end
  FLOW -->|"BLE notify input 特征"| A7Z["A7Z ar-ble-hub 只融合IMU+组合手势"]
  A7Z -->|"/run/ar-helmet.sock"| HUD["ar-hud"]
  PC["PC 校准工具 calib_hand.json"] -.->|"通道→手指映射/open/fist"| JUDGE
```

QuecPython 备份路径(开发期):PC 桥 `pc_glove_bridge.py` 打开 COM88(CLI)+COM89(REPL),CLI 三步解锁+广播,REPL 注入 `glove_fw_judged.py`,把 `F,<hex>,<bits>` 行的 hex 原样转发到 `ble notify 1 19`。

---

## 7. 关键技术与攻坚

1. **QPY 自定义 GATT 注册不上(根本卡点)**
   - 问题:`addService/addChara` 返 0,但 `addOrClearService(1,mode)` 与 `addCharaDesc`(CCCD 0x2902)**恒返 -1**,Client 只看到 0x1800/0x1801。两块板复现。
   - 根因:BLE 协议栈开机即被 CLI 固件(配网服务)拉起,`serverInit` 之后 `getStatus()` 就是 1;QPY 既停不掉也写不进表 —— 锅在 QPY 包装层/模式互斥,协议栈本身健康。官方已 EOL("暂时没有后续维护计划",V0001 为最终版)。
   - 解决:三条路线。① 发现 CLI 固件内置隐藏 GATT Server 子命令,`ble_switch_mode ecr_ble_cmd` 解锁不刷机可用(方案 A);② FCM360W 做 Client(方案 B);③ **Eswin SDK 自编 C 固件(方案 C,最终生产)**。

2. **uboot/stub/分区表永不进镜像**
   - 问题:SDK uboot V1.3.1 在本板不引导,砖过一次(经 BOOT J2-11+GND 跳线 + `recover_loop2.py` 救回)。
   - 解决:cpu-only allinone 镜像用官方 stub **V1.3.5** 当下载桩、官方分区表原样重写,**不含 uboot**(`make_cpuonly2.sh`)。

3. **SDK I2C 驱动不可用 → 看门狗复位循环**
   - 根因:SDK 驱动关中断死等任何 NACK/卡顿。
   - 解决:`glove_app.c` 内置带超时的寄存器级 I2C(ATCIIC100),开中断 + 微秒超时 + 诊断(SCL/SDA 线电平、TPM 时序倍率扫描)。QPY 侧对应用 `I2C.FAST_MODE`。

4. **BLE 回调里严禁 os_printf**
   - 根因:ble-task 栈余量仅 ~600B,printf 即栈溢出(崩在 `os_check_regs` 栈哨兵)。
   - 解决:`glove_gap_cb`/`glove_gatt_cb` 只置标志,所有打印移出回调。

5. **AUX ADC 与 BLE 射频共用模拟寄存器**
   - 根因:读 ADC(VREF-buffer 模式)会改动 `0x203000` 区寄存器,下一次 GATT 操作即崩(ble-task trap)。且驱动返回**微伏**,单端模式必须 `signal_b=VREF_BUFFER`。
   - 解决:读前快照 `0x203000/0x20307C/0x203080/0x203098` 四寄存器、读后恢复,并重申 I2C 引脚复用(`flex4_read_mv`)。

6. **notify 必须双重流控**
   - 根因:栈的 NOTIFY_TX 事件是"入队即回调",纯信用制会被骗、队列堆积、延迟发散。
   - 解决:信用制(`GLOVE_TX_CREDITS=2`)**叠加 25ms 时间地板**(40Hz 上限 < 链路实测 55Hz),队列不增长,延迟有界 ≤2 帧(~150ms)。裸跑无流控 84-100Hz;有界后 ~28Hz、0 丢帧。

7. **Windows 连接 300ms 即断**
   - 根因:早期 bleak 调过 `pair()`,Windows 留失效配对记录 + 缓存旧 GATT 库,每连即尝试加密失败断(`Disconnect_Reason=0x13`)。
   - 解决:`BleakClient(addr).unpair()` + `winrt=dict(use_cached_services=False)`(或 `pnputil /remove-device`)。

8. **COM89 REPL "聋"**
   - 定位:只聋**接收方向**(发送/banner 正常),整机重启后恢复;`pc_glove_bridge` 有 reboot 自愈重试。`nv_amt`(0x1FE000)存 MAC/SN/校准,**全片擦除不可再生**,刷机务必按分区。

---

## 8. 部署 / 运行 / 状态

### 8.1 C 固件构建与烧录(WSL,约 2 分钟)

```bash
# WSL(SDK 解压在 ~/ecr6600,自带工具链;首次需 apt install libc6-i386)
bash build_glove.sh     # 同步 src/ 改动并 make(GCC nds32le-elf-mculib-v3s)
bash make_cpuonly2.sh   # 打 cpu-only allinone(官方 stub V1.3.5 + 官方分区表,无 uboot)
# Windows
python do_flash.py <路径>\cpuonly_glove_allinone.bin       # 刷手套
python do_flash.py <路径>\cpuonly_official_allinone.bin    # 一键回 QPY
```

- 免按键烧录:`EswinFlashTool.exe -p 88 -b 921600 -syncTimeout 30000 -file allinone.bin`,进 sync 等待后经 COM89 软复位(`reboot` / `Power.powerRestart()`)让 bootloader 被工具接住。工具自带 flowcontrol 自动复位在本板**无效**。`do_flash.py` 最多重试 10 次。
- 救砖:J2-11(BOOT)短接 J2-12(GND)→ 拔插 USB → `recover_loop2.py` 自动接住。
- 右手:`python do_flash.py <img> 61 COM60`。

### 8.2 QuecPython 备份固件部署

拷 `glove_fw/*.py` 到 `/usr/`,`_main.py` 自动运行。硬件前提:两根 UART 桥接飞线 J2-5(UART2 TX)→J1-2(UART0 RX),J1-3(UART0 TX)→J2-4(UART2 RX);**CH342 USB 调试时须拔掉飞线**。校准文件放 `/usr/calib.json`。

### 8.3 校准运维

```bash
python glove_calib_server.py --port COM60 --hand R   # 浏览器 http://localhost:8770
# 或命令行:
python calibrate_gloves.py --port COM60 --hand R baseline / finger thumb / fist / level / save
```
端口静默时工具自动向 REPL 注入 `bletest/stream_sensors_repl.py`(~15Hz)。左手固件调试流 ~0.8Hz,`fw` 格式采样窗自动放宽到 ≥8s。

### 8.4 状态

- **2026-06-13 端到端验证通过**:C 固件生产路径,5 指 + IMU 实时,~28fps 流控有界(≤2 帧延迟),0 丢帧;超过 CLI 桥方案(15.8Hz)。
- 官方固件已存档(`QPY_OCPU_V0001_FCM360W_FW.zip` SHA256 `c0ea7552...b08009`;BETA0001 `33264426...1bde0a`),防官网下架。
- 遗留:CMD_HAPTIC PWM 马达未接;A7Z(192.168.3.203)作为真实 Central 的现场复测。
