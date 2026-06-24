# A7Z AR 栈 — 超级归档 / 接力手册 (2026-06-16)

> 给下一个 session 的**单文件接力包**。事无巨细。读完这一篇就能接着干，不必回放上一段对话。
> 仓库 `E:\2026socgit`，分支 **`darken_neko`**，remote `github.com/stongry/2026yiyuan`。
> **安全约束(必须照做)**:只 push 到 `darken_neko`,**绝不 force push**;commit 信息结尾 `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`。

---

## 0. 30 秒速览 — 板上现在是什么状态

A7Z(AR 眼镜板)上**同时**跑三套 Slint/Rust 程序，都用**软件渲染器**(板载 PowerVR GL 坏)：

| 服务 | 干啥 | 状态(本 session 末) | 开机自启 |
|---|---|---|---|
| `smart-home.service` | 智能家居**全息径向环**(房间→设备→调值三级) | **active** | enabled |
| `ar-glove.service` | FCM360W 手套 BLE 直连 → 解算手势/腕滚 → uinput 虚拟键 | **active** | **未 enable** |
| `ar-hud.service` | 自行车 HUD(心率/雷达/地图)；Home↔Bike 模式切换 | 装好可拉起 | enabled |
| `ar-mode-switcher.service` | Victory 手势切 Home/Bike(抢 hci0，被 ar-glove 关掉) | 装好 | — |

**手套戴上 → 张开手召唤环 → 腕滚转焦点 → 捏合选中/进调值 → 握拳返回。** 整条链路打通、板上实测过。
**唯一环境阻塞**：智能家居网关 `192.168.3.200` **关机中**，所以环显示的是**缓存数据**，下发的命令到不了真设备(详见 §7)。

分支与 origin 同步(0/0)，所有代码已 commit+push。工作树仅余未跟踪的截图(`screenshots/`)。

---

## 1. 硬件 / 接入事实表

| 项 | 值 |
|---|---|
| A7Z 板 | radxa-cubie-a7z，Allwinner **A733** aarch64，kernel 5.15.147-21-a733，**仅 WiFi**(wlan0) |
| A7Z SSH | `192.168.3.203`，用户/密码 **radxa/radxa**，sudo 密码 **radxa** |
| A7Z 串口控制台(带外恢复) | **COM51**，登录 radxa/radxa(SSH 挂了用这个) |
| smart_home 窗口 ID(X11) | `0x00400003`(标题「智能家居 — Smart Home (v2 Big Picture)」) |
| X 显示 | `DISPLAY=:0`，`XAUTHORITY=/var/run/lightdm/root/:0`(lightdm + Xorg) |
| BT/WiFi 芯片 | **AIC8800D80** USB(`aic_btusb` + `aic8800_fdrv`)，**extended-only** LE 控制器 |
| A7Z BT addr | 9C:04:B6:84:1E:44 |
| 手套 glove_L | BLE addr **00:9C:17:26:50:D0**(public)，FCM360W，~28Hz，40B notify 帧 |
| 智能家居网关 qsm368zp | `192.168.3.200`，root/root，FastAPI **:8765**(Bearer token)，**当前关机** |
| GL 状态 | PowerVR 坏(DRI2 authenticate fail，无 zink)→ **所有 Slint 必须软件渲染** |

**本机(Windows)无 Rust 工具链**：所有 cargo 构建在**板上**跑(cargo 1.95，8 核)。本机用 `D:/anaconda3/python.exe` + paramiko/pyserial 远程操控，脚本在 `a7z_ar/AR_linux_a7z/tools/`。

---

## 2. 软件架构总览

