# 200U_in_test 测试报告 — 2026-06-13

## 测试对象

- 代码：`stongry/2026yiyuan` 仓库 `sEwhappened` 分支 `uniknect-ec200u/device_current_server_不稳定版本`（已 sparse-checkout 到 `repo/`，工作副本在 `code/`）
- 硬件：UniKnect F413（NUCLEO-F413ZH，定制 MicroPython 6d22ae7506 2026-04-02）+ EC200U（标准 AT 固件 EC200UCNAAR03A15M08，非 QPY）
- 端口：COM40=F413 控制台(STLink VCP)；COM45=EC200U AT；COM44=MOS；COM43=Diag；COM47/48=CP/AP Log；COM42=NMEA
- 信号：CSQ 29，LTE 注册正常，SIM READY

## 部署方式（可复用）

- `deploy_f413.py`：pyocd under-reset 复位 + 在 boot.py 8 秒 sleep 窗口内连发 Ctrl+C 抢 REPL（注意固件先跑约 10 秒 C 层网络初始化，boot.py 窗口在复位后第 10~18 秒），raw REPL base64 分块写 `/flash`，逐文件大小校验。7 个文件全部部署成功。
- `run_test.py`：复位后带时间戳抓取 COM40 运行日志。

## 测试结果（5 分钟 normal vs 5 分钟 no_ble）

| 指标 | normal（BLE 开） | no_ble 基线 |
|---|---|---|
| TCP QISEND 尝试 | 52 | 171 |
| SEND OK | 12（全部在 BLE 广播前） | 171（100%） |
| QISEND 超时 | 39 连续，无恢复 | 0 |
| QIOPEN 超时 | 0（本次连接成功） | 0 |
| GNSS 516（室内无定位，可接受） | 有 | 4 |
| GNSS 549（AT 路径异常） | 0 | 0 |

关键时间线（normal）：
- t=53.4s `[HELMET-BLE] advertising`（step 1~12 全部成功）
- t=51.3s 最后一次 SEND OK
- t=63.7s 起 `AT+QISEND=0,39 timeout (5000 ticks)` 每 ~6 秒一次，直到 296 秒测试结束，无任何恢复
- BLE 遥测一直被 `advertising_gnss_gate` 跳过

## 结论

1. 复现成功：BLE 广播一开，EC200U 的 TCP `QISEND` 立即 100% 超时且不可恢复；`no_ble` 基线完全稳定（171/171）。BLE↔TCP AT 通路冲突假设（issue 摘要中排名第 1 的原因）得到 A/B 决定性证据。
2. 本次卡点在 `QISEND` 而非上次的 `QIOPEN`（本次 TCP 在 BLE 启动前已连上），说明冲突发生在 AT 链路层面，与具体哪条 TCP 命令无关。
3. I2C 传感器（MAX30102/IMU/AHT）本测试台未接线，全部 ENODEV，属预期，与 AT 问题无关。
4. 代码本身启动流程健康：分阶段启动、BLE 12 步全过、WS2812 就绪、音频线程正常。

## 设备状态

板上已恢复为仓库原版代码（DIAG_MODE="normal"），并已复位正常运行。
`code_noble/` 保留 no_ble 变体 main.py 以便复测。

## 建议下一步

- 按 issue 文档跑 `ble_step_probe`（DIAG_BLE_STEP_LIMIT=11 vs 12）确认是否 `advertise()` 单独触发，还是 BLE start 即触发。
- 在 BLE 广播期间从 COM45 直接发 AT 验证 AT 口是否同样阻塞（区分固件 AT 客户端阻塞 vs 模块整体阻塞）。
- 若确认为 EC200U 固件级 BLE/LTE 共存问题，考虑：BLE 连接建立后停广播再做 TCP 操作、或 TCP 发送前临时停 BLE 广播的互斥方案。
