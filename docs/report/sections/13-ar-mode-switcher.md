# 模式仲裁 (ar-mode-switcher)

## 1. 概述

`ar-mode-switcher` 是运行在 Radxa A7Z 板卡上的一个轻量级 Rust 守护进程,承担整套 AR 眼镜/头盔融合系统的**顶层模式仲裁**职责。它的唯一使命:通过持续的低功耗 BLE 扫描,判断当前身边出现的是哪一类外设,进而在两个互斥的上层 systemd 服务之间二选一地拉起对应 UI。

- **骑行 HUD 模式**:发现名为 `200helmet` 的 BLE 广播 → 启动 `ar-hud.service`(骑行抬头显示)。
- **智能家居模式**:发现名为 `qsm368_home` 的 BLE 广播 → 启动 `smart-home.service`(智能家居 UI)。
- **仲裁规则(平局裁决)**:两者同时可见时 **头盔优先**(`Helmet wins`),因为"骑行优先于居家"是产品规格的硬性约定。

在系统平面上,它位于**控制/编排平面**的最上层:它本身不渲染任何画面、不与传感器做业务通信,只是"电灯开关"——根据物理近场(哪个外设在广播)把整块屏幕/整套服务栈切到正确的应用。被它调度的两个下游服务(`ar-hud`、`smart-home`)才是真正干活的重型进程。它与下游服务对蓝牙适配器的占用严格错峰:扫描完成后**先释放** BLE 发现流,再 `systemctl start` 下游服务,避免适配器争用。

设计定位是"少即是多":全部可调参数是源码顶部的 4 个 `const`,状态机只有 `Scanning` 和 `Monitoring(X)` 两态,通过 shell 调用 `/bin/systemctl` 而非直连 D-Bus 来复用 systemd 已有的 `Conflicts=` 单元互斥语义。

## 2. 硬件与平台

| 项目 | 取值 |
| --- | --- |
| 板卡 | Radxa A7Z(代码/文档中简称 A7Z) |
| 操作系统 | Debian 11 bullseye(systemd 247,满足 `append:` 所需的 systemd ≥ 240) |
| 构建方式 | 板上原生 `cargo build --release`(不交叉编译) |
| 蓝牙栈 | BlueZ,经纯 Rust 的 `bluer` crate + zbus 访问(`default-features = false, features = ["bluetoothd"]`) |
| 板卡 IP(部署用) | `192.168.3.203`(见 `push_mode_switcher.py`) |
| SSH 账号 | 用户 `radxa` / 密码 `radxa` |
| 板上源码路径 | `/home/radxa/ar-mode-switcher/` |
| 可执行安装路径 | `/usr/local/bin/ar-mode-switcher` |
| 日志路径 | `/var/log/ar-mode-switcher.log` |

外设/被仲裁对象(非本进程硬件,但为上下文):

- **头盔侧**:头盔上的 ESP32 传感器节点,BLE GAP 名 `200helmet`(骑行遥测源,由 `ar-hud` 消费)。
- **网关侧**:智能家居网关(代号 `qsm368zp`),BLE GAP 名 `qsm368_home`。其后端 FastAPI 绑定在 `192.168.3.199:8765`(Bearer token 网关),被 `smart-home` / `ar-hud` 消费。

> 本进程**不涉及任何 GPIO/USART/I2C 直连**;它对硬件的唯一接触面是通过 BlueZ 使用系统默认蓝牙适配器(`default_adapter()`)做 GAP 扫描。

## 3. 软件架构与关键模块

进程采用 `#[tokio::main(flavor = "current_thread")]` 单线程异步运行时,三个源文件分工清晰:

### `src/main.rs` — 状态机主控 + 信号处理

- 定义全部可调常量与目标名/单元常量(见第 5 节)。
- 初始化 `tracing` 日志(`EnvFilter`,默认 `info`,可用 `RUST_LOG` 覆盖)。
- 注册 `SIGTERM`(systemd `Restart=`/`systemctl stop`)与 `SIGINT`(交互式 Ctrl-C)两个 Unix 信号处理器。
- **`AR_FORCE_MODE` 短路**:读取环境变量 `AR_FORCE_MODE=helmet|home`,命中则**跳过 BLE 发现**,直接 `activate(mode)` 后 `select!` 挂起等待关闭信号(不再周期扫描、不自动切换)。用于两种场景:(1) 网关 UART BT 4.1 LE 广播强度低于 A7Z 灵敏度下限(Stage 4 已知问题)时的兜底;(2) 无真实 RF 时验证 systemctl 切换链路。空/未识别值会告警并回落到正常 BLE 循环。
- **`run_loop`**:两阶段循环——扫描阶段调用 `scanner::scan_once`,用 `decide()` 裁决;命中则 `activate`,随后进入监控阶段。
- **`decide`**:纯函数,`HELMET_NAME` 命中优先,其次 `HOME_NAME`,都无返回 `None`。
- **关机收尾**:主循环退出后,若 `switcher.current()` 仍持有某模式,则 `stop` 掉对应单元,避免退出后屏幕停在半运行 UI。