```
                ┌──────────────────── A7Z (192.168.3.203) ────────────────────┐
  手套 FCM360W   │  ar-glove (ar-ble-hub crate)                                 │
  BLE notify ───┼─►  l2cap.rs 裸 ATT 读 40B 帧                                 │
   ~28Hz 40B    │     └► calib.rs 归一化 → gesture.rs 手势 / roll.rs 腕滚       │
                │        └► keymap.rs → keysink.rs (/dev/uinput 虚拟键盘)       │
                │            └─ 注入 Space/Enter/Esc/←/→ ──┐                    │
                │                                          ▼                    │
                │  smart-home (smart_home_slint_a7z crate) Slint FocusScope     │
                │     v2_nav.rs dispatch ─► ring.rs 三级状态机                  │
                │        └► RingCmd{Toggle,SetValue,Collapse}                   │
                │            └► api.rs ──HTTP──► 网关 192.168.3.200:8765        │
                │  ar-hud (ar-hud-slint) 自行车 HUD ◄─ ar-mode-switcher 切模式 │
                └──────────────────────────────────────────────────────────────┘
```

**两种输入殊途同归**：手套(经 uinput 虚拟键)和真键盘**都**走 smart_home 的 Slint `FocusScope`，所以 smart_home **不知道**有没有手套——零耦合。调试可直接 `xdotool key` 注入(本 session 截图就是这么干的)。

**键位映射**(`ui/components/app-scaffold.slint` 的 FocusScope，§5 详述)：
`Space/h/H`=召唤(Summon) · `Enter`=选中(Select) · `←/→`=旋转 或 调值±  · `Esc`=返回(Back) · `↑/↓`=旧瓦片网格用。

---

## 3. 各 crate / 组件详解

### 3.1 `ar-ble-hub/` — 手套传输 + 解算(全 Rust，跑成 ar-glove.service)
- **`src/l2cap.rs`** — 裸 L2CAP ATT 读手套(绕过 bluetoothd)。配方见 §6。常量：`AF_BLUETOOTH=31, BTPROTO_L2CAP=0, SOL_BLUETOOTH=274, BT_SECURITY=4, L2CAP_CID_ATT=4, BDADDR_LE_PUBLIC=1`，默认手套 `DEFAULT_GLOVE_ADDR="00:9C:17:26:50:D0"`。**关键**：读用 `libc::poll`(阻塞 `SO_RCVTIMEO` 在这驱动上不被数据唤醒)。`setup_controller()` 自动 stop bluetoothd/ar-glove/ar-mode-switcher + `btmgmt advertising off`。每 256 帧打一次心跳日志。
- **`src/gesture.rs`** — 手势分类 + 边沿去抖。**调参点**：
  - `STABLE_N=2`(帧，~70ms 去抖；越小越灵越易误触)
  - Pinch: `thumb>400 && index>400 && middle<350 && ring<350 && pinky<350`(捏；450→400 调灵敏过一次)
  - Victory: `index<300 && middle<300 && ring>600 && pinky>600`
  - Open: 全 `<250`；Fist: 全 `>700`
  - 26 单测(`cargo test`)。
- **`src/roll.rs`** — 腕滚→离散 ←/→。**调参点** `STEP_RAD=0.20`(rad，越小越灵；0.35→0.20 调过一次)。用裸 accel，**不依赖校准**(没校准也能转环)。
- **`src/keymap.rs`** / **`src/keysink.rs`** — 手势/腕滚→离散动作→`/dev/uinput` 虚拟键盘(libc FFI)。
- **`src/calib.rs`** — 加载 `/etc/ar-glove/calib.json`(热重载)，把 raw flex 归一化到 0(开)..1000(握)。
- **`src/sim.rs`** — `AR_GLOVE_SIM=1` 合成帧，绕过 BLE，板上无手套也能验证链路。
- **`tools/glove_gatt.py`** — 独立裸 L2CAP 验证探针(也在 `C:\Users\Neko\glove_gatt.py`、板上 `/home/radxa/glove_gatt.py`)。
- **`tools/ar-glove.service`** — 装在 `/etc/systemd/system`，**start 了但未 enable**(开机会回到 bluetooth+switcher；要永久 `systemctl enable ar-glove`)。
- **`docs/finger-gesture-map.md`** — 手指/手势/动作**对应表**：逐指校准值、每指 raw 阈值、手势→动作→按键、调参位置索引。

