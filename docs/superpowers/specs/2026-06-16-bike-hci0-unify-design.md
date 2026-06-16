# 设计稿 — 统一 hci0 / 修骑行黑屏 (Bug1)

> 日期 2026-06-16 · 分支 `darken_neko` · 跨 crate:`ar-ble-hub`(ar-glove) + `ar-hud-slint`(ar-hud)
> 决策:**先 spike A 可行性,成则做 A,败则退 B**(用户 2026-06-16 选定)
> 安全约束:只 push `darken_neko`,不 force;不碰网关 QSM368zp。

## 1. 问题(根因实锤)

切骑行模式(Victory 手势)后黑屏不动。实机 journal/日志逐帧坐实的自毁链:

1. Victory → ar-glove 内置 `ModeArbiter` 停 smart-home、`systemctl start ar-hud`。
2. ar-hud(即便 `--demo`)启动 `wifi_provision` BLE 扫描(`main.rs:110`,gateway 配置时跑)→ **拉起 `bluetooth.service`**。
3. ar-glove `Conflicts=bluetooth.service`(裸 L2CAP 要 bluetoothd **关**)→ systemd **停 ar-glove**。
4. ar-glove 退出 → `ModeArbiter::stop_all()`(`main.rs:144`)→ **停掉刚起的 ar-hud + smart-home**。
5. 三 UI 全 down → 黑屏。

**两个独立缺陷**:**D1** hci0/bluetoothd 独占冲突(ar-hud bluer 要开、ar-glove 裸 L2CAP 要关);**D2** ar-glove 退出 `stop_all()` 拆 UI。

## 2. 现状关键事实

| 事实 | 出处 |
|---|---|
| AIC8800 **单 LE-initiator 槽** | `l2cap.rs` 注释 §4-16 |
| ar-glove 当前 **只连手套** 一个裸 L2CAP(`DEFAULT_GLOVE_ADDR`) | `l2cap.rs::run_glove_reader` |
| 头盔在 registry 已登记(200helmet/XR_HUD_ESP32, HELMET_SVC/CHR)但 **ar-glove 没连它** | `registry.rs SOURCES` |
| 头盔今天由 **ar-hud 自己 bluer 读**(bluetoothd) | `ar-hud-slint/src/ble.rs`、`main.rs:83 ble::run` |
| ar-hud `--demo` 不起主 BLE 引擎,但 `wifi_provision` BLE 扫描仍拉 bluetoothd | `ar-hud-slint/src/main.rs:69-110` |
| 手套(裸,bluetoothd 关)与头盔(bluer,bluetoothd 开)**同电台互斥** | 本质约束 |
| 仲裁器已有头盔在场信号(`HubEvent::Connected{Helmet}`→`arbiter.set_helmet`) | `ar-ble-hub/main.rs:206` |

## 3. 目标

骑行模式能稳定显示(不黑屏)+ **有真头盔遥测**;手套作为输入平面尽量在两模式都在。不碰网关。

## 4. 方案

### A —— 双裸-L2CAP 统一(首选,spike 闸门)
ar-glove 同时持 **手套 + 头盔** 两条裸 L2CAP central;头盔帧经 **unix socket** 转发给 ar-hud;ar-hud **弃用 bluer**,从 socket 消费遥测。bluetoothd 永不起 → 无冲突,两模式都有手套输入。
**风险**:双裸 central 在 AIC8800(单 initiator 槽)未验证 → §5 spike 先证。

### B —— 按模式分时电台(回退)
home:ar-glove 裸持手套;bike:ar-glove **让出电台**(停手套裸读、不退进程),bluetoothd + ar-hud bluer 读头盔。每模式单一已验证 BLE 栈。**代价**:bike 无手套输入。

两案共同改动(无论 A/B):
- 删 `ar-glove.service` 的 `Conflicts=bluetooth.service`(B 需要 bluetoothd 在 bike 起;A 干脆不用 bluetoothd)。
- 修 **D2**:`ModeArbiter::stop_all()` 不在常规退出/重启时拆 UI(只在真正关机时,或干脆移除——ar-glove 跨模式常驻)。
- ar-hud:`--demo`/无头盔时**不拉 `wifi_provision` BLE 扫描**(门控 env,如 `AR_NO_BLE=1`),消除 bluetoothd 触发。
- ar-glove 进程跨模式**常驻**(不再被 Conflicts 杀);仲裁器照旧 Victory/helmet/home-wifi。

## 5. Phase 0 — 可行性 Spike(闸门)

**先决条件**:头盔上电、可发现;拿到头盔 BD 地址(扫描:`btmgmt find` 或裸扫,匹配名 `200helmet`/`XR_HUD_ESP32` 或 HELMET_SVC)。

**方法**:在 ar-ble-hub 加一个 spike 二进制/分支:复用 `l2cap.rs::connect_and_pump`,**先后** initiate 手套链 + 头盔链(各自 L2CAP socket + CCCD notify),并发 poll 两个 fd。

