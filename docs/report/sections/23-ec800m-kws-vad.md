# EC800M 唤醒/VAD 调音台 + 外部 LLM API

## 1. 概述

本子系统是「小远语音助手」（EC800M 4G 语音设备 + xiaozhi-esp32-server 小智服务端）在**服务器侧**的两组能力：

1. **调音台（Web 调试面）** —— 一组内嵌在服务端 HTTP 平面（8003 端口）上的单文件网页 + SSE 实时流 + 参数热更新接口，用于在线调三类关键声学/唤醒参数：
   - **VAD**（Silero 语音活动检测）的说话判定阈值 `threshold`、滞回下限 `threshold_low`、句末静音时长 `min_silence_duration_ms`；
   - **KWS**（片上 OVKWS 声学唤醒）阈值 `kws_threshold`（本机唤醒模式下=设备端 OVKWS 灵敏度）；
   - 并把设备唤醒/连接/断开、ASR 识别、LLM 思考→回答、TTS 全流程整合在一页 `/debug` 里实时可视化。

2. **外部 LLM 数据 API（v1）** —— 把设备语音链路上的两类文字数据（ASR 用户指令、LLM 思考+回答）做成**带 HMAC-SHA256 私钥鉴权**的 HTTP/SSE 接口，供外部系统拉取或实时订阅。

所属平面：均挂在服务端 `SimpleHttpServer`（aiohttp）监听的 `http_port=8003`（与 OTA、Vision、LLM trace 同端口）。角色定位是「运维/调试/数据出口」侧，不参与设备主对话链路，但通过**运行时打桩（monkey-patch/patch 脚本）**从 VAD provider、ASR base、LLM openai provider 三处抽取数据。

生产部署：服务器 `114.66.31.212`，Base URL `http://114.66.31.212:8003`，部署根 `/root/darken_neko/800m_service/xiaozhi-esp32-server/main/xiaozhi-server`，systemd 单元名 `xiaozhi`。

> 唤醒模式演进：早期为**片上 OVKWS**本地判「小远小远」才连服务器（此时 KWS 阈值即片上灵敏度，改后设备约 5s 拉取热生效）；后改为设备**常驻流式上传 + 服务器从 ASR 文本判「小远小远」**唤醒（KWS 调音台页面提示「片上 OVKWS 阈值已弃用」）。两套并存，KWS 阈值仅在本机唤醒模式有效。

## 2. 硬件与平台

| 项目 | 值 |
|------|----|
| 设备 SoC/模组 | 移远 EC800M（4G Cat.1，QuecPython；-LE 无 GNSS） |
| 音频编解码 | Opus（`opuslib_next`），16000 Hz，单声道，帧长 60/100ms |
| VAD 模型 | Silero VAD ONNX（`silero_vad.onnx`），`onnxruntime` CPU 推理，单线程（`inter/intra_op_num_threads=1`） |
| ASR | FunASR / SenseVoice（服务端语音转文字） |
| LLM | DeepSeek `deepseek-v4-flash`（OpenAI 兼容，1M 上下文，支持 function call；可选 `deepseek-v4-pro`） |
| 服务器 | `114.66.31.212`，root，Python venv `.venv/bin/python` |
| Web/HTTP | aiohttp，端口 `8003`（`server.http_port`，`ip=0.0.0.0`） |
| WebSocket 主链路 | `ws://<ip>:<port>/xiaozhi/v1/`（OTA 下发） |

VAD 推理张量约定（`silero.instrumented.py` / 生产 `silero.py`）：
- Opus 解码：`decode(opus_packet, 960)`，PCM 追加进 `client_audio_buffer`；
- 每帧取 `512*2` 字节（512 采样 int16）为一个 chunk；`int16 -> float32/32768.0`；
- 输入拼接：`_vad_context`(1×64) + 当前 chunk → `audio_input`；ONNX 输入 `{"input", "state"(2,1,128), "sr"=16000 int64}`；
- 输出 `speech_prob = out.item()`；`state` 回写 `_vad_state`；`_vad_context = audio_input[:, -64:]`。

## 3. 软件架构与关键模块

### 3.1 `server_src/vad_trace.py` — 进程内 VAD/KWS trace 总线（单例 `bus`）

`VADTraceBus`，进程级单例（模块底部 `bus = VADTraceBus()`），职责：

