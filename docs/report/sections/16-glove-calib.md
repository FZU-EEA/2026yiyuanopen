# 手套校准工具 (glove_calib)

## 1. 概述

`glove_calib` 是运行在 **Radxa A7Z**（AR HMD 主控板）上的一次性（one-shot）**引导式手套校准工具**。它用软件渲染的 Slint 全屏界面，一步步引导佩戴者完成三类姿势采集——**张开（open）/ 逐指握拳（fist）/ 手掌水平（level）**——对每个姿势的原始传感器读数取平均，最终把结果写入 `/etc/ar-glove/calib.json`。

它在系统中的定位：

- **所属平面**：A7Z 端（`a7z_ar/`）BLE 输入子系统的“配套标定工具”，与常驻的 `ar-ble-hub`（手套 BLE 中央/网关）成对存在。
- **角色**：`glove_calib` 是标定数据的**生产者**（写 `calib.json`）；`ar-ble-hub` 是**消费者**（读该文件，并在文件变化时热重载，把每指原始 flex 归一化为 `0..1000` 的手势输入）。
- **触发方式**：手动一次性触发（`sudo systemctl start glove-calib` 或直接 `sudo /usr/local/bin/glove-calib.sh`）。它会临时接管屏幕与蓝牙射频，跑完后自动恢复常驻的戒指 UI（smart-home）与手套网关（ar-glove）。

关键设计理念：校准工具与网关**共享同一套 bluetoothd-free 的裸 L2CAP ATT 中央代码**和**同一份 `Calib` JSON 结构体**，因此采集到的标定与运行期消费的语义完全一致。

## 2. 硬件与平台

| 项 | 值 | 来源 |
|----|----|------|
| 主控板 | Radxa A7Z（AR HMD 主控，aarch64） | 源码注释 / launcher 环境 |
| 蓝牙控制器 | 板载 `hci0` | `l2cap.rs` `setup_controller()` |
| 显示 | 全屏软件渲染（A7Z PowerVR GL 栈损坏，走 winit-software） | `Cargo.toml` 注释 / `glove-calib.sh` |
| 被标定设备 | 控制手套 `glove_L` / `glove_R`（Quectel **FCM360W** MCU） | 协议规范 `21-ble-glove-protocol.md` |
| 手套传感器 | 5 路弯曲传感器（对应五指）+ 1 个 IMU | 协议规范 §0 |
| 默认手套地址 | `00:9C:17:26:50:D0`（LE public，可用 `AR_GLOVE_ADDR` 覆盖） | `l2cap.rs` `DEFAULT_GLOVE_ADDR` |

平台约束（软渲染）由 launcher 显式注入：`SLINT_BACKEND=winit-software`、`SLINT_FULLSCREEN=1`、`SLINT_SCALE_FACTOR=1.0`、`WINIT_X11_SCALE_FACTOR=1.0`，并沿用 smart-home 的 X 环境（`DISPLAY=:0`，`XAUTHORITY=/var/run/lightdm/root/:0`）。

## 3. 软件架构与关键模块

程序是单二进制 Rust 应用，界面用 Slint（build.rs 用 `fluent` 风格编译 `ui/calib.slint`）。整体是“**一条阻塞 L2CAP 读线程 + 一个 33 ms UI 定时器状态机**”，两者用 `std::sync::mpsc` 通道解耦。

- **`src/main.rs`（状态机 + UI 驱动）**
  - 定义校准流程的 `Step` 序列：`Intro → Prep(张开) → Capture(张开) →（对 5 根手指各来一组 Prep/Capture 握拳）→ Prep(水平) → Capture(水平) → Done`。
  - 逐指 fist 流程：先采一次整手 OPEN 基线，再**逐根**采集每指的弯曲值（其余手指尽量伸直），最后采水平姿势。中文提示数组 `FINGER_PREP` / `FINGER_CAP` 覆盖拇指/食指/中指/无名指/小指。
  - 每步时长写死在 `Step.secs`（Intro 3.0s，Prep 2.5s，Capture 1.5s，Level Prep 2.5s / Cap 1.5s，Done 4.0s）。
  - 定时器每 33 ms 触发：先 `rx.try_recv()` 榨干通道里的新帧；若当前步是 `Capture`，则按姿势把 `bend`（张开/握拳）或 `accel`（水平）累加进 `bend_sum`/`acc_sum` 并计数。
  - **连接判定**：`connected = 距上一帧 < 800ms`。Intro 步会**一直挂起直到手套真正在推流**（`hold_intro = Intro && !connected`），保证第一段采集窗口不会在 L2CAP 还在抢射频/连接时空跑。
  - 离开 Capture 步时求平均并存入 `Calib`：OPEN 存 5 指平均、Fist 只存**当前 active 手指**那一根的平均、Level 存 accel 三轴平均（转 `i16`）。
  - 进入 `Done` 步且尚未保存时，调用 `Calib::save(DEFAULT_PATH)`；失败信息写入 `save_err` 并在界面上显示“保存失败: …”。Done 步走完 `slint::quit_event_loop()` 退出，由 launcher 恢复常驻服务。
