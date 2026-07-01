# EC800M 4G 语音助手 (设备端+服务端主链路)

> 子系统 id: `ec800m-voice`　仓库根: `E:/2026socgit`
> 精读目录: `800M/800M_service`、`800M/ec800m-voice-chat`、`800M/code`

---

## 1. 概述

本子系统是整个融合系统里的**蜂窝语音交互平面**：一块基于移远 **EC800M-CN-LE** 的 Audio Core Board（4G Cat.1 + 麦克风 + 喇叭），通过 4G 蜂窝网连接自建的开源 **xiaozhi-esp32-server** 服务端，实现「唤醒词 → ASR → LLM → 工具调用 → TTS」的全语音对话闭环。设备无屏、无键（生产版），一切靠语音；助手人设名为 **「小远」**，唤醒词 **「小远小远」**。

系统里存在**两条并行实现线**，本报告以「当前生产线」为主、「遗弃线」为辅：

| 线 | 目录 | 状态 | 技术栈 |
|---|---|---|---|
| **开源小智服务端线（当前生产）** | `800M/800M_service`、`800M/code/xz` | ✅ 在用 | EC800M OVKWS/VAD/Opus → xiaozhi-esp32-server → SenseVoice ASR / DeepSeek LLM / 火山(或 EdgeTTS) / WSS |
| 小菲音色自建后端线（遗弃 2026-06-25） | `800M/ec800m-voice-chat` | ⚠️ 暂弃 | FireRedASR + GPT-5.4 + Bert-VITS2 小菲音色 + 手写 usocket/ussl HTTPS + RTX 5090 + FRP 隧道 |

设备在系统里既是**独立的 4G 语音入口**（脱离骑行头盔/AR 也能单独工作），也提供**外部 REST 数据网关**（带 HMAC 私钥鉴权，把 ASR / LLM 对话流暴露给外部系统消费）与**调试整合页 `/debug`**（对话流 + 唤醒/连接事件 + VAD 波形 + KWS 阈值热调）。此外还有一个**无 GNSS 的基站定位子模块**，把城市级位置喂给服务端 `get_weather`。

---

## 2. 硬件与平台

### 2.1 模组 / 板卡

| 项 | 值 |
|---|---|
| 模组 | Quectel **EC800M-CN-LE**（4G Cat.1，**无 GNSS**，-LE 后缀） |
| 板卡 | EC800M **Audio Core Board**（麦克风 + 喇叭一体，mic 与 spk 间距 **< 5cm**，无硬件 AEC） |
| IMEI | `865261083108979`（设备 MAC/Device-Id 由 IMEI 派生） |
| Device-Id（早期 121 服务器） | `12:f3:4b:7f:26:73`（IMEI 865261083108979 派生） |
| 运行时 | QuecPython OCPU（片上 Python，非 AT） |

### 2.2 固件（两套）

| 固件 zip | 大小 | 用途 | 关键能力 |
|---|---|---|---|
| `QPY_OCPU_V0004_EC800M_CNLF_FW.zip` | 6.9 MB | 官方稳定版（回滚用），内部标号 `EC800MCNLER06A05M08_OCPU_QPY` | 标准 QuecPython，**无** `ovkws_*` / `vad_*` |
| `EC800MCNLER06A01M08_AI_OCPU_QPY_TEST04181526.zip` | 41 MB | 小智 AI 特供（生产刷入） | 标准 QuecPython **+ 硬件 KWS + 硬件 VAD + Opus 编解码** |

> 生产实际锁定的固件版本字符串为 **`EC800MCNLER06A01M08_AI_WS_OCPU_QPY_BETA0927`**（xiaozhi-AI 专用构建，含 OVKWS + Opus，被反复验证为「已知良好 build」）。
> 验证 AI 固件是否含硬件语音 API：`audio.Record(0)` 上应出现 `['ovkws_start','ovkws_stop','ovkws_set_callback','vad_start','vad_stop','vad_set_callback']`。

### 2.3 引脚 / 音频通道