- **VAD 实例注册与参数热更新**：`register_vad(self)` 把活动的 `VADProvider` 单例挂到 `bus.vad`；`set_params(threshold, threshold_low, min_silence_duration_ms)` **直接改 provider 的实例属性**（`vad_threshold` / `vad_threshold_low` / `silence_threshold_ms`），对后续帧立即生效、无需重启。`_read()` 把当前属性读回为 `params` dict。
- **默认参数**：`threshold=0.5`、`threshold_low=0.3`、`min_silence_duration_ms=700`。
- **帧广播**：`record(ev)` 给每个订阅者 `asyncio.Queue`（`maxsize=4000`）用 `loop.call_soon_threadsafe(q.put_nowait, ev)` 跨线程投递（VAD 跑在工作线程、SSE 在事件循环）；死队列自动摘除。环形缓冲 `deque(maxlen=800)`。
- **KWS 段**（此为增强版，`vad_tuner/vad_trace.py` 旧版无此段）：`kws_threshold=0.6`，`set_kws_threshold(v)` 限定 `0.1<=v<=0.99` 并 `round(3)`；`record_wake(ev)` 广播到 `kws_subs`（`maxsize=1000`）；`kws_events = deque(maxlen=200)`。

### 3.2 `server_src/vad_tuner_handler.py` — 调音台 HTTP 处理器 + 三张单文件网页

`VADTunerHandler(config)`：

- 构造时**载入持久化 KWS 阈值**：读 `data/.kws_thr`，`bus.set_kws_threshold(...)`，避免服务端重启把设备阈值打回 0.6。
- `handle_params`（GET/POST）：GET 返回 `bus.params`；POST 取 `threshold/threshold_low/min_silence_duration_ms` 调 `bus.set_params` 并日志「VAD 参数热更新」。
- `handle_save`（POST）：把当前 3 个参数**正则写回** `data/.config.yaml` 的 `VAD.SileroVAD` 段（逐 key `re.sub(r"(?m)^(\s*)key:\s*.*$", ..., count=1)` 保留缩进），返回 `{ok, params, path}`。
- `handle_stream`（VAD 帧 SSE）：`text/event-stream`，先发一条 `event: params`，随后逐帧 `data: {json}`；15s 无事件发 `: ping` 心跳；`X-Accel-Buffering: no`（禁 nginx 缓冲）。
- KWS 段：`handle_kws_threshold`（GET/POST，POST 后写 `data/.kws_thr` 持久化）、`handle_kws_event`（POST，设备/内部上报片上唤醒 `{type:wake, idx, thr}`）、`handle_kws_stream`（KWS SSE，先发 `event: thr`）、`handle_kws_page`。
- 三张内嵌 HTML：
  - `HTML`（`/vad/legacy`）：**VAD 调音台旧版**，canvas 画 VAD 概率折线 + 滞回带 + 阈值虚线 + speaking 绿带 + 句末触发白竖线；三滑杆（threshold/low/min_silence）；「应用/恢复默认/写回配置」；复用 `/xiaozhi/llm/stream?kinds=query` 显示 ASR 文本；误触发统计（说话时长 <350ms 记 glitch）。
  - `KWS_HTML`（`/kws/legacy`）：**服务端唤醒监控**，展示唤醒次数/休眠忽略/重连次数 + 实时决策日志（wake / sleep_ignore / awake_process / conn / sleep）。页面注明设备改常驻流式上传、静默约 25s 自动回休眠、说「再见/不聊了」回休眠。
  - `DASH_HTML`（`/debug` 与 `/vad/tuner`、`/kws/tuner` 均指向它）：**调试总览整合页**。四路 SSE 并接：`/xiaozhi/llm/stream`（对话流 STT→思考→工具→TTS，`kinds=asr,query,reasoning,tool_call,final&replay=15`）、`/kws/stream`（设备/唤醒/连接事件）、`/vad/stream`（VAD 波形）、`/kws/threshold`（KWS 阈值 init/apply）。含 VAD 三滑杆写回 + KWS 阈值下发（「设备约 5s 后热生效」）。

### 3.3 `server_src/http_server.py` — 路由挂载（`SimpleHttpServer`）

aiohttp `web.Application`，`host=server.ip(0.0.0.0)`，`port=server.http_port(8003)`。除 OTA/Vision/LLM-trace 外，本子系统新增：

