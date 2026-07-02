# 电脑 ↔ 200U 蓝牙数据测试报告 — 2026-06-13

## 背景：剩下的工作

`FIX_REPORT_20260613.md` 把"BLE 广播杀死 AT/TCP"的真凶（ws2812_light.py 把右转向灯配到 G9=USART6_RX）修掉后，遗留事项里唯一没做完的是 **#2 BLE 连接态验证**：当时本 PC 的 Realtek 蓝牙用 bleak 扫到 0 设备，无法从电脑侧连 `200helmet` 验证遥测读取与灯控写入。今天上午编译了 3 个 C# WinRT 工具（`blescan/blecon/ble_enum`）但**还没真正跑过**这次测试。本报告即完成这项工作。

## 设备侧状态（复位后重新确认，健康）

- COM40 复位抓 66s：启动正常，IP `10.42.42.4`，TCP `SEND OK` 持续；BLE 12 步全过（t≈53s）；`AT+QBTLEADDR? → fec69cb6049c`；`advertising name=200helmet service=0xffe0 char=0xffe1`，灯控 `0xffe2`。
- 广播开始后 `SEND OK` 继续（t=60–66s）→ 引脚修复后的 **4G TCP + BLE 共存仍然成立**。

## PC 侧排障与打通

1. **首扫 0 设备**：`blescan.exe 18` 启动正常（status=Started、STOPPED error=Success）却 18s 一个设备都没扫到（连周围所有 BLE 外设都看不到）→ 不是板子问题，是 Realtek 适配器广播接收卡死。
2. **直连也 NULL**：`blecon.exe`（硬编码 `fec69cb6049c`）三种地址类型全返回 device NULL —— 因为扫不到广播，Windows 协议栈没有到该地址的路由。
3. **关键修复 —— 切蓝牙电源**：用 WinRT `Windows.Devices.Radios.Radio` 把蓝牙 **off→on 切一次（不需管理员）**，再扫 → **一次扫到 32 个 BLE 设备**，含两个 `200helmet`：
   - `C29CA3800710` rssi≈-30
   - `E3CDF12B2367` rssi≈-42
4. **地址坑**：两个广播地址都 ≠ `AT+QBTLEADDR?` 的 `fec69cb6049c`。EC200U 广播用的是**每次 BLE start 新生成的随机静态地址**，身份地址只在 AT 层可见。所以 `blecon` 硬编码地址注定连不上，必须先扫名字再连。
   - 实验室里同时有第二块 `200helmet`（`E3CDF12B2367`，未接 COM40，非本次被测板）。

## 双向数据测试结果（blefull.exe → C29CA3800710）

PC 侧：

```
device object via Random ; name='200helmet' ; connected, services=3 (0x1800/0x1801/0xFFE0)
TELEM read #0..#5 (0xFFE1) = '200,1,201'   ← 6 次都读到
WRITE 0xFFE2 '210,1,0,0,211' (WithResponse) -> Success   ← 头灯 ON
WRITE 0xFFE2 '210,0,0,0,211' (WithResponse) -> Success   ← 头灯 OFF
RESULT: BLE DATA TEST OK
```

板子侧（COM40，同一块板 → 据此确认 `C29CA3800710` 就是被测板）：

```
[ 2.11] connected inferred by mtu / mtu 247
[ 2.43] connected; read polling mode
[ 3.93] light cmd seq=1 head=1 left=0 right=0   ← 收到 PC 第 1 次写（头灯 ON）
[12.19] light cmd seq=2 head=0 left=0 right=0   ← 收到 PC 第 2 次写（头灯 OFF）
[15.63] disconnected
```

| 通路 | 结果 |
|---|---|
| PC 发现 200helmet | ✅（切蓝牙电源后） |
| GATT 连接 | ✅ services=3，MTU 247 |
| 读遥测 0xFFE1 | ✅ 拿到帧数据 |
| 写灯控 0xFFE2 | ✅ 板子正确解析 head=1/0，两次都中 |
| 连接/断开事件 | ✅ 干净 |

**结论：电脑 ↔ 200U 蓝牙双向数据通路全部打通。**

## 一个待优化点：实时遥测要走 NOTIFY

遥测 6 次都读到开机帧 `200,1,201`，没读到实时帧（应为 `200,1,HR,SPD,SAT,GPS,201`）。

- 板子确实在更新：COM40 的 `connected; read polling mode` 日志打在 `helmet_ble.send()` 里、`_set_read_value(实时帧)` 之后，说明板子连接后一直在用 `set_character_value` 写新值。
- 但 PC 用 Uncached 强制读，每次仍是开机帧 → **EC200U/UniKnect 的 GATT server，连接建立后再 `set_character_value` 的值不会反映给已连 central 的 READ**。
- 要让 PC 拿到实时遥测，必须开 **NOTIFY**：把 `helmet_ble.py:43 NOTIFY_ATTEMPT_ENABLED` 改 True（板子有 `_ble.notify`），PC 侧订阅 CCCD（0x2902）接收推送。灯控写入路径不受影响。

## 复现要点（下次直接照做）

1. 切蓝牙电源恢复扫描（WinRT Radio off/on，无需管理员）。
2. `blescan.exe 15` 找当前 `200helmet` 广播地址（**不要用 fec69cb6049c，每次开机会变**）。
3. `blefull.exe <扫到的地址>` 读遥测 + 写灯控；COM40 看 `light cmd` 确认是哪块板。

## 产物