### `src/scanner.rs` — 短窗口 BLE 名称扫描器

- `scan_once(window)`:新建 `bluer::Session` → 取默认适配器 → 若未上电则 `set_powered(true)`。
- 在一个显式作用域内 `discover_devices()` 拿到事件流,用 `timeout(window, ...)` 驱动;窗口到期后作用域结束,**流被 drop**,发现会话随之关闭——这样在 `scan_once` 返回前适配器已释放,给下游服务自己的 `bluer` 会话让路。
- 事件处理:仅 `AdapterEvent::DeviceAdded` 触发一次 `device.name()` 查询;`DeviceRemoved`/`PropertyChanged` 直接 `continue`(本轮无法补出新名字)。有名字则插入 `HashSet<String>`,无名字/查询错的静默跳过(注释指出目标外设总在 SCAN_RSP 里带 LE 名,无名命中视为噪声)。

> 注意:模块文档字符串提到 `DeviceModified` 也能补名,但**实际代码**只处理 `DeviceAdded`,`PropertyChanged` 被 `continue` 跳过——文档与实现存在轻微不一致,以代码为准。

### `src/switcher.rs` — systemctl 封装 + 当前模式记账

- `enum Mode { Helmet, Home }`,附 `unit()`(单元名)、`device_name()`(BLE 名)、`other()`(需被停掉的对家)三个映射方法。
- `struct Switcher { current: Mutex<Option<Mode>> }`:用 `Mutex` 保护"当前模式",防止并发 SIGTERM 与主循环竞争 `stop` 调用。
- **`activate(mode)`**:若已在该模式且 `is-active` 为真则直接返回(避免无谓 systemctl 抖动);否则**先停对家单元**(即便 `Conflicts=` 会隐式停,也显式停一遍以让日志清晰),再 `start` 目标单元,成功后更新 `current`。停对家失败仅告警继续;启动失败向上传播错误。
- **`stop(mode)`**:停单元并在匹配时清空 `current`。
- 底层 `run_systemctl`:`Command::new("/bin/systemctl")` 出参调用,非零退出码连同 `rc`+`stderr` 包成 `anyhow` 错误;`is_active` 用 `is-active` 退出码判定(0=active,非 0 一律视为非活跃,不传播错误)。选择 shell out 而非直连 D-Bus 的理由:守护进程本就需要 root 管理单元,且 systemctl 已处理 `Conflicts=`,再接一个 D-Bus 客户端纯属冗余。

### `systemd/ar-mode-switcher.service` — 单元定义

见第 8 节。

## 4. 关键文件清单

| 路径 | 作用 |
| --- | --- |
| `a7z_ar/ar-mode-switcher/README.md` | 使用/状态机/构建部署/调参/日志/手动停机/适配器契约说明 |
| `a7z_ar/ar-mode-switcher/Cargo.toml` | crate 定义;依赖 `bluer 0.17`(bluetoothd 特性)、`tokio`(rt/macros/time/sync/process/signal)、`anyhow`、`tracing`;release profile: `lto=thin`, `codegen-units=1`, `strip=true` |
| `a7z_ar/ar-mode-switcher/src/main.rs` | 状态机主控、常量、`AR_FORCE_MODE` 覆盖、信号处理、`decide()` 裁决 |
| `a7z_ar/ar-mode-switcher/src/scanner.rs` | `scan_once()` 短窗口 BLE GAP 名扫描,扫完即释放适配器 |
| `a7z_ar/ar-mode-switcher/src/switcher.rs` | `Mode` 枚举 + `Switcher` systemctl 封装与当前模式记账 |
| `a7z_ar/ar-mode-switcher/systemd/ar-mode-switcher.service` | systemd 单元:依赖 bluetooth/network-online,root 运行,日志 append |
| `a7z_ar/AR_linux_a7z/tools/push_mode_switcher.py` | SFTP 增量推送源码到板卡(不构建);HOST=192.168.3.203 |

## 5. 协议与数据格式

本进程无自定义线协议,其"协议面"由三部分构成:

### (a) BLE 目标名(GAP Local Name)常量

```rust
pub const HELMET_NAME: &str = "200helmet";     // 头盔 -> 骑行 HUD
pub const HOME_NAME:   &str = "qsm368_home";    // 网关 -> 智能家居
pub const HELMET_UNIT: &str = "ar-hud.service";
pub const HOME_UNIT:   &str = "smart-home.service";
```