### 3.2 `smart_home_slint_a7z/` — 智能家居 UI(跑成 smart-home.service)
- **`src/ring.rs`** — **纯逻辑三级状态机**(无 Slint/HTTP 依赖，~26 单测)。详见 §4。
- **`src/v2_nav.rs`** — 手势 dispatch + 把 `models::State`(后端快照)映射成环的房间/设备/总览。
  - `dev_from_device()`：可调性按单位推断——`°`或 type ac→`(可调,16,30,step1)`；`%`→`(可调,0,100,step5)`，窗帘/blind step10；其余→开关型。
  - `build_ring_from_state()`：房间**保持 JSON 顺序不排序**；总览算 total_on/total_devices/安防/在家人数/今日度数。
  - `rebuild_ring()`：每次后端 push 重建，**保留焦点与层级**(clamp)。
  - `dispatch()`：Summon **幂等**(只展开不收起)；Conjured+radial 时按 `ring.level` 路由 ←/→/Enter/Esc。
- **`src/main.rs`** — 进程入口。手势 wire 在 api 构造前，故用 `tokio::mpsc` channel 把 `RingCmd` 喂给 async executor 调 `api.toggle_device/set_device_value`。`rebuild_v2_tiles` 里调 `rebuild_ring`。
- **`src/api.rs`** — 网关 HTTP 客户端：`toggle_device(id)`, `set_device_value(id,f64)`, `activate_scene(id)`, `set_security_mode`, `fetch_state()`，WS `/api/ar/ws`。Bearer token。
- **`src/xiaomi.rs`** — 并入米家设备(实跑比缓存 JSON 多一个「米家」房间，总设备 21=17+4)。
- **`ui/components/radial-ring.slint`** — 环渲染。段角度动态 `360/N`(`step-deg`)，段 0 在顶 -90°，每段显 label+value，中心核显 title/center1/center2。**坑**：Slint 是 `border-width` 不是 `border`。
- **`ui/components/app-scaffold.slint`** — FocusScope 键盘入口(§5)。
- **`ui/main.slint`** — AppWindow，ring-* 属性线穿 AppWindow→AppScaffold→RadialRing。
- **`tools/push_smart_home_a7z.py`** — 源码同步到板上 `/home/radxa/smart_home_slint`(`build`/`deploy`/无参=sync)。
- **`tools/smart-home.service`**。

### 3.3 `ar-hud-slint/` — 自行车 HUD(跑成 ar-hud.service)
- 自行车模式 HUD(心率/雷达/地图/转弯)。**`systemd/ar-hud.service`** 关键 env：`SLINT_BACKEND=winit-software` + Cargo feature `renderer-software`(修了 bike 模式黑屏，commit `2dadeb8`)，DPI 全锁 1.0，`GATEWAY_URL=http://192.168.3.200:8765`，`EnvironmentFile=-/etc/ar-hud/env`(token，可选)。`ExecStartPost=/usr/local/bin/ar-hud-fullscreen`(wmctrl 移全屏)。

### 3.4 `glove_calib/` — 引导式逐指校准(独立 Slint app)
- `src/{main,calib,glove,l2cap}.rs` + `ui/calib.slint`，复用同一裸 L2CAP reader，软件渲染全屏。
- **流程**：张开五指(基准 open[5]) → 逐根「只弯一指」(每指单独存 fist[i]，当前指屏幕高亮绿) → 平放(imu_level) → 写 `/etc/ar-glove/calib.json`(ar-ble-hub 热加载)。逐指比整手握拳跨度更干净。
- **触发**：`sudo systemctl start glove-calib`(或 `/usr/local/bin/glove-calib.sh`)——停 ring+hub 给干净屏幕，跑完自动恢复。
- 板上真人校准实测值：`open[657,615,628,600,1217] fist[249,92,151,123,561] imu[-260,187,967]`。

---

## 4. 径向环三级模型(`ring.rs`)— 核心交互

`enum RingLevel{Rooms, Devices, Adjust}`，状态机 `RingState{level, rooms, room_focus, device_focus, adjust_value, overview}`。

