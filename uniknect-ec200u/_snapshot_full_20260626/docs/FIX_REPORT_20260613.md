# 4G + BLE 同时上传 修复报告 — 2026-06-13

## 结论

**"BLE 广播杀死 AT/TCP" 是假象。真凶是 WS2812 右转向灯条把数据脚配到了 G9（PG9）——而 PG9 正是 NUCLEO-F413ZH 上 EC200U AT 链路的 USART6_RX。**
`Pin("G9", OUT)` 执行瞬间，F413 永远收不到模块的任何回复（发送仍正常），于是所有 AT 命令（QISEND/QIOPEN/QGPSLOC/ATI/CREG…）100% 超时。它只在 BLE 启动成功后才被调用（`Helmet BLE ready → init_light_control()`），与 BLE 完美时间相关，造成长期误导。

## 证据链（系统化调试，全部有日志）

1. **失败态模块侧健康**：QISEND 超时进行中，从 USB AT 口（COM45）查 `AT+QISTATE` socket 0 仍是 connected（绑定 uart1）；USB 口新开 socket 5 发送 `SEND OK`。→ 排除模块/射频/共存问题。
2. **不是 QISEND 特有**：`ble_at_probe` 模式下 ATI/CREG/CEREG 同样全超时。→ 整条 uart1 接收路径失效。
3. **广播本身无罪**：极简脚本（只跑 BLE 完整 12 步 + 探测，不跑 main.py 其他初始化）advertise 之后 ATI/CREG 毫秒级正常。→ 唯一差异 = `init_light_control()`。
4. **失败瞬间零 recvline**：normal 模式日志中 `AT+QBTADV=1 → OK`（53.14s）后 RX 解析线程再无任何 recvline；首个 QISEND（58.72s）发出后无任何字节返回。→ RX 物理断开特征。
5. **引脚单变量实证**（pin-kill 测试）：
   - G7 置输出 → AT 正常；G8 置输出 → AT 正常
   - **G9 置输出 → AT 立即全灭**
   - **G9 恢复 `Pin.ALT, alt=8`（USART6_RX）→ AT 立即复活**
6. **历史佐证**：旧版 `ws2812_yellow.py.bak` 中右灯条引脚为空，注释"确认右灯条 GPIO 后再填"——后来未经验证填了 G9，引入回归。

## 修改内容（共 2 个文件，板上已部署验证）

### ws2812_light.py
1. `RIGHT_DATA_PIN_NAMES = ("G9","PG9")` → `()`（物理引脚待确认后再填）。
2. 新增 `FORBIDDEN_PIN_NAMES = ("G9","PG9","G14","PG14")` 黑名单，`_make_pin` 拒绝 EC200U USART6 引脚，防止回归。
3. `init()` 对右灯条缺失容错：头灯(G7) + 左灯条(G8) 照常工作。

### main.py
1. 删除 `advertising_gnss_gate`：GNSS 与 BLE 广播并行（原门控基于错误假设，导致广播期上行无坐标）。
2. `connect_tcp_with_ble_gate` 不再"先停 BLE 再连 TCP"：原行为会在每次 TCP 重连时踢掉已连接的 BLE central；现仅保留 at_lock 串行化。

## 验证结果（修复后 5 分钟 normal 模式）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| QISEND 成功率 | 广播后 0%（39 连超时） | **196/196 = 100%**（广播后 184 次） |
| AT 超时（任何命令） | 持续 | **0** |
| GNSS 查询 | 被门控禁止 | **27 次并行运行，23 次拿到真实定位**（24.5604,118.5837 厦门，5-6 星） |
| GNSS 549（AT 路径故障） | 出现过 | **0** |
| BLE | 广播但系统瘫痪 | 12 步启动 + 持续广播，与 TCP/GNSS 共存 |

即：**4G TCP 上行（1Hz 带 GPS 坐标）+ BLE 广播 + GNSS 同时有效，零失败。**

## 遗留事项

1. **右转向灯条**：物理数据脚未知（从来就没确认过）。请测量接线后把真实引脚填入 `ws2812_light.py` 的 `RIGHT_DATA_PIN_NAMES`（禁用 G9/G14）。
2. **BLE 连接态验证**：本 PC 的 Realtek 蓝牙适配器 BLE 扫描损坏（任何设备都扫不到），无法用 bleak 连接验证。请用手机 / 原 `a7z_light_control_sim.py` 连 `200helmet` 验证遥测读取与灯控写入（URC 走同一条已修复的 RX 路径，预期正常）。
3. **频率提升**：当时为规避"BLE 冲突"而压低的速率（REPORT_HZ=1、GPS 10s 等）现在可以按需上调——根因已消除。
4. 板上当前运行的就是修复版；修复文件在 `E:\2026socchina\200U_in_test\code\`（main.py、ws2812_light.py），可直接回传仓库。

## 测试产物

- `runtime_test.log` — 修复前 normal（复现失败）
- `runtime_noble.log` — no_ble 基线
- `runtime_ble_at_probe.log` — 通道全死证据
- `runtime_stepkill.log` — 广播无罪证据
- `runtime_pinkill.log` — G9 单变量实证（杀死/复活）
- `runtime_fixed.log` — 引脚修复后验证（223/223）
- `runtime_final.log` — 最终版验证（196/196 + GNSS 并行）