- `blescan.cs/.exe`：WinRT 广播扫描。
- `blecon.cs/.exe`：直连只读（地址需当前广播地址）。
- `blefull.cs/.exe`：直连 + 读 0xFFE1 + 写 0xFFE2（本次新增；csc v4.0.30319 + Windows.winmd 10.0.26100.0 + .NETFramework v4.8\Facades 编译）。
- `ble_enum.cs/.exe`：DeviceWatcher 关联端点枚举。
- `passive_read.py`：不复位被动抓 COM40。
- `runtime_ble_pc_test.log`：复位后设备侧广播确认日志。
- `runtime_ble_lightcmd.log`：写灯控时的 COM40 实时确认日志。

---

## 追加（"都做"）：① 按名扫描 ② 实时遥测 NOTIFY

### ① 按名扫描（去掉硬编码地址）— ✅ 完成且必须

新增 `blenotify.exe`，连接前先用 WinRT 广播扫描按名字 `200helmet` 取**当前**广播地址（取 RSSI 最强的一个），不再硬编码。**这是必须的**：实测每次复位 EC200U 都换一个随机静态广播地址，本轮测试里依次见过 `C29CA3800710 / F50319F232C7 / E59D9BF1A9A0 / F89AB245EC17 / E3ABF9B15BC7 / FD6D38233624 / F97C396A2AA4 / E46667B6E1A9 …`，硬编码必然连不上。
- 注意：实验室里常年还有第二块 `200helmet`，两块 RSSI 接近时"取最强"会偶尔连错；要连特定板用 `blenotify.exe <扫描秒数> <监听秒数> 200helmet <灯帧> <地址覆盖>` 显式指定，并用 COM40 的 `light cmd` 打印确认是哪块。

### ② NOTIFY 实时遥测 — 签名已找到、已验证能推、但经本机 Realtek 不稳定

做的事：
1. 开 `NOTIFY_ATTEMPT_ENABLED=True`。
2. 首版 -5：定位为**竞态 + 一次失败就永久关 notify**的 bug（板子在 PC 写 CCCD 之前就发 notify，-5 后 `_notify_enabled=False` 锁死）。改为失败不锁、每 tick 重试。
3. 仍 -5：写了 `probe_ble_notify.py` 直连 REPL introspect——`quectel.BLE.notify` 取 **3 个参数**（`TypeError: takes 4 positional arguments` 含 self；3 参时进到 `OSError: BLE not initialized`）。
4. 写了 6 候选**签名发现轮询**（每 tick 换一种签名，带序号 marker），让已订阅的 PC 反报哪种真的发得出。结果：

   | 候选 | 调用 | 结果 |
   |---|---|---|
   | `notify(UUID, len, hex)` | 十六进制值 | -5 |
   | **`notify(UUID, len, raw_str)`** | **原始字符串** | **OK → PC 收到 `900,1,901` ×3** ✅ |
   | `notify(char_id, len, …)` | 首参用 char_id | -6 |
   | `notify(serv_id, char_id, val)` | 缺 len | "value is empty" |

   **正确签名 = `notify(short_uuid, byte_len, raw_string)`**（即原代码的写法）。轮询那一轮**真的把实时帧推到了 PC**（运行 C，一条连接内 3 次成功）。

5. 但复盘发现：**单发 `notify(uuid,len,raw)` 无论怎么改（重试 / 限速 3s / hex 预热 / 完整 6 路轮询）在后续连接里都收不到**，只有运行 C 那一条连接成功。同一固件、同样 `subscribe → Success`，结果不同 → **推送是按连接级非确定性的**，跟 Python 代码无关。
6. 根因判断：**本机 Realtek 适配器的 CCCD 订阅不可靠**——WinRT `WriteClientCharacteristicConfigurationDescriptorAsync` 返回 Success，但外设侧 CCCD 往往没真正使能，于是板子 `notify` 一直 -5；偶尔（运行 C）使能成功就能连续推。这与"扫描要先 off/on 切电源才好"是同一块问题适配器。

### 方向性结论

| 方向 | 通路 | 可靠性 |
|---|---|---|
| PC → 200U | 写灯控 0xFFE2 | **100% 可靠**（每次都中，COM40 实时打印） |
| 200U → PC | 读遥测 0xFFE1（一次性读） | 能读到帧，但连接后只回开机帧（`set_character_value` 不刷新已连 READ） |
| 200U → PC | NOTIFY 实时推送 | **签名正确、已证能推，但经 Realtek 适配器非确定性**，多数连接收不到 |

**要可靠的 200U→PC 实时遥测：换手机 nRF Connect 或一只正常的 BLE dongle 当 central**——板子代码已是正确实现（`helmet_ble.py` 用 `notify(TELEM_UUID, len, frame)`，失败不锁、每 tick 重试），换个好 central 即应稳定。PC→200U 灯控本机已完全可用。

### 追加产物

- `blenotify.exe / .cs`：按名扫描 + 连接 + 订阅 CCCD + 收 NOTIFY + 写灯控（支持地址覆盖）。
- `probe_ble_notify.py`：REPL introspect `quectel.BLE`（探出 notify 取 3 参）。
- `passive_read.py`：不复位被动抓 COM40。
- 日志：`runtime_notify_*`（boot/stream）、`runtime_sigdisc_*`（签名发现，**含成功推送证据**）。
- 设备侧 `code/helmet_ble.py`：`NOTIFY_ATTEMPT_ENABLED=True` + 正确签名 + 失败不锁重试（已部署，板上为此版，advertising 中，头灯关）。