匹配方式:对扫描得到的 `HashSet<String>` 做 `contains(name)` 精确全字符串匹配(非前缀/模糊)。名称从 BLE `DeviceAdded` 后的 `device.name()`(GAP Local Name / SCAN_RSP)解析。

### (b) 可调常量(改动需重新编译)

| 常量 | 值 | 含义 |
| --- | --- | --- |
| `SCAN_WINDOW_SECS` | `5` | 每次扫描的发现窗口(秒) |
| `IDLE_BACKOFF_SECS` | `2` | 两者都未见时的退避冷却(秒) |
| `MONITOR_INTERVAL_SECS` | `3` | 已激活单元后的再扫描节奏(秒) |
| `LOST_TIMEOUT_SECS` | `10` | 判定所选外设"消失"前的宽限期(秒) |

### (c) 环境变量 / CLI 契约

| 变量 | 取值 | 效果 |
| --- | --- | --- |
| `AR_FORCE_MODE` | `helmet` / `home` | 短路 BLE 扫描,固定到指定模式并挂起 |
| `AR_FORCE_MODE` | 空/未识别 | 告警并回落正常 BLE 驱动循环 |
| `RUST_LOG` | 默认 `info`;`info,ar_mode_switcher=debug` 可看每设备命中 | 日志级别 |

### (d) 对 systemctl 的调用面

- `/bin/systemctl start <unit>`
- `/bin/systemctl stop <unit>`
- `/bin/systemctl is-active <unit>`(退出码 0=active,3=inactive)

下游单元 `smart-home.service` 声明了 `Conflicts=ar-hud.service`(二者共抢同一 X11 `:0` 显示),本进程再显式互停一遍以保证日志明确。

## 6. 数据流与工作流程

按序步骤:

1. 服务启动 → 初始化日志与 SIGTERM/SIGINT 处理器 → 构造 `Switcher`。
2. 读 `AR_FORCE_MODE`:命中 helmet/home 则直接 `activate` 并挂起等信号(跳过后续所有扫描)。
3. **Scanning 阶段**:`scan_once(5s)` 打开发现流采集 GAP 名 → 窗口到期释放适配器 → `decide()` 裁决(头盔优先)。
4. 无命中 → `sleep(IDLE_BACKOFF 2s)` → 回到步骤 3。
5. 有命中 → `activate(mode)`:先停对家单元(若 active)→ `start` 目标单元 → 记账 `current=mode`。
6. **Monitoring 阶段**:每 `MONITOR_INTERVAL 3s` 再 `scan_once(5s)`。
   - 若本轮见到 `mode.device_name()` → 刷新 `last_seen`。
   - 若连续缺席且 `last_seen.elapsed() >= LOST_TIMEOUT 10s` → 告警并 `break` 回 Scanning(步骤 3)。
7. 收到 SIGTERM/SIGINT → 退出主循环 → 若 `current` 仍有值则 `stop` 对应单元 → `exit 0`(不留半运行 UI)。

```mermaid
stateDiagram-v2
    [*] --> ForceCheck : "启动/初始化信号"
    ForceCheck --> Forced : "AR_FORCE_MODE 命中"
    ForceCheck --> Scanning : "无强制模式"
    Forced --> Shutdown : "SIGTERM/SIGINT"
    Scanning --> Scanning : "两者皆无\nsleep 2s 后重扫"
    Scanning --> Monitoring : "命中(头盔优先)\nactivate 目标单元"
    Monitoring --> Monitoring : "每 3s 重扫\n仍可见则刷新 last_seen"
    Monitoring --> Scanning : "缺席 >10s\n回落扫描"
    Scanning --> Shutdown : "SIGTERM/SIGINT"
    Monitoring --> Shutdown : "SIGTERM/SIGINT"
    Shutdown --> [*] : "停当前单元\nexit 0"
```

## 7. 关键技术与攻坚

- **问题:蓝牙适配器争用**。下游 `ar-hud`/`smart-home` 各自会开自己的 `bluer` 会话;若本进程扫描流不及时释放,下游启动时抢不到适配器。
  **根因**:BlueZ 适配器在同一进程内被发现流持有。
  **解决**:`scan_once` 把 `discover_devices()` 流限制在一个显式作用域内,`timeout(window,...)` 一到就让流 drop、发现会话关闭,**在函数返回前**释放适配器;`activate` 里 `start` 下游服务发生在扫描已结束之后(fire-once-per-cycle 契约)。