- **`src/glove.rs`（帧解析）**：最小化的输入帧解析器，只取校准需要的两组原始向量——`bend[5]`（u16，thumb..pinky）与 `accel[3]`（i16，mg，仅 36 字节 raw-IMU 变体才有，否则填 0）。信封与偏移严格对齐 `ar-ble-hub/glove.rs` 与协议规范 §3。含 CRC-8/SMBUS 实现。
- **`src/l2cap.rs`（裸 L2CAP ATT 中央）**：不依赖 bluetoothd，直接用 `AF_BLUETOOTH`/`BTPROTO_L2CAP` 的 `SOCK_SEQPACKET` socket，`bind`/`connect` 到 CID=4（ATT）通道；GATT discovery 找到 input 特征的 CCCD 并写 `0x0001` 打开 Notify，然后 `poll()+read` 循环收帧。含控制器接管逻辑（`setup_controller`/`ensure_central`）。
- **`src/calib.rs`（标定记录）**：`Calib { open:[i32;5], fist:[i32;5], imu_level:[i16;3] }`，与 hub 端结构体同格式。`Default` 为 `open=0/fist=1000/imu_level=[0,0,1000]`（未标定时等价 identity clamp）。`save()` 会 `create_dir_all` 父目录后写 pretty JSON。
- **`ui/calib.slint`（纯展示）**：所有状态由 Rust 每 tick 灌入。展示标题“手套校准”、连接状态圆点、当前指令大字、提示小字、**五指实时 flex 柱状条**（active 手指高亮绿色边框）、步骤进度条。窗口 `1280×720`，深色背景 `#05070d`。

## 4. 关键文件清单

| 路径 | 作用 |
|------|------|
| `a7z_ar/glove_calib/Cargo.toml` | 包定义；依赖 libc/serde/serde_json/tracing/slint(仅 winit+software renderer)；release 用 lto=thin、strip |
| `a7z_ar/glove_calib/build.rs` | 用 slint-build 以 `fluent` 风格编译 `ui/calib.slint` |
| `a7z_ar/glove_calib/src/main.rs` | 校准状态机、Step 序列、采样累加/求平均、UI 驱动、保存与退出 |
| `a7z_ar/glove_calib/src/glove.rs` | 输入帧解析（SOF/LEN/payload/CRC8/EOF），提取 bend[5]+accel[3] |
| `a7z_ar/glove_calib/src/l2cap.rs` | bluetoothd-free 裸 L2CAP ATT 中央：接管 hci0、连接手套、GATT 发现、开 Notify、收帧转发 |
| `a7z_ar/glove_calib/src/calib.rs` | `Calib` JSON 结构体 + `save()`（写 `/etc/ar-glove/calib.json`） |
| `a7z_ar/glove_calib/ui/calib.slint` | 全屏引导界面（纯展示，Rust 驱动） |
| `a7z_ar/glove_calib/tools/glove-calib.service` | systemd oneshot 单元，手动触发，`After=smart-home.service`，`TimeoutStartSec=120` |
| `a7z_ar/glove_calib/tools/glove-calib.sh` | launcher：设软渲染环境→停 smart-home+ar-glove→跑 `glove_calib`→恢复服务 |
| `a7z_ar/ar-ble-hub/src/calib.rs` | 消费端：同格式 `Calib`，`load()`+`norm()` 把 raw flex 归一化 0..1000（含单测） |
| `a7z_ar/ar-network-spec/21-ble-glove-protocol.md` | 手套 BLE 协议规范（帧格式/UUID/校准命令的权威来源） |

## 5. 协议与数据格式

### 5.1 传输信封（与规范 §3.0 一致）

```
SOF(0xAB) | LEN | payload[LEN] | CRC8 | EOF(0x5A)
```

- `SOF = 0xAB`，`EOF = 0x5A`。
- `LEN`：base=24，raw-IMU 变体=36。整机在线 base 帧 28 字节、raw-IMU 40 字节，50 Hz，小端。
- `CRC8`：CRC-8/SMBUS，多项式 `0x07`，init `0x00`，无反射、无最终异或，计算范围 `LEN‖payload`。校验失败/SOF/LEN/EOF 不符即整帧丢弃。