| 资源 | 引脚 / 值 | 说明 |
|---|---|---|
| LED | **GPIO29**（`Pin.GPIO29`，OUT，PULL_DISABLE） | 生产版 `main.py`/`main_ondevice.py` 状态灯（对话/上传亮） |
| PA 功放使能 | **GPIO33**（`aud.set_pa(33)`，高电平开） | `AudioManager(pa_number=33)` |
| 按键（遗弃线） | **GPIO27**（上拉、按下为低、polling 模式） | 遗弃线 hold-to-talk；ExtInt 与 audio 硬件冲突故改轮询 |
| 充电（历史） | GPIO3（`ChargeManager`，PULL_PU） | 生产 main 已删充电逻辑 |
| 音频通道 | **channel 0**（听筒 + MIC 同通道） | VAD/OVKWS/opus 均在 channel 0 共存 |
| 音量 | **7 / 11 ≈ 64%**（`setVolume(7)`，范围 0–11） | MCP 工具可 +/- 调 |
| 麦克风增益 | `rec.gain_set(3, 9)`（codec=3 / dsp=9） | BETA0927 上有效；BETA0820 上会静音 |

### 2.4 串口枚举（USB）

| COM 口 | 角色 |
|---|---|
| COM9 | DIAG |
| COM10 | REPL（QuecPython 交互 / 文件推送） |
| COM11 | AT（`AT+CFUN=1,1` 复位 modem 重读 SIM） |

### 2.5 服务端平台

| 项 | 值 |
|---|---|
| 生产服务器 | `114.66.31.212`（root / `tkpfFTSA7218`） |
| 早期服务器 | `121.205.88.239`（code/xz 旧版）；更早自建线 `106.126.2.127` / RTX 5090 |
| 服务根目录 | `/root/darken_neko/800m_service/xiaozhi-esp32-server/main/xiaozhi-server` |
| 上游代码 | `xinnan-tech/xiaozhi-esp32-server`，**锁定 commit `3088ddce382d1080cb84cd685db8ef6b6adf772b`** |
| Python / venv | 3.11.2，`SRV/.venv` |
| systemd 单元 | `xiaozhi.service` |
| WebSocket | `ws://114.66.31.212:8000/xiaozhi/v1/`（端口 8000） |
| HTTP（OTA/vision/mcp/调试/外部API） | `http://114.66.31.212:8003`（端口 8003） |
| 日志 | `/tmp/xz_server.log` |