**成功判据**:两条链**同时**稳定 notify(各自 frames 计数持续涨)≥ 60s,无互踢。
**失败判据**:第二条 initiate `EBUSY`/`Command Disallowed`,或一条连上另一条掉。→ 退 **B**。

**工具**:复用 `_diag*`/`push_ble_hub` 模式;spike 跑前 `systemctl stop ar-glove`(独占 hci0),跑完恢复。

## 6. Phase 1 — 实现(A 路径;B 见 §7)

1. **`ar-ble-hub/src/l2cap.rs`**:`run_glove_reader` → 泛化为多设备 reader,接受 (addr, SourceKind) 列表;手套 + 头盔各一条裸链,帧打 `HubEvent::Frame{kind}`。头盔地址 env `AR_HELMET_ADDR`。
2. **`ar-ble-hub`**:新增 `helmet_forward.rs` —— unix socket server(如 `/run/ar-helmet.sock`),把 `HubEvent::Frame{Helmet}` 的原始字节写给连上的 ar-hud(原始中继,ar-hud 复用既有解析)。
3. **`ar-hud-slint/src/ble.rs`**:`ble::run` 增加(或新 `helmet_socket.rs`)从 unix socket 读头盔帧 → 复用现解析逻辑 → `HudData`。新 env `AR_HELMET_SOCK` 选 socket 源而非 bluer。
4. **`ar-hud-slint/src/main.rs`**:bike 默认走 socket 源(不再 `ble::run` bluer);`wifi_provision` BLE 扫描门控关闭(或迁到 ar-glove)。
5. **`ar-glove.service`**:删 `Conflicts=bluetooth`;确认 `Restart=always` 下 D2 不拆屏。
6. **`ar-ble-hub/src/main.rs`**:`stop_all()` 仅真关机调用(或移除);常驻。

## 7. Phase 1' — B 路径(若 spike 败)

- 仲裁器 `activate(Bike)`:停手套裸读 + 释放电台(`btmgmt power off/on` 复位到允许 bluetoothd)→ 起 bluetoothd → 起 ar-hud(bluer 读头盔)。`activate(Home)`:停 bluetoothd → 重夺裸 central → 重启手套读。
- ar-glove 进程常驻管这套切换;删 Conflicts(改为代码内有序释放/重夺)。
- ar-hud bike 用 bluer(现状),只是由仲裁器保证 bluetoothd 时序,不再互踢。

## 8. 风险 / 未决

- ✅ **双裸 central 可行性**:Phase 0 spike **2026-06-16 PASS**(commit e963e07)——手套+头盔并发裸链稳定,头盔反复重连期间 glove 持续 streaming(1792 帧不断)。**A 路径 GO**。
- 🟡 **头盔遥测发送**:spike 中头盔连上 + 开 2 个 CCCD 后 **4s 零 notify** → 超时重连。疑桌面裸上电无传感器(心率/雷达/车速)→ 无遥测可发,或需先写 start 命令。**Phase 1 须确认头盔何时/如何发遥测**(查 ar-hud `ble.rs` 现订阅哪个 char + 是否曾收到真数据 / 查 COM49 串口)。
- ✅ 头盔 BD 地址:`F7:AD:3C:B5:1A:D5`(name=200helmet, **LE Random**),板上裸扫得(`_helmet_scan.py`)。
- 🟡 头盔帧格式:ar-hud 现解析在 `ble.rs`,中继原始字节可复用。
- 🟡 `wifi_provision` 的单车传感器 wifi 配网(BLE)在 A 下无 bluetoothd → 需迁到 ar-glove 裸实现,或改为一次性设置流程(本设计先门控关闭,单列)。
- 🟢 中指 flex 偶发不灵(Fist=Back)——独立小问题,不在本设计内。

## 9. 测试 / 验证

- Phase 0 spike:双链 60s 并发 streaming 日志。
- Phase 1:Victory 切 bike → ar-hud 显示且**不黑屏**、ar-glove 仍 active(journal 无 bluetooth 起、无 ar-glove 被停);头盔遥测进 HUD;切回 home 手套输入恢复。实机 + 截图。

## 10. 改动面汇总(A)

| 文件 | 改动 |
|---|---|
| `ar-ble-hub/src/l2cap.rs` | 多设备裸 reader(手套+头盔) |
| `ar-ble-hub/src/helmet_forward.rs` | 新增 unix-socket server 中继头盔帧 |
| `ar-ble-hub/src/main.rs` | wire 头盔转发;`stop_all` 常驻化 |
| `ar-ble-hub/tools/ar-glove.service` | 删 `Conflicts=bluetooth` |
| `ar-hud-slint/src/ble.rs` (或新 `helmet_socket.rs`) | 从 socket 读头盔 |
| `ar-hud-slint/src/main.rs` | bike 走 socket 源;门控 wifi_provision BLE |