| 层级 | 环上显示 | 中心核 | ←/→ | Enter(Select) | Esc(Back) |
|---|---|---|---|---|---|
| **Rooms** | 各房间(名 + N开) | 全屋总览(X/Y 开·安防·在家人数·今日度数) | 转房间焦点 | 钻入该房间→Devices | **Collapse**(退环回 ambient) |
| **Devices** | 该房间真实设备(名 + 值/状态) | 房间小结(N设备·M开·温度) + 焦点设备 | 转设备焦点 | 可调→Adjust；开关型→**Toggle 下发**(乐观翻转) | 回 Rooms |
| **Adjust** | (60点点阵表盘) | 设备名 + 大号当前值 + 弧长 | 步进值(clamp min/max) | **SetValue 下发** + 写回本地 → 回 Devices | 取消(不写回)→ Devices |

- `select()`/`back()` 返回 `Option<RingCmd>`，main.rs 真下发。
- **可调两类**：`%`(亮度/窗帘/音量，step5/10) 和 `°`(空调温度 16–30，step1)。开关型(扫地机/门锁/净水器/油烟机)无表盘。
- idle 5s 无输入 → 收起回 ambient 且 `ring.reset()`(下次从 Rooms 开始)。
- **Summon 幂等**：松手回张开态不会误关环；收起只走 Rooms 层 Back。

### 4.1 截图证据(本 session 产出，`AR_linux_a7z/screenshots/ring-walk/`)
12 张实拍，覆盖每级每类调控界面(xdotool 注入键 → scrot → 拉回)：

| 文件 | 内容 |
|---|---|
| `ring_01_rooms.png` | L1 全屋总览环(5 房间，中心 4/21 开·撤防·在家3人·今日0.0度) |
| `ring_02_devices.png` | L2 客厅设备环(主灯/氛围灯/空调/电视/窗帘/扫地机/门锁，中心 7设备·2开·23.4°) |
| `ring_03_adjust_pct.png` | L3 **%表盘** 主灯@90% |
| `ring_04_adjust_pct_step.png` | L3 %表盘 Left×3 步进到 75% |
| `ring_05_pct_committed.png` | L2 提交后写回 主灯 75%·3开 |
| `ring_06_device_ac_focus.png` | L2 焦点旋到 空调(°型) |
| `ring_07_adjust_temp.png` | L3 **°表盘** 空调@24°C |
| `ring_08_adjust_temp_step.png` | L3 °表盘 Right×3 升到 27°C |
| `ring_09_temp_committed.png` | L2 提交后 空调 27° |
| `ring_10_toggle_before.png` | L2 **开关型** 扫地机=关 |
| `ring_11_toggle_after.png` | L2 Select 翻转 扫地机=开(3开→4开) |
| `ring_12_back_rooms.png` | Back 回 L1 Rooms(闭环) |

**复现工具**：`AR_linux_a7z/tools/_ring_capture.py walk`(驱动+截图+拉回)、`_ring_probe.py`(探活+dump 缓存设备树)、`_ring_restart.py`(复位)。
**观察到的真实行为**(对比 05↔10)：网关关机时，乐观写回会被**下一次状态轮询用缓存快照盖回**(主灯 75%→又变 90%)。网关开机时命令被真确认才持久。这是预期，不是 bug。

---

## 5. 键盘 / 手势输入入口(精确映射)

`ui/components/app-scaffold.slint` 的 `fs := FocusScope { key-pressed(event) => {...} }`：
- `Key.LeftArrow` → `on-gesture-left`(rotate_prev / 调值−)
- `Key.RightArrow` → `on-gesture-right`(rotate_next / 调值＋)
- `Key.UpArrow`/`DownArrow` → 旧瓦片网格上下(环模式下无用)
- `Key.Return` → `on-gesture-select`(钻入/toggle/提交)
- `" "` / `"h"` / `"H"` → `on-gesture-summon`(召唤，**幂等**)
- `Key.Escape` → `on-gesture-back`(退栈/收起)

Rust 侧 `gesture_source::Gesture` 枚举：`Left/Right/Up/Down/Select/Back/Summon/PageNext/PagePrev`。手套经 keymap/keysink 注入这些键，与键盘同入口。

---

## 6. 裸 L2CAP BLE-central 配方(打通的死路)

