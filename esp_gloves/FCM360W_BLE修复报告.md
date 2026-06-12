# FCM360W 蓝牙 GATT Server 修复报告

> 日期：2026-06-11 ~ 2026-06-12
> 测试人员：Neko（自动化执行：Claude Code）
> 被测板：FCM360W（Eswin ECR6600F），CH342 双口 USB 串口
> 端口：COM88 = CLI 控制台（115200），COM89 = QuecPython REPL（115200）
> 固件：QPY `FCM360WAAR02A01M04_OCPU_QPY`（v1.12，2024-06-05）/ CLI `FCM360WAAR11A02_CC.bin`
> SDK：`ECR6600F_v2.1.64_yiyuan`
> BLE MAC：`00:9c:17:26:48:59`　SN：`P1N25AA0Y00192508`

---

## TL;DR

| 问题 | 结论 |
| --- | --- |
| QuecPython `ble.addOrClearService()` 返回 -1，自定义 GATT 服务注册不上 | **QPY API 路径无法修复**（固件级缺陷 + 官方已 EOL 停止维护） |
| FCM360W 还能不能做 BLE Server？ | **能。CLI 固件内置完整 GATT Server 命令集，`ble_switch_mode ecr_ble_cmd` 解锁后不刷机即可用**，双向数据通道已端到端实测打通 |
| 协议栈本身有没有问题？ | 没有。同一颗芯片、同一条 `ecr_ble_gatts_service_add()` 调用，CLI 路径一次成功——锅在 QPY 包装层/模式互斥 |
| 推荐方案 | 短期：CLI Server 路径（方案 A）；备选：FCM360W 做 Client（方案 B）；长期兜底：Eswin SDK 自编固件（方案 C） |

---

## 1. 问题定义

手套项目需要 FCM360W 作为 BLE Server/Peripheral，向 A7Z/电脑 notify 推送
5 路弯曲传感器 + MPU6050 数据。阻塞点：

- QuecPython `ble` 模块走 Server 流程时，`addService / addChara / addCharaValue`
  均返回 0（暂存成功），但提交 GATT 表的 `addOrClearService(1, mode)` 恒返回 **-1**，
  `addCharaDesc`（CCCD 0x2902）也返回 **-1**。
- 后果：Client 连上后只能看到系统服务 0x1800/0x1801，没有自定义服务，
  `sendNotification` 无表可发，数据通道完全堵死。
- 该现象在两块板上复现（COM32 板 12 组 profile 矩阵 + 本板），排除单板损坏。

## 2. 全量蓝牙能力摸底（2026-06-11）

方法：pyserial 经 COM89 注入一次性测试脚本（paste mode），广播窗口期 PC 并行
跑 bleak 扫描/连接，COM88 被动抓协议栈日志。三层拆分：GAP → SMP → GATT。

| 层 | 测试项 | 结果 |
| --- | --- | --- |
| API | `dir(ble)` | 45 个函数；**无任何 `smp*` 函数**（官方 SMP demo 在此固件根本跑不起来） |
| GAP | 广播自定义名 `FCM360W_TEST` | ✅ PC 扫到，RSSI -32 |
| GAP | 被 PC 连接 | ✅ 设备收到 event=16，MTU 协商 512，断连事件正常 |
| SMP | 配对 | ❌ API 不存在；OS 层配对无设备侧事件 |
| GATT | 自定义表提交 | ❌ `addCharaDesc` -1，`addOrClearService(1,1)/(1,0)` 均 -1 |
| Client | clientInit + 扫描 | ✅ 正常收到扫描上报 |
| iBeacon | API 存在 | ⚠️ `readIbeaconCfg()` -1，未深测 |

> 注：QPY 回调里 MTU 事件参数顺序与官方 demo 注释相反（args[2]=MTU=512, args[3]=handle）。
> 另一个好消息：COM89 REPL "每次枚举只能交互一次" 的老毛病未复现，可连续多会话。

## 3. 修复尝试过程（QPY 路径，全部失败）

| # | 假设 | 实验 | 结果 |
| --- | --- | --- | --- |
| 1 | 建表时序不对 | 建表+commit 放到 `gattStart` **之前**（老矩阵没测过） | ❌ -1 |
| 2 | 表内有脏数据 | `addOrClearService(0,x)` 先清再重建 | ❌ 连 clear 都 -1 |
| 3 | 配网服务占用 GATT 表 | CLI `ble_switch_mode ecr_ble_cmd` 切模式后重测 QPY commit | ❌ -1 |
| 4 | 协议栈残留状态 | 模块重启后全新状态重测 | ❌ -1 |
| 5 | 栈运行中不可写表 | 先 `gattStop` 停栈再 commit | ❌ -1；且 `gattStop` 返回 0 但 `getStatus()` 恒 1——**QPY 停不掉系统拉起的协议栈** |
| 6 | CLI 有系统 BLE 开关 | 枚举 `ble` 子命令 | 当时仅 `ble init` 命中，回 "UNUSED!!!"（伏笔见 §5） |
| 7 | 升级固件 | 查官方全部渠道 | ❌ 无更新版本（见 §4） |