- **问题:网关 LE 广播弱、A7Z 扫不到**(Stage 4 已知问题)。UART BT 4.1 LE 广播强度低于 A7Z 灵敏度下限,导致 `qsm368_home` 扫不到。
  **根因**:RF 链路灵敏度不足。
  **解决**:提供 `AR_FORCE_MODE=helmet|home` 环境变量短路,绕过 BLE 直接钉死模式,同时用于无 RF 环境验证切换链路。

- **问题:瞬时扫描漏读会导致 systemctl 反复抖动**。单次扫描窗口偶发漏读所选外设会误判"消失",频繁 start/stop。
  **根因**:BLE 广播/扫描本身有丢包。
  **解决**:监控阶段引入 `last_seen` + `LOST_TIMEOUT_SECS=10` 宽限期,只有持续缺席超过 10s 才回落 Scanning;`activate` 里对"已在目标模式且 is-active"直接短路返回,进一步消除无谓 churn。

- **问题:D-Bus 直连管理单元过重**。
  **根因**:守护进程已需 root,且 systemd 已有 `Conflicts=` 互斥语义。
  **解决**:直接 shell out `/bin/systemctl`,复用其单元互斥,不再接第二个 D-Bus 客户端。

- **问题:守护退出后屏幕停在半运行 UI**。
  **根因**:被拉起的下游单元不会随 switcher 退出而自动停。
  **解决**:SIGTERM/SIGINT 处理后统一在收尾逻辑里 `stop` 掉 `current` 记录的单元;`current` 用 `Mutex` 保护以防并发信号与主循环竞争。

- **问题:重启后无法连续 tail 日志**。
  **解决**:单元用 `StandardOutput=append:/var/log/ar-mode-switcher.log`(需 systemd ≥ 240,bullseye 为 247),跨重启追加不截断。

- **依赖构建面优化**:`bluer` 关掉默认特性、只留 `bluetoothd`(纯 Rust zbus 路径),与 `ar-hud-slint` 同款特性形状,使 arm64 构建**无需** `libdbus-1-dev` / `libbluetooth-dev`。

## 8. 部署 / 运行 / 状态

### 推送(Windows 主机侧,仅镜像不构建)

```powershell
& "D:/anaconda3/python.exe" E:/2026socgit/a7z_ar/AR_linux_a7z/tools/push_mode_switcher.py
```

`push_mode_switcher.py` 走 paramiko SFTP,连 `192.168.3.203`(radxa/radxa),增量比对(大小或 mtime 差 >2s 才上传),跳过 `target/`、`.git/`、`__pycache__/`、`.cargo/`、`node_modules/` 及 `.pyc/.pyo`。

### 板上原生构建与安装(A7Z,Debian bullseye)

```bash
cd /home/radxa/ar-mode-switcher
cargo build --release
sudo install -m0755 target/release/ar-mode-switcher /usr/local/bin/
sudo install -m0644 systemd/ar-mode-switcher.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ar-mode-switcher.service
```

### systemd 单元要点

```ini
[Unit]
After=bluetooth.service network-online.target
Wants=bluetooth.service
[Service]
Type=simple
User=root
ExecStart=/usr/local/bin/ar-mode-switcher
Environment=RUST_LOG=info
Restart=on-failure
RestartSec=3
StandardOutput=append:/var/log/ar-mode-switcher.log
StandardError=append:/var/log/ar-mode-switcher.log
[Install]
WantedBy=multi-user.target
```

- `After=bluetooth.service`:必须等 bluetoothd 起来才能开 `bluer` 会话。
- `network-online.target`:确保随后拉起 smart-home 时其网关 HTTP/WS 能连通。
- `User=root`:单元管理需 root。
- `Restart=on-failure` / `RestartSec=3`:崩溃自动重启。

### 运行与运维

- 查看日志:`sudo tail -f /var/log/ar-mode-switcher.log` 或 `journalctl -u ar-mode-switcher -f`。
- 手动停机:`sudo systemctl stop ar-mode-switcher.service`(守护会在 SIGTERM 时停掉最后拉起的单元,屏幕不留半运行 UI)。
- 调试钉住某模式:先停 switcher,再手动 `systemctl start ar-hud.service`(或 `smart-home.service`);或用 `AR_FORCE_MODE=helmet|home` 环境变量。
- 调整节奏参数:改 `src/main.rs` 顶部 4 个 `const` 后**必须重编**(无运行时配置)。

### 当前状态

代码结构完整、可编译、单元与部署脚本齐备。已知遗留:网关侧 `qsm368_home` LE 广播偏弱(Stage 4),生产上常用 `AR_FORCE_MODE` 兜底;`scanner.rs` 文档字符串关于 `DeviceModified` 补名的描述与实际只处理 `DeviceAdded` 的实现存在轻微不一致(以代码为准)。