选定模块（`data/.config.yaml` → `selected_module`）：
`VAD: SileroVAD` / `ASR: FunASR`(本地 `models/SenseVoiceSmall`) / `LLM: DeepSeekLLM`(`deepseek-v4-flash`, https://api.deepseek.com) / `TTS: HuoshanDoubleStreamTTS`(备 EdgeTTS) / `Memory: nomem` / `Intent: function_call`。

---

## 3. 软件架构与关键模块

### 3.1 设备端（QuecPython，推到 `/usr/`）

生产设备应用在 `800M/800M_service/device_usr_mod/`（原版备份在 `device_usr/`），与 `800M/code/xz/deploy/` 为同源两份。核心文件：

- **`main.py`（服务端唤醒版）** — 架构：**服务端唤醒 + 设备端能量 VAD 门控流式**。
  - 不用 OVKWS；本地 `audio.Record.vad_start()` 只判「有没有声音」。
  - 只在 VAD 有声（含 **800ms 尾音 `VOICE_TAIL_MS`**）时才把 opus 帧流式上传；静音不发 → 大幅降低上行 TX 占空比，避开「24/7 持续发射→模块复位」。
  - 服务器端 ASR 从上传音频里识别「小远小远」完成唤醒（`server_side_wake` 门控）。
  - 静音期每 **20s（`KEEPALIVE_MS`）** 发一个极小 `listen("start",auto)` keepalive，防蜂窝 NAT 掐断空闲 TCP。
  - **回声门控** `__server_speaking_until`：收到 TTS `start` 置成远未来、`stop` 置成 now+**300ms**，期间不上传（防 spk<5cm 漏进 mic 自激）。
  - **关键**：流式 `__chat_process` 循环跑在 `Thread(stack_size=128)`，每 200 帧 `gc.collect()`（见 §7.1 栈溢出真凶）。

- **`main_ondevice.py`（本机唤醒版，当前生产）** — 架构：**设备本地 OVKWS 判词，听到才连服务器**。
  - **OVKWS 开机起一次、全程永不停**（关键：避免 stop/start codec 模式切换钝化，见 §7.2）。
  - 空闲态：`__record_drain` 线程（`Thread(stack_size=64)`）持续 `opus_read()` 排空采集缓冲，OVKWS 在旁监听；**不连服务器 → 省流量省电**。
  - 唤醒回调 `on_keyword_spotting(state)`：`state[0]==0 and state[1]!=0` 判为唤醒；`in_chat` / TTS 回声期忽略；否则起 `__chat_session`（`Thread(stack_size=128)`）。
  - 对话流程：停 drain → `__chat_process` 独占 `opus_read`+上传 → `hello()` + `wakeword_detected("小远小远")` + `listen("start",auto)` → 循环收发 opus。
  - `finally` 强制 `__server_speaking_until = 0` 清回声门控（修「再见后失灵」，见 §7.2.2），再恢复 drain。TTS start 兜底改 **30s**（漏 stop 也能自恢复）。

- **`utils.py`** — `AudioManager`（channel/volume/pa 封装 + opus 双工 + OVKWS/VAD 回调）、`NetManager`（`dataCall` 回调 + `make_cfun` 复位）、`TaskManager`（优先级队列线程池）、`Button`（ExtInt 长短按，生产未用）。
  - `open_opus()`：`audio.Audio.PCM(0,1,16000,2,1,15)` + `Opus(pcm,0,60000)`；`opus_read()=opus.read(60)`（60ms 帧）。
  - `start_kws()`：`ovkws_start(["_xiao_tian_xiao_tian","_xiao_yuan_xiao_yuan","_jiang_gou_jiang_gou"], gate)`；`gate` 默认 **0.6**，可被 `/usr/kws_thr.txt`（范围 **0.1–0.99**）覆盖。
  - `rebuild_rec()`：二次唤醒钝化「最后一招」——安全重建 `audio.Record`（新建成功才替换旧的）。

- **`protocol.py`** — `WebSocketClient`（`uwebsocket`）。
  - 连接前先跑 `OTA()` 拿到实际 `websocket.url` / `token` / `firmware.version`。
  - 连接 header：`Authorization: Bearer <token>` / `Protocol-Version` / `Device-Id`(MAC) / `Client-Id`(uuid4)。
  - MAC 由 IMEI 派生：`uuid.UUID(int=int(modem.getDevImei()))[-12:]` 每两位加冒号。
  - 消息类型方法：`hello()` / `listen(state,mode)` / `wakeword_detected(text)` / `abort()` / `report_iot_*` / `send_mcp()` + 一整套 MCP JSON-RPC（音量增减/静音/设音量/改唤醒词）。
  - `__recv_thread_worker`（`Thread(stack_size=64)`）：字符串→JSON 走 json handler，二进制→audio handler(opus 播放)；收到 `None`/`""` 判连接断开置 `connect_flag=False`。

- **`OTA_test.py`** — 开机 `request.post http://114.66.31.212:8003/xiaozhi/ota/`（`version:"1.0.1"`）换取实际 WSS 地址/token；旧地址注释保留。

### 3.2 服务端自定义 deltas（`800M/800M_service`）

上游代码靠 git clone 锁定 commit 拉回，本仓库只存**自定义改动**：

- **`data/.config.yaml`** — override 配置（模块选择 / prompt「小远」人设 / wakeup_words / functions 白名单 / cell_locator / exit_commands）。
- **`plugins_func/functions/*.py`** — 19 个工具函数，整目录覆盖。启用的免 key 技能：`change_role / web_search / get_weather / get_daily_news / get_today_history / get_hitokoto / get_lunar(cnlunar 本地算) / get_news_from_newsnow / play_music / get_exchange_rate / handle_exit_intent`。
  - `get_weather.py`：wttr.in 版（替上游 qweather 版），支持基站/IP 定位回退。
  - `get_lunar.py`：需 `cnlunar==0.2.0`（上游 requirements 不含，必须手动装）。
  - `handle_exit_intent.py`：LLM 判退出意图 → `conn.close_after_chat=True` → 播告别 TTS → 关连接。
- **`server_src/`** — 调试整合页源码：`vad_tuner_handler.py`（`/debug` 总览页 `DASH_HTML` + VAD/KWS 处理器）、`vad_trace.py`（事件总线：VAD 帧 + 唤醒/连接事件，环形缓冲 + SSE 广播 + 参数热更新）、`http_server.py`（路由注册）。
- **`external_api/`** — REST 数据网关（HMAC 私钥鉴权）：路由/ASR 捕获/reasoning 捕获/关思考 4 个 patch + `gen_keys.py` + JS/PY/SH 客户端示例 + WS 注入测试。
- **`positioning/`** — 基站定位套件（见 §3.4）。
- **`vad_tuner/`** — VAD 调音台部署脚本 + 打桩过的 silero/ http_server 补丁。
- **`deploy.py`** — paramiko SFTP 推 `plugins_func/functions/*.py` + `data/.config.yaml` 到 SRV，再 `systemctl restart xiaozhi`（幂等，支持 `--dry-run`/`--no-restart`）。

### 3.3 服务端插桩（`800M/code/xz/server_patches`，早期 121 服务器）

- `patch_funlocal.py`：修 `core/providers/asr/fun_local.py` 把 string 当 dict 索引的 bug（ASR 静默返回空）。
- `patch_get_weather_jwt.py`：给 get_weather 加 QWeather Ed25519 JWT 认证。
- `llm_trace.py` + `llm_trace_handler.py` + `patch_llm_trace.py`：进程内 trace bus（环形 2000 条 + 异步广播）+ aiohttp 三接口 + 给 `core/connection.py:chat()` 5 处插桩，全部幂等。

### 3.4 基站定位子模块（`800M/800M_service/positioning`）

- `device_cell_report.py`（设备端）：`net.getCellInfo()` 读原始 LTE 小区 → **MCC 十六进制转十进制** → ujson payload → 注入 WS `hello`（选项 A）或 HTTP POST `/lbs`（选项 B）。
- `server_cell_resolver.py`（服务端）：OpenCelliD SQLite 本地查 + 在线 API 备用 + 高德逆地理/IP 定位 → 城市名 → 喂 wttr.in。
- `build_china_cells.py` / `cells.sqlite`：MCC=460 中国库（13.9 万条，~9MB）。
- `apply_server_patch.py` / `apply_celldb_config.py`：幂等打补丁 + 传库 + 配置 + 冒烟。

---

## 4. 关键文件清单

| 路径 | 作用 |
|---|---|
| `800M/800M_service/ARCHIVE.md` | 关键技术归档（栈溢出/二次唤醒/两种架构/调试页/操作铁律） |
| `800M/800M_service/DEPLOY.md` | 服务端「炸了重建」手册（连接信息/锁定 commit/依赖/runbook/冒烟） |
| `800M/800M_service/EXTERNAL_API.md` | 外部 REST 数据 API 规范（HMAC 鉴权/事件模型/接口清单，脱敏版） |
| `800M/800M_service/deploy.py` | paramiko SFTP 推 deltas + `systemctl restart xiaozhi` |
| `800M/800M_service/data/.config.yaml` | 服务端 override（模块/人设/functions/cell_locator/exit_commands，含真实 key ⚠️） |
| `800M/800M_service/device_usr_mod/main.py` | 设备端「服务端唤醒 + VAD 门控流式」版 |
| `800M/800M_service/device_usr_mod/main_ondevice.py` | 设备端「本机 OVKWS 唤醒」版（当前生产） |
| `800M/800M_service/device_usr_mod/utils.py` | AudioManager / opus / OVKWS / VAD / NetManager / Button |
| `800M/code/xz/deploy/protocol.py` | WebSocketClient（hello/listen/wakeword/abort/MCP） |
| `800M/code/xz/deploy/OTA_test.py` | 开机 OTA 换取 WSS 地址/token |
| `800M/code/xz/README.md` | 早期 121 服务器链路 + 修复历程 + LLM Trace API 文档 |
| `800M/800M_service/server_src/vad_tuner_handler.py` | `/debug` 整合页 + VAD/KWS 调音台处理器 |
| `800M/800M_service/server_src/vad_trace.py` | VAD/唤醒事件总线（环形缓冲 + SSE + 热更新） |
| `800M/800M_service/server_src/http_server.py` | 8003 端口全部路由注册 |
| `800M/800M_service/external_api/gen_keys.py` | 生成/查看 HMAC 密钥库 `data/.api_keys.json`（0600） |
| `800M/800M_service/positioning/device_cell_report.py` | 设备端小区上报（MCC hex→dec + hello 注入 + HTTP 兜底） |
| `800M/800M_service/positioning/server_cell_resolver.py` | 服务端小区→坐标→城市解析 |
| `800M/800M_service/positioning/README.md` / `REDEPLOY.md` | 基站定位设计文档 / 重部署顺序 |
| `800M/ec800m-voice-chat/README.md` | 遗弃线（小菲音色自建后端）设计与踩坑 |
| `800M/ec800m-voice-chat/firmware/README.md` | 固件备份 + 刷机 + 救砖说明 |
| `800M/code/xz/server_patches/` | fun_local 修复 / QWeather JWT / LLM trace 插桩 |

---

## 5. 协议与数据格式

### 5.1 WSS 语音对话协议（设备 ↔ xiaozhi-server）

- **传输**：WebSocket，`ws://<host>:8000/xiaozhi/v1/`。连接 header：`Authorization: Bearer <token>` / `Protocol-Version` / `Device-Id`(设备 MAC) / `Client-Id`(uuid4)。
- **音频**：Opus，**16000 Hz / 单声道 / 帧 100ms**（hello 声明 `frame_duration:100`；设备侧 `opus.read(60)` 读 60ms）。二进制帧=opus 音频，文本帧=JSON 控制。

hello（设备首帧）：

```json
{ "type":"hello", "version":1, "transport":"websocket",
  "audio_params":{ "format":"opus","sample_rate":16000,"channels":1,"frame_duration":100 },
  "features":{ "consistent_sample_rate":true, "mcp":true } }
```

listen / wakeword / abort / tts：

```json
{ "type":"listen", "state":"start|stop|detect", "mode":"auto|manual|realtime", "session_id":"" }
{ "type":"listen", "state":"detect", "text":"小远小远" }        // wakeword_detected
{ "type":"abort",  "reason":"" }
{ "type":"tts",    "state":"start|stop" }                       // 服务端下行，驱动回声门控
```

- **MCP（JSON-RPC 2.0）**：`{"type":"mcp","payload":{...}}`，`protocolVersion:"2025-9-03"`；设备暴露工具 `setvolume_down/up/close/setvolume(0-11)/new_name(拼音下划线唤醒词)`。

### 5.2 OVKWS 唤醒回调

- `ovkws_start(["_xiao_tian_xiao_tian","_xiao_yuan_xiao_yuan","_jiang_gou_jiang_gou"], gate)`，`gate` ∈ [0.1, 0.99]，默认 0.6。
- 回调 `state = [类型, 关键词索引]`，**无置信度分数**（故调音台只能设阈值+数唤醒率，画不了曲线）；`state[0]==0 and state[1]!=0` 判唤醒。低阈值=灵敏易误唤，高=严格易漏唤。

### 5.3 外部 REST 数据 API（HMAC-SHA256 私钥鉴权，端口 8003）

- **签名**：`string_to_sign = "{timestamp}\n{method}\n{path}\n{body_sha256_hex}"`；`signature = hex(HMAC_SHA256(secret, string_to_sign))`。空体 SHA-256 固定 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- **传输**：Header 模式 `X-Api-Key/X-Timestamp/X-Signature`；Query 模式（SSE）`?api_key=&ts=&sign=`。
- **防重放窗口**：默认 **300s**；密钥库 `data/.api_keys.json`（0600，按 mtime 热加载）。
- **事件 kind**：`asr / query / reasoning / chunk / final / tool_call`，进程内环形 **2000** 条。
- **接口**：`GET /xiaozhi/api/v1/{health(免鉴权) | sessions | asr | llm | dialogue | stream(SSE)}`；通用过滤 `session/device/since/limit`。
- 早期 121 服务器另有一套**无鉴权** LLM Trace：`GET /xiaozhi/llm/{history|sessions|stream}`。

### 5.4 基站定位 payload（设备 → 服务端）

```json
{ "v":1, "type":"cell", "ts":<ms>, "device_id":"<IMEI>", "radio":"LTE",
  "serving":{ "radio":"LTE","serving":true, "mcc":460,"mnc":0,
              "cid":187055887,"tac":12880,"lac":12880,"pci":123,"earfcn":1850,
              "rsrp":-85,"rsrq":-10,"sinr":12 },
  "neighbors":[ { "mcc":460,"mnc":0,"cid":187055888,"pci":200,"rsrp":-98 } ] }
```

- LTE 元组布局：`(flag,cid,mcc,mnc,pci,tac,earfcn,rssi,rsrq,sinr)`，`flag==0`=服务小区；第 8 位名义 RSSI 实为 RSRP。
- **★ MCC 十六进制坑**：EC600M/EC800M 系列 `getCellInfo()`/`getServingMcc()` 返回的 MCC 是十六进制，`0x460` 的十六进制数字串 `"460"` 才是真 MCC（中国 460）；`_mcc_hex_to_dec()`：`"%x"%0x460 → "460" → int("460")=460`。MNC 本身十进制。LTE 的 TAC = OpenCelliD 的 area 列。

---

## 6. 数据流与工作流程

**本机唤醒版（当前生产）一次对话**：

1. 开机 `_boot_worker`：等 5s → `_wait_network()`（`sim.getStatus()==1` + `checkNet.waitNetworkReady()==(3,1)`，重试 40 次）。
2. `Application.run()`：`open_opus()` 打开 16k/60ms 双工 → `start_kws()` 启 OVKWS（全程不停）→ `start_record_drain()` 空闲排空。
3. 用户说「小远小远」→ OVKWS 回调 `state=[0,2]` → 若不在对话且非 TTS 回声期 → 起 `__chat_session`。
4. 停 drain → `hello()`（先 OTA 拿 WSS）→ `wakeword_detected("小远小远")` → `listen("start",auto)` → 循环 `opus_read()`→`send()`。
5. 服务端：SenseVoice ASR → DeepSeek LLM（可 function_call：天气/农历/汇率/新闻…）→ 火山/Edge TTS，下行 opus + `tts:start/stop`。
6. 设备收 TTS 下行 opus → `opus_write()` 播放；`tts:start` 置回声门控 30s、`tts:stop` 置 300s ms 后清。
7. 用户说「再见/退出」→ LLM 调 `handle_exit_intent` → 播告别 TTS → 服务端关连接 → `connect_flag=False` → `__chat_process` 退出。
8. `finally`：强清 `__server_speaking_until=0` → `start_record_drain()` 回到 OVKWS 待命。

```mermaid
flowchart TD
  A["开机 _boot_worker: 等5s + 等网络"] --> B["open_opus 16k/60ms + start_kws OVKWS 全程不停"]
  B --> C["空闲: record_drain 排空 + OVKWS 本地监听 (不连服务器)"]
  C -->|"听到 小远小远 state=[0,2]"| D{"in_chat 或 TTS 回声期?"}
  D -->|是| C
  D -->|否| E["停 drain, 连 WSS: hello + wakeword_detected + listen start"]
  E --> F["循环 opus_read -> send (16k opus)"]
  F --> G["服务端 SenseVoice ASR -> DeepSeek LLM (+function_call) -> 火山/Edge TTS"]
  G --> H["下行 opus + tts:start/stop -> 设备 opus_write 播放, 置回声门控"]
  H -->|"说 再见 -> handle_exit_intent"| I["服务端关连接 connect_flag=False"]
  I --> J["finally: 清回声门控 + 恢复 record_drain"]
  J --> C
```

---

## 7. 关键技术与攻坚

### 7.1 致命 bug：opus 一开就硬复位（真因=线程栈溢出）

- **问题**：上电后 COM 口反复断开重枚举；服务端见 WS「连上→恰好 ~5s→断开、每次换新蜂窝 IP」→ 实为**模块每 5–15s 整机硬复位**。
- **误判弯路（依次排除）**：① server-wake 24/7 持续 TX 掉电（VAD 门控静音也复位，排除）② 供电不足（双电池+USB-hub 强供电不解）③ codec wedge/过热（完全冷断电不解）④ 固件/codec 损坏（固件正是已知良好 BETA0927）。
- **根因**：opus 编码栈开销大，把 opus 读/编码循环跑在**原始 `_thread.start_new_thread`（默认栈 ~8KB）** → **栈溢出 → 看门狗硬复位**。
- **戳穿实验**：主线程 REPL 手动 `open_opus()` + 连读 50 帧 `opus.read(60)` **完全正常**（452B/帧、零复位）→ 只有放进小栈 worker 才崩。对照：`diag`(原始 `_thread`)~3s 复位；`diag3`(`Thread(stack_size=64)`)跑 1700+ 帧零复位。
- **解**：流式/opus 循环放进 `Thread(stack_size=128)`，每 200 帧 `gc.collect()`（opus 帧/json 即弃垃圾）。验证：COM 48s 零断、WS 单连接 2+ 分钟、`gc.mem_free` 稳 ~870KB。

### 7.2 二次唤醒（本机 OVKWS）两个独立真凶

- **7.2.1 OVKWS 钝化 = stop/start 模式切换**：原版每次对话进出都 `ovkws_stop()`/`ovkws_start()`，把 codec 在「OVKWS 捕获」↔「opus 双工」反复切 → 卡死第二次听不见。**解**：OVKWS 开机起一次、**全程永不停**，对话时只交接 opus 排空权。验证：boot.log 连续 9 次唤醒全部响应。
- **7.2.2 「再见之后失灵」= TTS 回声门控跨会话泄漏**：说「再见」→ 服务器播告别 TTS 后**立即关连接**，`stop` 消息没到连接就断 → `__server_speaking_until` 卡在远未来（1 小时）→ 之后所有唤醒被 `TTS playing, ignore` 拦近一小时。**解**：① 会话 `finally` 强制 `__server_speaking_until=0`；② 远未来兜底 1 小时 → **30s**（漏 stop 自恢复）。

### 7.3 mic 增益 / AEC 自压人声

- **问题**：Audio Core Board mic+spk<5cm，duplex codec 自启 AEC 把人声当回声压掉 → 录到的不是用户声。
- **解**：`gain_set(3,9)`（BETA0927 有效，BETA0820 会静音）；回声用**时间戳门控** `__server_speaking_until`（TTS 期 + 300ms post-guard 不上传）代替，绕开无 AEC。

### 7.4 ASR 全乱码 / 静默返回空

- 服务端 `fun_local.py` 把 string 当 dict 索引 → ASR 静默吞异常返回空（`patch_funlocal.py` 修 `text['content']→text`）。
- `models/SenseVoiceSmall/model.pt`（936MB）缺失 → ASR 全是韩/英/中乱码；从 modelscope 拉回。
- VAD `min_silence_duration_ms` 从默认 200ms → **700ms**：太短会把一句话自然停顿切碎（语言乱跳/乱码）。

### 7.5 火山双向流式 TTS 鉴权模式坑

- xiaozhi 的 `huoshan_double_stream.py` 写死旧版头（`X-Api-App-Key`+`X-Api-Access-Key`）→ 新版账号必然 401，响应体 `load grant: requested grant not found`（这是**鉴权模式不匹配**，不是没开通）。
- **解**：`apply_huoshan_tts.py` 打补丁——有 `api_key` 就发 `X-Api-Key` + `X-Api-Resource-Id`。效果：首音频 **0.208s**（EdgeTTS 2.15s，快 ~10×）。speaker `zh_male_yangguangqingnian_uranus_bigtts`，`resource_id: seed-tts-2.0`。

### 7.6 定位：无 GNSS 只能基站定位

- EC800M-**LE** 无 GNSS（`quecgnss` 仅 -GA 版）；QuecLocator 支持表不含 EC800M。唯一可行 = `net.getCellInfo()` 原始小区 + 服务端解析。
- **MCC 十六进制坑**（见 §5.4）。解析源：OpenCelliD 本地库（国内覆盖稀 ~2% 多 miss）→ miss 回落**高德 IP 定位**（设备蜂窝 IP，国内准，实际主力）；高德基站坐标接口需企业认证（基础 key 10012）。端到端冒烟：`{460,0,26740,189308163}→(27.9984,120.5267)→wttr.in` 真实天气通过。

### 7.7 QuecPython 操作铁律

- 复位 = `from misc import Power; Power.powerRestart()`（`machine.reset()` 不存在）。
- SIM 重读必须 `AT+CFUN=1,1`（COM11）/`net.setModemFun(1,1)`；`Ctrl-D` 软复位不读卡。
- 诊断写**持久** `/usr/diag.log`（append 不 truncate）跨复位看死点。
- REPL 多行 try/except 卡续行 → 只用单行；`('x' in uos.listdir('/usr')) and uos.rename(...)`。
- 推文件 `qpy_device_fs_cli.py --push-via repl push` **走 PowerShell**（Git Bash 会把 `/usr` 转成 `/C:/...`）。

### 7.8 遗弃线（小菲音色自建后端）踩坑摘录

QPY `request` 模块 HTTPS 后 SSL 上下文污染（`InvalidSchema`）→ `usocket+ussl` 手写 POST 根治；用户分区仅 589KB → TTS ≤32kHz 64kbps 保 <500KB；MP3 解码器不支持多段拼接 → 服务端 per-sentence PCM 拼接一次 encode；GPIO27 ExtInt 与 audio 冲突 → polling。

---

## 8. 部署 / 运行 / 状态

### 8.1 设备端

1. 刷小智 AI 固件 BETA0927（`fw/EC800MCNLER06A01M08_AI_..`）→ 验证 `ovkws_*`/`vad_*` 存在。
2. `qpy_device_fs_cli.py --port COM10 --push-via repl push --local <file> --remote-dir /usr`（PowerShell）推 `device_usr_mod/` 或 `code/xz/deploy/` 全套到 `/usr/`。
3. `misc.Power.powerRestart()` 重启自启 `/usr/main.py`；`print(open("/usr/boot.log").read())` 期望见 `on-device wake ready` / `kws started`。
4. 切唤醒模式：设备改名 `main.py`↔`main_serverwake.py`；服务器 `data/.config.yaml` 切 `server_side_wake`。改 KWS 阈值：写 `/usr/kws_thr.txt`（0.1–0.99）+ 重启，或用 `/kws/tuner` 热调。

### 8.2 服务端

- 平时推 deltas：`python E:\2026socgit\800M\800M_service\deploy.py`（SFTP 覆盖 functions + config → `systemctl restart xiaozhi`）。
- 全新重建：见 `DEPLOY.md`（clone 锁定 commit → venv 装依赖 + `cnlunar==0.2.0` → 覆盖 deltas → 下 `models/SenseVoiceSmall/model.pt`(936MB) + `snakers4_silero-vad` → 装 systemd → 起）。
- 基站定位重接：`REDEPLOY.md`（`build_china_cells.py <token>` → `apply_server_patch.py` → `apply_celldb_config.py`）。
- 外部 API 密钥：`gen_keys.py`（`--add`/`--show`），改动无需重启。

### 8.3 运维命令

```bash
systemctl {status|restart} xiaozhi
tail -f /tmp/xz_server.log
ss -ltnp | grep -E ':8000|:8003'   # 8000=WSS, 8003=OTA/HTTP/API
```

- 调试整合页：`http://114.66.31.212:8003/debug`（对话流 STT→LLM→TTS + 设备/唤醒/连接事件 + VAD 实时波形热调 + KWS 阈值）。
- 端口：8000 WSS 语音，8003 OTA/vision/mcp/调试/外部 REST。

### 8.4 已验证状态

- opus 栈修复：COM 48s 零断、WS 2+ 分钟、`gc.mem_free` ~870KB。
- 二次唤醒：连续 9 次全部响应。
- 服务端自检：FunASR/DeepSeek 初始化通过；外部 API 鉴权全用例通过（401/403/replay/200）；`deepseek-v4-flash` function call 正常。
- 定位：小区→坐标→城市→wttr.in 端到端通过（2026-06-25，模拟上报）；设备端 `device_cell_report.py` 推 `/usr` 并接进 `protocol.hello` 为**剩余一步**（需插能上网 SIM 注册）。

### 8.5 敏感信息说明

真实凭证（生产服务器口令、DeepSeek/火山/高德/OpenCelliD key、HMAC 私钥）部分内联在 `data/.config.yaml` 与 `DEPLOY.md`（⚠️ 泄露需轮换），部分仅存本地 redeploy 套件、不入库（见 `.gitignore`）。`EXTERNAL_API.md` 为脱敏归档版（IP/密钥用占位符）。