**关键观察**：`serverInit` 之后、`gattStart` 之前 `getStatus()` 就已经是 1——
BLE 协议栈开机即被 CLI 固件（配网服务）拉起，QPY 既停不掉它也写不进表。

## 4. 官方支持与固件现状

- 官方论坛帖 <https://forumschinese.quectel.com/t/topic/12624>（2026-03 本人发起），
  官方回复：**"暂时没有后续维护计划"**。
- `FCM360WAAR02A01M04_OCPU_QPY (V0001, 2024-06-05)` 即最终版本，之后无任何更新。
- 官网迁移（python.quectel.com → developer.quectel.com）后固件下载入口全部失效，
  最终按 WordPress uploads 路径规律探测命中仍存活的原始文件，已完成存档：

| 文件 | 日期 | SHA256（前 16 位） |
| --- | --- | --- |
| `firmware_archive/QPY_OCPU_V0001_FCM360W_FW.zip`（= 板上当前固件） | 2024-06-05 | `c0ea7552bc3c9f62` |
| `firmware_archive/QPY_OCPU_BETA0001_FCM360W_FW.zip` | 2024-05-28 | `332644263d7403e9` |

烧录工具本地已有：thonny 插件内 `EswinFlashTool.exe`、`Downloads\QPYcom_V4.1.0\exes\FCM360W\`。
Flash 分区表实测（CLI `part all`）：主固件在 `cpu` 分区（CLI+QPY 同一 image）；
**`nv_amt`（0x1FE000）存 MAC/SN/校准，全片擦除会丢且不可再生**——刷机务必按分区烧。

## 5. 突破过程：CLI 固件隐藏的 GATT Server（2026-06-12）

### 5.1 线索链

1. 拿到 Eswin ECR6600 SDK 源码（gitee 原仓已删，github 备份
   `NonPIayerCharacter/ecr6600`，MulanPSL-2.0；github 被墙，经 gh-proxy.com 下载
   671MB，存档于 `ecr6600_sdk\`）。
2. SDK 显示 BLE 栈为预编译库 `libs/libps_ble.a` + 公开头文件
   `include/PS/ble/bluetooth.h`，含完整 GATT Server C API：
   `ecr_ble_gatts_service_add()`、`ecr_ble_gatts_value_notify()` 等。
3. **决定性发现**：`components/cli/command/cmd_ble.c` 中，CLI 固件本身就内置
   一整套 BLE GATT Server 子命令（`CLI_SUBCMD_F(ble, ...)`），底层调用与 QPY
   相同的 `ecr_ble_gatts_service_add()`。
4. 这些子命令平时被配网模式屏蔽——`ble init` 回 "UNUSED!!!" 的原因——
   而 `ble_switch_mode ecr_ble_cmd` 正是解锁开关（§3 实验 3 切了模式却只测了
   QPY，没试 CLI 命令，差一步擦肩而过）。

### 5.2 上板验证

`ble_switch_mode ecr_ble_cmd` → `ble init 0` → **GATT 表注册成功**：
3 个服务（UUID 0x180B，handle 14/24/34），每服务 3 特征：

| 特征 | UUID | 属性 | 服务0 handle |
| --- | --- | --- | --- |
| 写 | 0x2A2D | write / write-no-rsp | 16 |
| 通知 | 0x2A2F | notify / indicate | 19 |
| 读写 | 0x2A2E | read / write | 22 |

`ble start_adv 1 0x30 0x30 7` 广播成功（注意 adv_type 合法值从 1 开始，0 报
Invalid arguments）。

### 5.3 排坑：Windows 连接 300ms 即断

现象：PC 每次连接后 ~300ms 被掐断（设备端 `Disconnect_Reason=0x13`）。
根因：**6-11 测试时 bleak 调用过 `pair()`，Windows 留下失效配对记录**，
之后每次连接都尝试加密、失败即断；且 Windows 缓存了旧 GATT 数据库
（只有 0x1800/0x1801），即使连上也看不到新服务。

解决（Windows Client 必做）：

```python
await BleakClient(addr).unpair()                          # 清配对记录
BleakClient(addr, winrt=dict(use_cached_services=False))  # 禁用 GATT 缓存
```

（或管理员 `pnputil /remove-device "BTHLE\DEV_009C17264859\..."`）

### 5.4 端到端实测结果 ✅

| 项 | 结果 |
| --- | --- |
| PC 发现自定义服务 0x180B 与三特征 | ✅ |
| PC 订阅 notify (0x2A2F) | ✅ |
| **PC → 设备** 写 0x2A2D | ✅ 设备打印 `Char handle:0x10, write_data:PING_FROM_PC` |
| **设备 → PC** `ble notify 1 19 HELLO_x` | ✅ 连收 3 条 |
| MTU | ✅ 512 |
| 连接稳定性 | ✅ 30+ 秒无异常，直至测试结束 |

测试后已恢复现场：设备名写回 `FCM360W`，重启还原配网模式。

### 5.5 验证通过的完整命令序列

```text
# COM88, 115200（每次上电执行一次）
ble_switch_mode ecr_ble_cmd        # 解锁（重启后还原，非持久）
ble init 0                         # 0=slave，注册 GATT 表
ble set_dev_name GLOVE_L           # 持久化（写客户 NV）
ble show_char_handle               # 查 handle
ble start_adv 1 0x30 0x30 7        # 开广播