`glove.rs` 的解析约束：`buf.len() >= 4` 且 `buf[0]==SOF`；`len >= 24` 且 `buf.len() >= 2+len+2`；末尾 `eof==0x5A` 且 `crc8(&buf[1..2+len])==crc`。

### 5.2 校准工具实际读取的 payload 字段

| 偏移(相对 payload[0]) | 大小 | 字段 | 校准用途 |
|----:|----:|------|------|
| 4 | 2 | `bend[0]` thumb (u16, LE) | OPEN/FIST 采样 |
| 6 | 2 | `bend[1]` index | 同上 |
| 8 | 2 | `bend[2]` middle | 同上 |
| 10 | 2 | `bend[3]` ring | 同上 |
| 12 | 2 | `bend[4]` pinky | 同上 |
| 24 | 2 | `acc_x` (i16, mg) | 仅 `LEN>=36` 时，Level 采样 |
| 26 | 2 | `acc_y` (i16, mg) | 同上 |
| 28 | 2 | `acc_z` (i16, mg) | 同上 |

> 注：完整 payload 还含 `hdr/seq/gesture/flags`（偏移 0..3）、四元数 `quat_w..z`（14..20）、`aux`（22），但校准工具**不使用**这些，只取 bend 与 raw accel。

### 5.3 ATT / GATT 关键常量（`l2cap.rs`）

- `AF_BLUETOOTH=31`，`BTPROTO_L2CAP=0`，`SOL_BLUETOOTH=274`，`BT_SECURITY=4`，`BT_SECURITY_LOW=1`，`L2CAP_CID_ATT=4`，`BDADDR_LE_PUBLIC=1`。
- 手套 input 特征 UUID：`5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0002`；成员/服务 UUID 前缀 `…0000/…0001`。代码中以 ATT wire（LE 倒序）常量 `GLOVE_INPUT_UUID_LE` 匹配。
- CCCD UUID：`0x2902`（`CCCD_UUID_LE=[0x02,0x29]`）。
- ATT PDU：`0x02`=MTU-Req（请求 `ATT_MTU=247`，即 `0xf7,0x00`），`0x03`=MTU-Rsp，`0x04`=Find-Info-Req，`0x05`=Find-Info-Rsp，`0x01`=Error-Rsp，`0x12`=Write-Req（写 CCCD `0x0001` 开 Notify），`0x13`=Write-Rsp，`0x1b`=Notification（收帧走这个 opcode，payload 从 `buf[3..]` 开始）。

### 5.4 输出 JSON（`/etc/ar-glove/calib.json`）

pretty JSON，字段：

```json
{
  "open":  [i32; 5],   // thumb..pinky 张开时的原始 flex，映射到 0
  "fist":  [i32; 5],   // thumb..pinky 逐指握拳时的原始 flex，映射到 1000
  "imu_level": [i16; 3]  // 手掌水平静止时的 accel x,y,z (mg)，作为腕滚零位参考
}
```

消费端 `ar-ble-hub` 的归一化：`norm(finger, raw) = clamp((raw-open)*1000/(fist-open), 0, 1000)`，用有符号跨度支持“弯曲时 flex 增大或减小”两种方向；`fist==open` 退化时返回 0。

## 6. 数据流与工作流程

工作流程（按序）：

1. launcher 设置软渲染/X 环境，停 `smart-home` 与 `ar-glove`，让出屏幕与射频。
2. `glove_calib` 启动，spawn L2CAP 读线程：`setup_controller()` 停 `ar-glove`/`ar-mode-switcher`/`bluetooth`，`hciconfig hci0 down/up`，`ensure_central()` 用 btmgmt 把 hci0 配成纯中央（le on / connectable off / advertising off / power on）。
3. 连接手套（默认 `00:9C:17:26:50:D0`），GATT 发现 input 特征 CCCD，写 Notify 开关，进入 poll+read 收帧循环，每帧经信封校验后解析出 `bend/accel` 发到通道。
4. UI 定时器（33 ms）挂在 Intro 直到 `connected`，随后逐步走：Prep 提示姿势 → Capture 累加取平均。
5. 逐指握拳：每根手指单独一组 Prep/Capture，只存该指的弯曲平均值。
6. 水平姿势：累加 accel 三轴取平均存 `imu_level`。
7. 进入 Done：`Calib::save("/etc/ar-glove/calib.json")` 写盘，界面显示结果，4s 后 `quit_event_loop` 退出。
8. launcher 重启 `smart-home` 与 `ar-glove`；`ar-glove` 重新接管射频并**热加载**新的 calib.json（无需重启即生效）。