A7Z 的 AIC8800 **能**当 BLE central 直连手套——之前「当不了 central、要 dongle/换固件」的结论**全错**。详见记忆 `a7z-ble-no-central`。要点：
1. 控制器 **extended-only**：legacy `LE Create Connection(0x000d)` 回 `Command Disallowed`，必须 `LE Extended Create Connection(0x0043)`。
2. **`btmgmt advertising off` 是关键**：`HCI_ADVERTISING` 置位时内核走从机分支→`EINVAL`；关掉才走中心扫描连接分支→成功。
3. bluetoothd 占住单一 LE-initiator 槽→`EBUSY`；**绕过它**走裸 L2CAP ATT。
4. 序列：`systemctl stop bluetooth; btmgmt power off; le on; connectable off; advertising off; power on` → 裸 socket connect → ATT MTU → Find Information 全表 → 找 notify value handle 0x10 / CCCD 0x11 → 写 `01 00` 开 notify → 收 `0x1B` 帧。
5. **读用 poll() 不用阻塞 read**(MTU 响应迟到 5–14s 会让阻塞 read 错位)。

帧格式:40B = `SOF(0xAB)|LEN|payload|CRC8(SMBUS)|EOF(0x5A)`；bend[5] u16 @ 帧字节 `[6+2i]`；accel[3] i16 @ offset 24(raw-IMU 变体 len≥36)。手套发 gesture=0/quat=identity，**A7Z 全解算**。

---

## 7. 已知问题 / 阻塞 / 技术债

1. **🔴 网关 192.168.3.200 关机中**(ping 100% 丢)。环显示 `/var/lib/smart_home/last_state.json` 缓存数据；下发命令到不了真设备；乐观写回被轮询盖回。**要真控设备：用户开网关板**。代码对，环境缺。
2. **🟡 部署的是 debug 二进制**。`smart_home --release`(thin-LTO)在 A7Z 链接 **>14min**，SSH 一断就被 SIGHUP 杀。环基本静止无连续动画，debug 够用。要 release 得 detached(`setsid`)跑或用 `--profile release-dev`(opt=1 无 LTO，分钟级)。
3. **🟡 ar-glove 未 enable 开机自启**。重启板子会回到 bluetooth+ar-mode-switcher，手套不工作。要永久：`sudo systemctl enable ar-glove`(但会与 ar-mode-switcher 抢 hci0——`setup_controller()` 会停 switcher，注意 Home/Bike 切换互斥)。
4. **🟡 ar-glove 重启会停 smart-home**(ModeArbiter::stop_all() on shutdown)。重启 ar-glove 后**必须**再 `systemctl restart smart-home`。
5. **🟢 DP-Alt AUX 偶发卡死**(记忆 `a7z-dp-aux-stuck`)：AR 眼镜黑屏=DP AUX timeout，重插/xrandr 没用，**唯一恢复=重启 A7Z**。
6. **🟢 手套 calib.json 缺失时**：手势按 raw 阈值跑(可能偏)，但**腕滚 ←/→ 照常可用**(roll 不依赖 calib)。
7. 嵌套 SSH 引号(括号/正则)反复出问题 → **写脚本文件 sftp 上去再跑**。`cargo` 不在非交互 SSH PATH → 用 `/home/radxa/.cargo/bin/cargo` 或 `export PATH=$HOME/.cargo/bin`。paramiko 偶发 `getaddrinfo failed`(WSA 10109，本机 socket 抖动)→ 重试 / 用脚本文件(别用 `python -c`)。

---

## 8. 未来工作(按优先级)

**P0 — 需要用户/硬件配合**
- [ ] 开网关板 192.168.3.200 → 拍一组「命令真确认、不回滚」对照截图，端到端验真控。
- [ ] 真手套上电做**逐指人因校准**(`systemctl start glove-calib`)，写 calib.json，验证捏/握/V 字阈值在该用户手上准。

**P1 — 体验打磨**
- [ ] release 二进制(detached `setsid` build)替换 debug，去掉性能尾巴。
- [ ] 决定是否 `enable ar-glove`(权衡与 ar-mode-switcher 的 hci0 互斥；可能需要一个仲裁者统一管 hci0)。
- [ ] 补卧室/书房/厨房/米家的设备环截图(目前只拍了客厅全类型)，拼一张分级总览大图。
- [ ] Adjust 表盘加「未保存」提示 + 网关离线时 UI 明示「命令未确认」(对应 §7.1 回滚困惑)。