# 连接建立（CLI 打印 "Connect Success, conn_handle = 0x01"）后：
ble notify 1 19 <data>             # 推数据（conn=1, notify特征 handle=19）
ble set_char_value 1 22 <data>     # 更新读写特征
ble get_char_value 1 16 64         # 读 Client 写入的数据

# 断连后固件自动停广播，重连前需重发：
ble start_adv 1 0x30 0x30 7
```

## 6. 方案

### 方案 A（推荐先做）：CLI Server 路径 + UART 桥接

```text
传感器(I2C/ADC) → QuecPython 采集打包
    → machine.UART(UART2) 输出 "ble notify 1 19 <帧>\r\n"
    → 飞线：UART2 TX (J2-5) ──→ UART0 RX (J1-2)
    → CLI 固件执行命令 → BLE notify → A7Z 订阅
```

- 优点：不刷机、Server 角色保住、QPY 生态保住、A7Z 端只做标准 Central（BlueZ 订阅）。
- 限制/待验证：
  1. QPY 无法直接调 CLI（UART0 RX 来自外部引脚），需一根飞线；
     调试期 CH342-A 与飞线冲突，量产不接 CH342 则无冲突。
  2. 上电需执行一次解锁序列（可由 A7Z 或 QPY-UART2 在启动时发送）。
  3. 吞吐：CLI 命令行单条 ~50 字节、串行执行，100Hz×30B 手套帧需实测压力
     （估算 115200 波特率下命令回显+执行 ≤5ms/条，100Hz 可行但偏紧；
      可降到 50Hz 或两帧合一）。
  4. notify 数据走 CLI 参数，不能含空格/控制字符——建议 base64 或 hex 编码。

### 方案 B（架构兜底）：FCM360W 做 Client，A7Z 做 Server

- 设备端前提已全部实测成立（clientInit/扫描/写 API 健康）。
- A7Z 用 BlueZ（bless/bluezero）建 GATT Server，FCM360W `writeCharaNoRsp` 上行。
- 注意：QPY 无 SMP → A7Z 的特征不能要求加密；断线重连逻辑写在手套端。
- 仍欠一次 `ble.connect()+writeChara` 的最小实测（可用手机 nRF Connect 模拟 Server）。

### 方案 C（长期）：Eswin SDK 自编 standalone 固件

- SDK + Andes 工具链已存档（工具链为 Linux 版，需 WSL 编译）。
- 参考 `apps/ble_apps/src/example_netcfg/example_netcfg_slave.c` 直接用
  `ecr_ble_gatts_service_add()` 自定义服务，把传感器采集也写进 C 固件，
  彻底摆脱 QPY 和 CLI 的限制。
- 代价：开发量大、失去 QPY；刷机覆盖 `cpu` 分区（QPY 固件已存档可随时刷回，
  切记不要全片擦除以保住 `nv_amt`）。

### 决策建议

1. **立即**：按方案 A 做飞线 PoC——重点测 CLI 命令通道的 notify 吞吐上限。
2. 若吞吐不够 100Hz：降频/合帧，仍不够则转方案 B。
3. 方案 C 仅在 A、B 都不满足（如需要 SMP 加密、自定义 UUID、极限吞吐）时启动。

## 6.5 刷机流程实测验证（2026-06-13，全程免按键，已跑通）

用存档的官方 V0001 做了一次完整刷机演练（刷同版本，零功能损失），方案 C 的前置风险全部排除：

| 步骤 | 要点（全部实测） |
| --- | --- |
| 1. 提取镜像 | `QPY_OCPU_*.zip` 解压出的 `.bin` **本身又是个 zip**，其顶层同名 bin（~2.99MB，魔数 `oneb`）才是 EswinFlashTool 要的 all-in-one；`bin/` 目录是分区原料件（makeone.exe 的输入） |
| 2. 烧录命令 | `EswinFlashTool.exe -p 88 -b 921600 -syncTimeout 30000 -file allinone.bin`（COM88=A口；工具的 flowcontrol 自动复位在本板**无效**，必须手动触发复位） |
| 3. 免按键复位 | 工具进入 sync 等待后，经 **COM89 REPL** 执行 `from misc import Power; Power.powerRestart()` → bootloader 被工具接住，自动开始烧写 |
| 4. 结果 | Progress 5→100%，`Finished/Success`，全程 ~40 秒 |
| 5. 刷后验证 | CLI 版本一致；**STA/AP/BLE 三个 MAC 全部无损**（all-in-one 镜像只含 uboot/cpu/NV_Develop/文件系统分区，不碰 `nv_amt`/`nv_customer`，与 §14.6 分区表推断一致）；QPY REPL 正常 |

自动化脚本：`flash_tmp/do_flash.py`（工具 + 软复位编排，可直接复用于刷 SDK 自编固件）。
注意：customer_fs 分区在镜像内，**/usr 会被恢复出厂**——刷机前备份用户脚本。
COM89 "REPL 聋"的本质已定位：**只聋接收方向**（发送方向始终正常，banner/输出照常），
整机重启后恢复；刷机前先用 `1+1` 实测确认 REPL 可输入。

## 6.6 方案 C 实战:C 固件落地记录(2026-06-12 ~ 06-13,已交付)

方案 C 已完整落地并端到端验证,**最终成为生产路径**(性能远超 A/B):

| 指标 | CLI 桥方案(A) | **C 固件(交付)** |
| --- | --- | --- |
| 帧率 / 丢帧 | 15.8 Hz / 0 | **~28 Hz 流控有界 / 0**(无流控时裸跑 84-100 Hz) |
| 延迟 | 高(无背压队列堆积) | **有界 ≤2 帧(~150ms 端到端)** |
| 协议 | hex 包装 + 固定 16-bit UUID | **§21 原生:128-bit UUID + membership 广播 + 40B 二进制帧** |
| 传感器 | QPY ~18ms/I2C 事务 | 寄存器直驱 ~2ms/帧全套,**5 指 + IMU 全实时** |

**工程化要点**(完整军规见 `glove_fw_c/README.md`):
1. cpu-only 镜像(官方 stub V1.3.5 + 官方分区表,**无 uboot**)——SDK uboot V1.3.1 在本板不引导,曾致砖,经 BOOT(J2-11)+GND 跳线救回;
2. 自写带超时 I2C 层(SDK 驱动关中断死等 → 看门狗循环);
3. BLE 回调禁 printf(ble-task 栈余 ~600B,溢出崩 os_check_regs);
4. aux ADC 读取前后保存/恢复 RF 模拟块寄存器(0x203000 区)并重申 I2C 引脚——与 BLE 共存的关键,QPY 新驱动内部即如此;ADC 返回微伏、单端需 signal_b=VREF_BUFFER;
5. notify 信用制 + 25ms 时间地板双重流控(栈的 TX 事件为入队即回调,单靠信用会被骗)。

资产归档:`FCM360W_glove_complete_20260613.zip`(测试链 + QPY 固件 + C 固件源/构建/烧录/镜像)。

## 7. 资产清单

| 路径 | 内容 |
| --- | --- |
| `bletest/device_payload.py` + `run_com89_ble_test.py` | QPY 全量 BLE 测试（一次性会话） |
| `bletest/exp1_order.py` ~ `exp4_stop_first.py` | QPY commit 修复尝试矩阵 |
| `bletest/cli_ble_test.py` + `pc_ble_cli_probe.py` | **CLI Server 端到端验证（可复跑）** |
| `bletest/*.log` | 原始串口/PC 日志 |
| `firmware_archive/` | 官方固件存档 + SHA256 + 烧录要点（README.md） |
| `ecr6600_sdk/` | Eswin SDK 源码 + 工具链（cmd_ble.c、bluetooth.h 为关键参考） |
| `测试报告，待验证.md` §14 | 本报告的逐日详细记录版 |

## 8. 遗留事项

1. 方案 A 飞线 PoC：UART2→UART0 桥接 + notify 吞吐压测（需动烙铁/跳线）。
2. A7Z（192.168.3.203，测试时离线）作为真实 Central 复测一遍 §5.4。
3. 向同事确认历史"成功案例"用的是否就是 CLI 路径（高度疑似——这能解释一切）。
4. 可向 Quectel FAE 提交本报告双板证据，争取 QPY 修复（期望低，EOL 已确认）。