- **外部 API v1**（6 条 + OPTIONS）：`/xiaozhi/api/v1/{health,sessions,asr,llm,dialogue,stream}` → `llm_trace_handler` 的对应 handler。
- **调试总览**：`GET /debug` → `handle_dash`。
- **VAD 调音台**：`/vad/tuner`(→dash)、`/vad/legacy`、`/vad/stream`、`/vad/params`(GET/POST)、`/vad/save`(POST) + OPTIONS。
- **KWS 调音台**：`/kws/tuner`(→dash)、`/kws/legacy`、`/kws/stream`、`/kws/threshold`(GET/POST)、`/kws/event`(POST) + OPTIONS。

> 注意：`v1/*` 数据接口的实际实现落在 `core/api/llm_trace_handler.py`（`api_auth.py` + `llm_trace_handler.py`，本仓未收录源码，行为见 EXTERNAL_API.md）。本子系统收录的是路由挂载 + 打桩脚本 + 文档 + 客户端。

### 3.4 `vad_tuner/silero.instrumented.py` — VAD provider 打桩样本

对 `core/providers/vad/silero.py` 的**已打桩版本**（生产文件的镜像）。两处注入：
1. `__init__` 末尾 `frame_window_threshold=3` 之后：`from core.utils.vad_trace import bus; bus.register_vad(self)`（`try/except` 包裹）。
2. `is_vad()` 的双阈值判决 + `client_have_voice` 更新之后：**仅当有订阅者**（`if _vbus.subscribers:`）才计算并 `record` 一帧 `{type:frame, device, prob, rms, voice, speaking, silence_ms, stop}`。`rms` 为该 chunk 的 RMS（`sqrt(mean(x^2))`）。

双阈值+滞回核心逻辑（load-bearing）：
```
if speech_prob >= vad_threshold:      is_voice = True
elif speech_prob <= vad_threshold_low: is_voice = False
else:                                  is_voice = conn.last_is_voice   # 滞回：中间带延续上态
client_have_voice = client_voice_window.count(True) >= frame_window_threshold(=3)
# 句末：曾有声、本次无声、且距上次有声 >= silence_threshold_ms → client_voice_stop=True
```

### 3.5 `external_api/patch_*.py` — 幂等打桩脚本（数据抽取注入点）

统一模式：读源码 → 若 `sentinel` 在则跳过（幂等）→ 若 `anchor` 缺失则 `sys.exit(2)` 拒绝改 → 备份 `.bak`（首版）/`.bak2` → `replace(old,new,1)`。`XZ_ROOT` 环境变量指向 xiaozhi-server 目录。

| 脚本 | 改的文件 | 注入点/作用 |
|------|----------|-------------|
| `patch_external_api_routes.py` | `core/http_server.py` | 在 `/xiaozhi/llm/stream` 路由块后追加 `/xiaozhi/api/v1/*` 六条鉴权路由；sentinel `/xiaozhi/api/v1/asr` |
| `patch_asr_capture.py` | `core/providers/asr/base.py` | ASR 识别完成（`text_len>0`、`enqueue_asr_report` 后、`startToChat` 前）注入 `get_llm_trace_bus().register_session(...)` + `record("asr", session_id, content_for_length_check, speaker=...)` |
| `patch_reasoning_capture.py` | `core/providers/llm/openai/openai.py` | 在 `response()` 与 `response_with_functions()` 两条流里捕获 `delta.reasoning_content` → `record("reasoning", session_id, _rc)`；function_call 路径是实际用到的 |
| `patch_disable_thinking.py` | `core/providers/llm/openai/openai.py` | 给 `THINKING_DISABLED_DOMAINS` 加 `"deepseek.com": {"thinking": {"type": "disabled"}}`；备份 `.bak2` |

### 3.6 `vad_tuner/deploy_vad_tuner.py` — 一键部署（paramiko SSH/SFTP）

连 `114.66.31.212` root，SFTP 上传 `vad_trace.py`→`core/utils/`、`vad_tuner_handler.py`→`core/api/`；随后 5 处幂等 patch（silero `__init__` 注册、silero `is_vad` 打桩、http_server import/init/routes）；`py_compile` 校验 4 个文件；`systemctl restart xiaozhi && sleep 8 && systemctl is-active`；curl 验证 `/vad/params` 与 `/vad/tuner`；`journalctl` 抓启动 Traceback/ERROR。

### 3.7 `external_api/gen_keys.py` — API 密钥库工具

写 `data/.api_keys.json`（`chmod 0600`）。`key_id = "ext_"+token_hex(4)`（8 hex），`secret = token_hex(32)`（64 hex），`replay_window_seconds=300`。子命令 `--add <label>` 追加、`--show` 打印（含 secret）；默认创建一把（已存在则不覆盖，幂等）。路径可用 `XZ_API_KEYS` 覆盖。