**P2 — 功能扩展(原 Plan B 续，`docs/superpowers/plans/2026-06-15-a7z-radial-ui-cont.md`)**
- [ ] M3c 空调多参数卫星(温度+风速+模式)；M3d 场景/预设色板；M4 房间环数据卡/总览板增强。
- [ ] 场景激活(`activate_scene`)、安防模式(`set_security_mode`)接进环(目前环只做 toggle/setvalue)。

**P3 — 鲁棒性**
- [ ] hci0 统一仲裁(ar-glove vs ar-mode-switcher vs bluetooth)做成一个 owner 服务。
- [ ] DP-AUX 卡死自动检测+自愈(目前只能手动重启)。

---

## 9. 提交历史(本轮工作弧，`darken_neko`)

```
fa1f826 feat(a7z ar-ble-hub): 捏更灵敏 (curl 450→400, STABLE_N 3→2)
2dadeb8 fix(a7z ar-hud): 软件渲染器 — bike 模式不再黑屏
b799e00 feat(a7z ar-ble-hub): 腕滚更灵敏 (STEP_RAD 0.35→0.20)
0c916a9 feat(a7z smart_home): 房间优先·接真实后端的环 — 三级控制+总览
4ec4755 feat(a7z glove_calib): 逐指单独握拳采集
e8a7304 docs(a7z ar-ble-hub): 手指/手势/动作 对应表
b3db8f1 feat(a7z glove_calib): 引导式手套校准 → calib.json
0e463f9 feat(a7z ar-ble-hub): 裸 L2CAP BLE-central 手套传输(绕过 bluetoothd)
aba03a7 feat(a7z ar-ble-hub): A7Z 端手套解算 — 手势 + 腕滚(裸 flex/IMU)
1b866a6 fix(a7z smart_home): 软件渲染器干掉锁屏 100% CPU 空转
```
(更早的 M1–M3a 环、手套桥 C1、仓库整理见 `git log -- a7z_ar`。)

---

## 10. 下个 session 快速上手

```bash
# 0. 仓库 / 分支
cd /e/2026socgit && git rev-parse --abbrev-ref HEAD   # darken_neko

# 1. 板子探活 + 看缓存设备树
D:/anaconda3/python.exe a7z_ar/AR_linux_a7z/tools/_ring_probe.py

# 2. 三服务状态(板上)
ssh radxa@192.168.3.203 'systemctl is-active smart-home ar-glove ar-hud'

# 3. 重拍环截图(纯软件，不需手套)
D:/anaconda3/python.exe a7z_ar/AR_linux_a7z/tools/_ring_capture.py walk

# 4. 改了 ar-ble-hub/smart_home → 在板上构建(本机无 cargo)
#    用 push_smart_home_a7z.py / push_ble_hub.py 同步源码，板上 cargo build
#    构建慢(release>14min)→ 用 debug 或 --profile release-dev，长构建用 setsid/run_in_background

# 5. 改了 ar-glove 后必须:
ssh radxa@192.168.3.203 'sudo systemctl restart ar-glove && sudo systemctl restart smart-home'

# 6. SSH 挂了 → 串口 COM51 (radxa/radxa) 带外恢复
```

**调参速查**：捏灵敏度→`ar-ble-hub/src/gesture.rs`(Pinch 阈值 / STABLE_N)；腕滚灵敏度→`ar-ble-hub/src/roll.rs`(STEP_RAD)；环可调范围/步长→`smart_home_slint_a7z/src/v2_nav.rs`(dev_from_device)；按键映射→`ar-ble-hub/src/keysink.rs` + `app-scaffold.slint` FocusScope。

**相关记忆**(自动加载)：`a7z-home-radial-ring`、`a7z-ble-no-central`、`ar-radxa-a7z`、`gateway-qsm368zp`、`a7z-dp-aux-stuck`、`a7z-ui-cpu-spin`。
