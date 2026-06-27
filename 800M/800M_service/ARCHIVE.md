# EC800M 蜂窝语音助手 — 关键技术归档

> 设备：Quectel **EC800M-CN-LE**，QuecPython OCPU 固件 `EC800MCNLER06A01M08_AI_WS_OCPU_QPY_BETA0927`（xiaozhi-AI 专用构建，含 OVKWS + Opus）。
> 服务端：开源 `xiaozhi-esp32-server`（生产机为内网服务器，凭证不入库）。
> 设备应用：`device_usr_mod/`（`main.py`=服务端唤醒版，`main_ondevice.py`=本机唤醒版，`utils.py`=音频/网络封装）。
> 调试整合页源码：`server_src/`（`vad_tuner_handler.py` 含 `/debug` 总览页，`vad_trace.py` 事件总线，`http_server.py` 路由）。
>
> ⚠️ 密码、API key、服务器 IP、HMAC 私钥等敏感信息**不在本仓库**（见 `.gitignore`）；部署套件（`deploy*.py`/`positioning/apply_*.py`/`data/.config.yaml`/`DEPLOY.md`）仅保留在本地。

---

## 1. 致命 bug：opus 一开就硬复位（真因=线程栈溢出）

**症状**：设备上电进系统后 **COM 口反复断开重枚举**；服务端日志显示每次 WS「连上→恰好 ~5s→断开」、每次换新蜂窝公网 IP、每次连接前一次 OTA → 说明**模块每 ~5–15s 整机硬复位重启**（不是软件层 WS 重连）。

**误判历程（教训）**，依次排除：
1. ❌「server-wake 24/7 持续上行 TX 掉电」——静音 VAD 门控也复位，排除。
2. ❌「供电不足」——电池 + USB-hub 双供电仍复位，排除。
3. ❌「codec 被 wedge / 过热」——完全冷断电 ~20s 也复位，排除。
4. ❌「固件/codec 损坏」——固件版本正是 xiaozhi 已知良好 build；研究判断也误推「刷固件」，被实机推翻。

**真因（实机隔离坐实）**：opus 编码栈开销大，把 opus 读/编码循环跑在**原始 `_thread.start_new_thread`（默认栈 ~8KB）** 里 → **栈溢出 → 看门狗硬复位**。
- 戳穿误判的关键实验：在**主线程 REPL** 手动 `open_opus()` + 连读 50 帧 `opus.read(60)` **完全正常**（返回真实 opus 数据 452B/帧、零复位）→ 证明 opus/固件/codec/硬件/供电全没问题，**只有放进小栈 worker 才崩**。
- 对照实验：
  - `diag`（opus 循环在原始 `_thread`，无网/无 WS）→ ~3s 复位；
  - `diag3`（同循环放进 `usr.threading.Thread(stack_size=64)`）→ 跑 1700+ 帧 / 数分钟零复位。
- 为什么原版片上唤醒不崩：原版把 opus 的 record/chat 循环**都**用 `Thread(...).start(stack_size=64)` 起；server-wake 改写误把流式循环直接在 `_boot_worker` 的原始 `_thread` 里跑 → 回归真凶。

**修法**（`main.py` / `main_ondevice.py`）：流式 / opus 循环放进 `Thread(stack_size=128)`，并在循环里每 200 帧 `gc.collect()`（opus 帧/json 是即弃垃圾，不 GC 堆会缓慢耗尽）。
**验证**：COM 48s 零断；WS 单连接持续 2+ 分钟（之前 5s）；`gc.mem_free` 稳在 ~870KB。

---

## 2. 二次唤醒（本机 OVKWS）

历史结论曾认为「二次唤醒失败 = 硬件 codec 钝化，只能 CFUN 复位清」。在第 1 节证明「硬件」判断不可靠后重测，发现**两个独立问题**：

### 2.1 OVKWS 钝化真因 = stop/start 模式切换（修法：全程不停）
原版每次对话进/出都 `ovkws_stop()` / `ovkws_start()`，把 codec 在「OVKWS 捕获」↔「opus 双工」之间反复切，切换把 codec 卡死 → 第二次听不见。
**修法**：OVKWS 开机起一次、**全程永不停**；对话时只「交接 opus 捕获排空权」（空闲 record-drain 线程排空 / 对话由 `__chat_process` 独占），OVKWS 不动。
**验证**：boot.log 实测 **连续 9 次唤醒全部成功响应**（每次 `kws state=[0,2]` 触发）。OVKWS 听觉无退化。

### 2.2 「再见之后失灵」真因 = TTS 回声门控跨会话泄漏
设备 mic+喇叭 <5cm 无 AEC，自播 TTS 会漏进 mic 误触 OVKWS，故有门控 `__server_speaking_until`：收到 TTS `start` 设成远未来、`stop` 清。
**Bug**：说「再见」→ 服务器播告别 TTS 后**立即关连接**，`stop` 消息没到设备连接就断 → 门控**卡在 1 小时后** → 之后所有唤醒被 `TTS playing, ignore` 拦掉近一小时。
**修法**：① 会话结束 `finally` 强制 `__server_speaking_until = 0`（不让 stale 状态进入空闲监听态）；② 远未来兜底 1 小时 → **30s**（中途漏 stop 也能自恢复）。

