# TASK-015分析报告

## 问题
用户日志显示心率已经计算成功，但随后 `AT+QGPSLOC=2` 和 `AT+QISEND` 出现 3 秒、5 秒超时，询问是硬件接触不良还是软件上传程序容易阻塞。

## 关键日志证据
- `HEART state=ok ... beat=True calc=True ... bpm=67`
- `AT+QGPSLOC=2 timeout (3000 ticks)`
- `AT+QISEND=0,60 timeout (5000 ticks)`
- 超时后心率日志仍能输出：`HEART state=ok ... bpm=67`，后续又因超过 hold 时间显示 `bpm=0`

## 代码证据
- `main.py` 中 `upload_loop()` 在同一个循环内顺序执行：
  - `read_sensors()`
  - `gnss.get_location()`
  - `sock.send(...)`
  - `_poll_downlink(...)`
  - `time.sleep(iv)`
- 因此 `gnss.get_location()` 或 `sock.send()` 任一阻塞，都会阻塞心率读取、LCD 刷新和上传。
- `main.py` 还启动 `audio_loop()`，其中 `audio_record_uploader.py` 会使用 `quectel.Network()`、socket、HTTP 上传；这可能与传感器上传共用 EC200U/AT 资源。

## 判断
- 第一判断：更像软件架构/AT 链路阻塞问题，不像 MAX30102 接触不良。
- 理由：心率已经 `calc=True`，IR 和 BPM 都正常；卡顿发生在 `QGPSLOC` 和 `QISEND`。
- 硬件仍可能作为背景因素存在，例如 EC200U 信号差、供电不稳、天线/GNSS 状态差会放大 AT 超时，但直接阻塞点在软件调用链。

## 建议修复方向
- 将 MAX30102/LCD 采样从 `upload_loop()` 拆出去，单独线程定时采样，避免被 GNSS/TCP 阻塞。
- 降低 GNSS 查询频率，不要每个 10Hz 循环都调用 `gnss.get_location()`。
- 发生 `QISEND` 超时时立即关闭 socket 并延迟重连，不要在同一轮继续堆积 AT 命令。
- 如果录音上传不必须同时运行，测试时先关闭 `audio_loop()` 以排除 AT/socket 资源竞争。

## 本轮是否修改代码
- 未修改代码；本轮为原因分析。