### 3.8 客户端与自检脚本

- `client_example.py`（stdlib urllib）：`sign()` 实现签名，`call()` 走 header 模式，`stream()` 走 query 模式 SSE；`all` 一键跑 health/401 演示/sessions/asr/llm/dialogue。
- `client_example.js`（Node fetch+crypto，浏览器 EventSource+SubtleCrypto 草图）、`client_example.sh`（curl+openssl）。
- `ws_test_turn.py`：OTA POST → ws 连接（Bearer token）→ hello → `listen/detect{text}`，注入**一轮纯文本对话**验证 LLM+trace（DEVICE_ID `aa:bb:cc:dd:ee:01`）。
- `ws_test_audio.py`：`audio_to_data(WAV)` 重编码为 opus，manual 模式 `listen/start`→流式发帧（间隔 0.01s）→`listen/stop`，触发 SenseVoice 走**真实语音 ASR**（DEVICE_ID `aa:bb:cc:dd:ee:02`）。

## 4. 关键文件清单

| 路径 | 作用 |
|------|------|
| `800M/800M_service/server_src/vad_trace.py` | 进程内 VAD/KWS trace 总线单例 `bus`（部署到 `core/utils/vad_trace.py`） |
| `800M/800M_service/server_src/vad_tuner_handler.py` | 调音台 HTTP 处理器 + 三张单文件网页（部署到 `core/api/`） |
| `800M/800M_service/server_src/http_server.py` | 服务端路由挂载（v1 API / debug / vad / kws） |
| `800M/800M_service/vad_tuner/silero.instrumented.py` | 已打桩的 Silero VAD provider 样本 |
| `800M/800M_service/vad_tuner/vad_trace.py` | trace 总线早期版（无 KWS 段） |
| `800M/800M_service/vad_tuner/http_server.patched.py` | 已接线 VADTuner 的 http_server 样本 |
| `800M/800M_service/vad_tuner/deploy_vad_tuner.py` | paramiko 一键部署 + 打桩 + 重启 + 验证 |
| `800M/800M_service/external_api/patch_external_api_routes.py` | 注入 `/xiaozhi/api/v1/*` 路由 |
| `800M/800M_service/external_api/patch_asr_capture.py` | 注入 ASR 事件捕获 |
| `800M/800M_service/external_api/patch_reasoning_capture.py` | 注入 reasoning 事件捕获 |
| `800M/800M_service/external_api/patch_disable_thinking.py` | 关 DeepSeek V4 思考模式 |
| `800M/800M_service/external_api/gen_keys.py` | API 密钥库生成/管理 |
| `800M/800M_service/external_api/client_example.{py,js,sh}` | 三语言签名客户端参考 |
| `800M/800M_service/external_api/ws_test_turn.py` | 文本对话注入自检 |
| `800M/800M_service/external_api/ws_test_audio.py` | 语音 ASR 注入自检 |
| `800M/800M_service/external_api/API.md` / `EXTERNAL_API.md` | 外部 API 规范（后者为脱敏入库版） |

## 5. 协议与数据格式

### 5.1 外部 API 鉴权（HMAC-SHA256 私钥签名）