---

## 3. 两种唤醒架构 + 取舍

| | 服务端唤醒 `main.py` | 本机唤醒 `main_ondevice.py`（当前生产） |
|---|---|---|
| 唤醒判定 | 设备 24/7 流式上传，**服务器** ASR 识别「小远小远」 | 设备**本地** OVKWS 判，听到才连服务器 |
| 流量/功耗 | 一直连、一直耗流量 | 空闲只本地监听、不连服务器，**省流量/省电** |
| 二次唤醒 | 同一条 ASR 路径，天然稳 | 靠 §2.1 + §2.2 两个修法 |
| 服务器配置 | `server_side_wake: true` + `awake_sleep_time` | `server_side_wake: false` + `close_connection_no_voice_time: 20` |
| 设备端 VAD 门控 | 有声才上传（省 TX） | 不需要（本地 OVKWS 已门控） |

服务端唤醒门控逻辑在 `core/handle/receiveAudioHandle.py:startToChat`（休眠时只放行含「小远」的 ASR）+ `no_voice_close_connect`（静默回休眠、不关连接）。两版 main.py 都留库，可随时切换（设备 `main.py` ↔ `main_serverwake.py` 改名 + 切服务器 `server_side_wake`）。

---

## 4. 调试整合页 `/debug`

`server_src/vad_tuner_handler.py` 的 `DASH_HTML` + `handle_dash`，路由在 `http_server.py`（`/debug`、`/vad/tuner`、`/kws/tuner` 都指向它；旧单页保留 `/vad/legacy`、`/kws/legacy`）。一页汇总（全部 SSE 实时）：
- **对话流**（STT→LLM→TTS）：订阅 `/xiaozhi/llm/stream`（kind=asr/query/reasoning/tool_call/final）。
- **设备/唤醒/连接事件**：订阅 `/kws/stream`（conn connect/disconnect + asr 决策）。
- **VAD 实时波形 + 阈值热调**：订阅 `/vad/stream`，`POST /vad/params`（即时生效）、`/vad/save`（写回配置）。
- **KWS 阈值**：`GET/POST /kws/threshold`（OVKWS 唤醒灵敏度；值高=难触发/少误唤，低=易触发）。

事件总线 `vad_trace.py`：`bus.record()`（VAD 帧）/ `bus.record_wake()`（唤醒/连接事件），环形缓冲 + SSE 广播 + 参数热更新（SileroVAD 单例改属性即生效）。

> 注：本机唤醒版固件精简掉了「阈值热拉」，改 KWS 阈值需写设备 `/usr/kws_thr.txt`（`utils.start_kws` 在 `ovkws_start` 时读取，范围 0.1~0.99）+ 重启；如需 `/debug` 滑块直接热生效，给 `main_ondevice.py` 加回轮询即可（代价：改阈值那一下做一次 OVKWS 重启，非每轮对话）。

---

## 5. QuecPython 操作铁律（本轮血泪）

- **复位 API**：`from misc import Power; Power.powerRestart()`——`machine.reset()` 不存在（AttributeError）。
- **固件版本**：`modem.getDevFwVersion()`；`uos.uname()`。
- **opus/音频一开就 ~3s 硬复位** → 先怀疑 worker 栈太小：主线程 REPL 手跑若正常，就把 opus 循环改到 `Thread(stack_size>=64)`，别用裸 `_thread.start_new_thread`。
- **诊断固件**写**持久** `/usr/diag.log`（append 不 truncate），跨复位累积看死点（`main.py` 每次开机 truncate `boot.log` 会丢崩前痕迹）；逐行 REPL 隔离哪个调用崩。
- **REPL 多行 `try/except` 卡续行不执行** → 只用单行；判存在再删/改名：`('x' in uos.listdir('/usr')) and uos.rename(...)`。
- **反复重启抢不到 REPL**：开机窗口 `\r\x03\x03` 抢到 → 单行把 `/usr/main.py` 改名 `.off` → 临近 worker 复位重启进无自启干净态 → COM 稳 → 再 fs CLI 推送。
- **`qpy_device_fs_cli.py` push** 用本地文件名作远端名（要 `/usr/main.py` 就把本地命名 main.py，或推后 REPL rename）；`--push-via repl` 是**全局选项放子命令前**；走 PowerShell（Git Bash 会篡改 `/usr` 路径）。
- **SIM 重读**：软复位/`Ctrl-D` 不读卡，必须 `AT+CFUN=1,1` / `net.setModemFun(1,1)`。

---

## 6. 部署（脱敏说明，凭证见本地套件）

- **设备**：`qpy_device_fs_cli.py --port COMxx --push-via repl push --local <file> --remote-dir /usr` 经 COM REPL 推送；`misc.Power.powerRestart()` 重启自启。
- **服务端**：SSH 上传补丁到 `xiaozhi-server`，`py_compile` 校验后 `systemctl restart xiaozhi`。服务器地址/口令/各 API key 全部仅存本地 redeploy 套件，**不入库**。
- 切换唤醒模式：设备改名 `main.py`↔`main_serverwake.py`；服务器 `data/.config.yaml` 切 `server_side_wake`。