```mermaid
flowchart TD
  A["launcher: 停 smart-home / ar-glove"] --> B["glove_calib 启动"]
  B --> C["L2CAP 线程: 接管 hci0 为中央"]
  C --> D["连接手套 + 开 Notify"]
  D --> E["收帧: bend[5] / accel[3] -> mpsc"]
  E --> F["UI 状态机 33ms tick"]
  F --> G["采集 张开 / 逐指握拳 / 水平 并求平均"]
  G --> H["写 /etc/ar-glove/calib.json"]
  H --> I["退出; launcher 重启服务"]
  I --> J["ar-ble-hub 热加载 calib.json"]
```

## 7. 关键技术与攻坚

- **问题：A7Z PowerVR GL 栈损坏，硬件渲染跑不起来。**
  根因：板级 GL 驱动栈有问题。
  解决：Slint 只启用 `backend-winit + renderer-software + std`，launcher 强制 `SLINT_BACKEND=winit-software` 走软件渲染（与 smart_home_slint_a7z 同款方案）。

- **问题：bluetoothd 路径无法稳定拿到手套裸帧。**
  根因：需要一个独占、低延迟、bluetoothd-free 的中央路径。
  解决：直接开 `AF_BLUETOOTH`/`L2CAP` `SOCK_SEQPACKET` socket，绑到 CID=4（ATT）自己做 GATT 发现与 Notify 订阅，与 `ar-ble-hub` 完全同源。

- **问题：该 L2CAP 驱动上阻塞 `SO_RCVTIMEO` read 收到数据不唤醒。**
  根因：驱动行为异常（注释指向 ar-ble-hub/l2cap.rs 的同一坑）。
  解决：改用 `poll()` 探测 `POLLIN` 再 `read`；超时返回 EAGAIN，挂断返回 Ok(0)，据此判定超时/断链并重连。

- **问题：Intro 一过就进第一段采集，但射频还在抢占/连接，采集窗口空跑。**
  根因：L2CAP 抢射频/建链需要时间。
  解决：`hold_intro = Intro && !connected`，Intro 步一直挂起直到真的收到帧（`connected`，即 <800ms 内有帧）才推进。

- **问题：屏幕/射频被常驻服务占用，无法干净标定。**
  根因：smart-home（戒指 UI）与 ar-glove（手套网关）常驻抢占屏幕和 hci0。
  解决：launcher + `setup_controller()` 双重接管——停 smart-home/ar-glove/ar-mode-switcher/bluetooth，btmgmt 配纯中央；跑完由 launcher 恢复。射频重复失败时（`fails%5==0`）再次 `ensure_central()` 兜底。

- **问题：不同人/不同手套 flex ADC 跨度不同，且弯曲方向可能相反。**
  根因：弯曲传感器 per-glove/per-user，raw span 不一致。
  解决：采集 open/fist 两端点存盘，消费端 `norm()` 用有符号跨度做线性归一化到 0..1000，两个方向都成立；退化（open==fist）返回 0。

- **问题：逐指握拳时其余手指也会动，整手取平均污染单指标定。**
  根因：只弯一根很难做到其余完全不动。
  解决：Fist 步**只存 active 手指**那一根的平均值（`st.calib.fist[fi]`），界面高亮当前手指提示“只弯这一根”。

## 8. 部署 / 运行 / 状态

- **构建**：Rust release（`opt-level=3`、`lto=thin`、`codegen-units=1`、`strip=true`）。产物二进制部署到 `/usr/local/bin/glove_calib`，launcher 到 `/usr/local/bin/glove-calib.sh`。
- **systemd**：`glove-calib.service`，`Type=oneshot`，`After=smart-home.service`，`TimeoutStartSec=120`，`ExecStart=/usr/local/bin/glove-calib.sh`。
- **手动触发**：`sudo systemctl start glove-calib`，或直接 `sudo /usr/local/bin/glove-calib.sh`（需 root，因接管 hci0 与 systemctl）。
- **运行环境变量**：`AR_GLOVE_ADDR`（覆盖默认手套地址）、`RUST_LOG`（默认 info）、以及 launcher 注入的 Slint/X 软渲染变量。
- **产物落点**：`/etc/ar-glove/calib.json`（父目录自动创建），由 `ar-ble-hub` 热加载。
- **恢复保证**：无论成功失败，launcher 结束都会 `systemctl start smart-home` + `ar-glove`，`glove_calib` 内部 Done/退出后由 launcher 收尾，避免把屏幕/射频卡在标定态。
- **状态**：源码完整、可编译部署形态齐全（Cargo/build.rs/service/launcher/UI 均在）。消费端 `ar-ble-hub/calib.rs` 带单元测试（归一化正/反方向、越界 clamp、退化、存取往返、缺失回默认）。