签名串（换行分隔）：
```
string_to_sign = "{timestamp}\n{method}\n{path}\n{body_sha256_hex}"
signature      = hex( HMAC_SHA256(secret, string_to_sign) )
```
- `timestamp`：unix 秒（整数）；`method`：大写；`path`：**不含 query**；
- `body_sha256_hex`：请求体 SHA-256 hex，GET 空体固定 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`；
- **query 参数不参与签名**。
- Header 模式：`X-Api-Key / X-Timestamp / X-Signature`；Query 模式（SSE/EventSource）：`?api_key=&ts=&sign=`。
- 校验：key 存在且 `enabled` → `|now - ts| <= replay_window_seconds(300)` → 常量时间比对。
- 错误码：401 缺凭证/时间戳非法/超窗；403 未知/禁用 key、签名不匹配；503 无密钥库。

### 5.2 接口清单

| 方法 | 路径 | 鉴权 | 说明 |
|------|------|------|------|
| GET | `/xiaozhi/api/v1/health` | 否 | `{ok, service, server_time, replay_window_seconds}` |
| GET | `/xiaozhi/api/v1/sessions` | 是 | 活跃会话 `{session_id, device_id, client_id, last_seen}` |
| GET | `/xiaozhi/api/v1/asr` | 是 | 用户指令；参数 `limit(100)/session/device/since`；item `{id,ts,session_id,device_id,text,speaker}` |
| GET | `/xiaozhi/api/v1/llm` | 是 | 思考+回答；`limit(200)/include`；`include=query,reasoning(=think),answer(=final),chunk,tool` |
| GET | `/xiaozhi/api/v1/dialogue` | 是 | 按 session 聚合，遇 `final` 收束一轮；`limit(500)` |
| GET | `/xiaozhi/api/v1/stream` | 是（query 模式） | SSE；`kinds/replay(50,上限500)`；`data: {json}\n\n`，15s `: ping` |

事件 kind：`asr`（SenseVoice 识别，纯文本，宜外部消费）/`query`（真正喂 LLM 的原文，可能是 `{"content","language","emotion"}` JSON 信封）/`reasoning`/`chunk`/`final`（带 `depth`）/`tool_call`（带 `tool_name/tool_arguments/tool_call_id`）。内存环形缓冲 **2000 条**，进程级，重启清空。

### 5.3 调音台 CLI/接口

- `GET/POST /vad/params`：body `{threshold, threshold_low, min_silence_duration_ms}`。
- `POST /vad/save`：写回 `data/.config.yaml`（`VAD.SileroVAD`）。
- `GET/POST /kws/threshold`：body `{threshold}`（0.1–0.99）；持久化 `data/.kws_thr`。
- `POST /kws/event`：`{idx}`（片上唤醒上报）。
- VAD 帧事件（SSE）：`{type:frame, device, prob, rms, voice, speaking, silence_ms, stop, t}`。
- KWS 事件（SSE）：`{type:wake, idx, thr, t}`；页面侧另消费 `{type:asr, decision, text}`、`{type:conn, event}`、`{type:sleep}`。

### 5.4 密钥库格式
```json
{ "replay_window_seconds": 300,
  "keys": [ { "key_id": "ext_xxxxxxxx", "secret": "<64hex>", "label": "default", "enabled": true } ] }
```
按文件 mtime 热加载，改动无需重启；禁用某把置 `enabled:false`。

## 6. 数据流与工作流程

VAD/调音台侧：设备 Opus 音频 → 服务端 `silero.is_vad()` 逐 512 采样 ONNX 推理 → 双阈值+滞回判 speaking → 打桩 `bus.record(frame)` → SSE `/vad/stream` → 网页 canvas。网页调滑杆 → `POST /vad/params` → `bus.set_params()` 改 provider 实例属性 → 即时生效；满意 → `POST /vad/save` 写 `.config.yaml`。

外部 API 侧：设备说话 → SenseVoice → `patch_asr_capture` 记 `asr` 事件；文本进 LLM → `query`；DeepSeek 流式 → `reasoning`/`chunk`/`final`/`tool_call` → 落 2000 条环形缓冲 → 外部客户端签名后 `GET /v1/*` 或订阅 `/v1/stream`。

```mermaid
flowchart LR
  dev["EC800M 设备<br/>(Opus 16k)"] -->|WS 音频| vad["silero.is_vad<br/>ONNX 双阈值+滞回"]
  vad -->|打桩 record frame| bus["VADTraceBus 单例"]
  bus -->|SSE /vad/stream| web["调音台网页<br/>/debug /vad/tuner"]
  web -->|POST /vad/params| hot["set_params 改实例属性<br/>即时生效"]
  web -->|POST /vad/save| yaml["data/.config.yaml"]
  dev -->|语音| asr["SenseVoice ASR"]
  asr -->|patch record asr| ltb["llm_trace_bus<br/>2000 环形缓冲"]
  asr -->|文本| llm["DeepSeek v4-flash"]
  llm -->|reasoning/final/tool| ltb
  ltb -->|HMAC 鉴权 GET/SSE| ext["外部系统<br/>/xiaozhi/api/v1/*"]
  web -->|POST /kws/threshold| kws["data/.kws_thr<br/>设备约 5s 拉取"]
```

## 7. 关键技术与攻坚

- **VAD 参数免重启热更新**：Silero provider 是进程内单例，`threshold/threshold_low/silence_threshold_ms` 是实例属性。方案是启动时 `bus.register_vad(self)` 拿到引用，`set_params` 直接写属性，对后续帧立即生效，避免每次调参重启 xiaozhi 服务、断掉设备连接。

- **跨线程帧广播**：VAD 推理在工作线程、SSE 在 asyncio 事件循环。用 `loop.call_soon_threadsafe(q.put_nowait, ev)` 投递；订阅队列 `maxsize=4000`，死队列在 `record` 时自动摘除，避免慢客户端阻塞或泄漏。

- **零开销打桩**：`is_vad` 里仅当 `_vbus.subscribers` 非空才计算 RMS 并 record，无人看调音台时几乎零成本；且全程 `try/except` 包裹，打桩异常绝不影响主对话链路。

- **KWS 阈值重启不回弹**：服务端重启会把设备阈值打回默认 0.6。解决：`POST /kws/threshold` 时写 `data/.kws_thr`，`VADTunerHandler.__init__` 启动时读回，保住上次设定值。

- **DeepSeek V4 思考导致语音卡顿/400 报错**：v4-flash/pro 默认开思考，语音场景延迟高、回答啰嗦，且多轮时会报「reasoning_content must be passed back」400。解决：`patch_disable_thinking.py` 给 `THINKING_DISABLED_DOMAINS` 加 `"deepseek.com": {"thinking":{"type":"disabled"}}`（复用 volces/bigmodel 同机制），发 `extra_body {"thinking":{"type":"disabled"}}`，回答更快更短；`reasoning` 因此当前为空。删该行 + 重启即可恢复思考捕获（捕获逻辑一直就位，v4-flash 思考模式实测通过）。

- **`query` vs `asr` 数据洁净度**：设备语音+FunASR 链路下 `query` 是带说话人/语言/情绪的 JSON 信封 `{"content","language","emotion"}`，不适合外部直接消费。规范明确：取干净用户指令用 `asr` 事件（纯文本）或 `/dialogue` 的 `asr` 字段。

- **幂等打桩防重复/防错位**：所有 patch 脚本先查 sentinel（已改则跳过）、再查 anchor（缺失则 `exit(2)` 拒绝），改前备份 `.bak`/`.bak2`，`replace(...,1)` 只改第一处；`py_compile` 事后校验，保证反复运行/升级安全。

- **唤醒模式从片上转服务端**：早期片上 OVKWS 本地判唤醒词才连服务器；后改设备常驻流式上传，由服务器从 ASR 文本判「小远小远」唤醒，静默约 25s 或说「再见/不聊了」回休眠。KWS 调音台随之标注「片上阈值已弃用/服务端唤醒模式下无效」。

## 8. 部署 / 运行 / 状态

- **服务**：`systemctl {status|restart} xiaozhi`；日志 `/tmp/xz_server.log`（部署脚本另用 `journalctl -u xiaozhi`）。
- **端口/入口**：`http://114.66.31.212:8003`；调试总览 `/debug`（≡ `/vad/tuner` ≡ `/kws/tuner`）；旧版 `/vad/legacy`、`/kws/legacy`。
- **一键部署**：`vad_tuner/deploy_vad_tuner.py`（SFTP 上传 + 5 处 patch + py_compile + restart + curl 验证）。
- **打桩落地**：`patch_external_api_routes.py`/`patch_asr_capture.py`/`patch_reasoning_capture.py`/`patch_disable_thinking.py`，均需 `XZ_ROOT=/root/darken_neko/800m_service/xiaozhi-esp32-server/main/xiaozhi-server`。
- **密钥**：在 xiaozhi-server 目录 `.venv/bin/python .../gen_keys.py [--add <label>|--show]`；库 `data/.api_keys.json`（600），改后 mtime 热加载无需重启。
- **改 IP/模型**：改 `data/.config.yaml`（`LLM.DeepSeekLLM.model_name`）后 `systemctl restart xiaozhi`。
- **自检**：`client_example.py all`（鉴权+数据）、`ws_test_turn.py`（注入文本一轮）、`ws_test_audio.py`（注入真实语音走 ASR）。
- **已验证结论**（EXTERNAL_API.md §7）：ASR(FunASR/SenseVoice)✅、LLM(DeepSeek)✅、`/health` 免鉴权 200✅、无凭证 401✅、错误 secret 403 signature mismatch✅、过期时间戳 401 replay window✅、合法签名 200✅、`/asr`/`/llm`/`/dialogue` 真实数据✅、模型 `deepseek-v4-flash` function call 无报错✅、`reasoning` 逻辑就位（当前按需关闭快速模式）✅。
- **备份约定**：每个被改文件旁留 `.bak`（首版 `.orig`/`.bak2`），可回滚。
