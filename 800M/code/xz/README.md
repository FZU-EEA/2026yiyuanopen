# EC800M Audio Core Board × xiaozhi 自建服务

云端语音助手 PoC：EC800M-CN-LE Audio Core Board → 自建 xiaozhi-esp32-server (121.205.88.239) → SenseVoice ASR / DeepSeek LLM / EdgeTTS / QWeather 工具调用。

---

## 目录

```
code/xz/
├── deploy/             — 设备 /usr 当前生效代码（推到 EC800M）
├── server_patches/     — 服务端补丁与诊断脚本
├── diagnostics/        — 调试期录音 / 测试音频
└── legacy_v1/          — 早期 V1 自建版（带 VAD hangover/post-TTS guard），保留参考
```

---

## 1. 设备侧 deploy/

7 个文件全部推到 `/usr/`，cold boot 后 `/usr/main.py` 自启。

| 文件 | 来源 | 作用 |
|---|---|---|
| `main.py` | 改写自 xiaozhiAI src/main.py | 去掉 6 LED / 3 按键 / Charge / USB 拔插逻辑；保留 chat 状态机；加 server_speaking 回声门控 (300ms post-TTS guard) |
| `utils.py` | xiaozhiAI src/utils.py | AudioManager 在 PA=33 + 不动 gain_set；KWS threshold 0.6 |
| `protocol.py` | xiaozhiAI src/protocol.py | WSS_HOST 改为 `ws://121.205.88.239:8000/xiaozhi/v1/` |
| `OTA_test.py` | xiaozhiAI src/OTA_test.py | URL 改为 `http://121.205.88.239:8003/xiaozhi/ota/` |
| `threading.py` `logging.py` `uuid.py` | xiaozhiAI 原版 | Lock/Event/Queue/Logger/UUID 工具，原样 |

### 推送

USB 接 EC800M，找 REPL COM 口（一般 `Quectel USB REPL Port`），在 `code/xz/` 目录跑：

```python
# 七个文件依次写入 /usr/，每个用 hex 分块 + tmp+rename 原子替换
# 见历史 push 命令，核心是 _f.write(ubinascii.unhexlify('<hex>'))
```

冷启验证：

```python
# 通过 REPL
print(open("/usr/boot.log").read())
# 期望最后看到 "kws started, application ready"
```

---

## 2. 服务端 server_patches/

服务运行在 `121.205.88.239`，systemd 守护 (`xiaozhi.service`)。

| 文件 | 作用 | 已应用 |
|---|---|---|
| `server_config.yaml` | 我们 push 进 `data/.config.yaml` 的 override（DeepSeek key / WSS / OTA URL / prompt / wakeup_words / weather plugin / delete_audio:false / log_level:DEBUG） | ✓ 已生效 |
| `patch_funlocal.py` | 修 `core/providers/asr/fun_local.py` 里 `text['content']` 误把 string 当 dict 索引的 bug（导致每次 ASR 静默返回空字符串） | ✓ 已 patch |
| `patch_get_weather_jwt.py` | 给 `plugins_func/functions/get_weather.py` 加 QWeather Ed25519 JWT 认证支持（原版只支持已弃用的 ?key=...） | ✓ 已 patch |
| `llm_trace.py` | 新文件 → `core/utils/llm_trace.py`，进程内 trace bus（环形 2000 条 + 异步广播） | ✓ 已部署 |
| `llm_trace_handler.py` | 新文件 → `core/api/llm_trace_handler.py`，aiohttp handler 暴露 history/sessions/stream 三个 GET 接口 | ✓ 已部署 |
| `patch_llm_trace.py` | 幂等 patcher：给 `core/connection.py:chat()` 加 5 处插桩（query/chunk/tool_call/final + import），给 `core/http_server.py` 注册路由 | ✓ 已应用 |
| `test_sensevoice.py` | 直连 SenseVoice 测试脚本，用来定位"模型权重缺失"那个 root cause | 诊断用 |
| `test_qweather_jwt.py` | 调通 QWeather JWT 端点用的最小测试 | 诊断用 |

### LLM Trace API 接口文档

三个 HTTP 端点暴露在 **端口 8003**，无鉴权，CORS 全放通。数据来源：`core/utils/llm_trace.py` 进程内环形缓冲区（容量 2000 条），插桩点位于 `core/connection.py` 的 `chat()` 方法。

---

#### 事件模型 (Event)

每条事件是 JSON object，公共字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string(hex) | 事件唯一 ID（uuid4） |
| `ts` | float | Unix 时间戳（秒） |
| `kind` | string | 事件类型：`query` / `chunk` / `tool_call` / `final` |
| `session_id` | string | WebSocket 会话 ID |
| `device_id` | string | 设备 MAC（如 `12:f3:4b:7f:26:73`） |
| `content` | string | 事件正文 |

各 kind 的额外字段：

| kind | 额外字段 | 触发时机 |
|---|---|---|
| `query` | — | ASR 识别出用户语音 → 送入 LLM 时（仅在 depth==0 的首轮对话记录） |
| `chunk` | — | LLM 流式输出的每个 `content` 增量片段（随 TTS 入队同步记录） |
| `tool_call` | `tool_name`, `tool_arguments`, `tool_call_id` | LLM 返回 `tool_calls` 时，每个 tool 一条 |
| `final` | `depth` (int) | assistant 完整回复文本拼接完成后（深度 0=首轮，≥1=递归调用后） |

---

#### GET /xiaozhi/llm/sessions

返回当前 trace bus 已知的全部活跃 session 列表，按 `last_seen` 降序。

**请求**: 无 query 参数

**响应** `200`:
```json
{
  "sessions": [
    {
      "session_id": "abc123",
      "device_id": "12:f3:4b:7f:26:73",
      "client_id": "f47ac10b-...",
      "last_seen": 1716000000.123
    }
  ],
  "count": 1
}
```

**注意**: session 通过 `register_session()` 注册（在 depth==0 的 query 事件时触发）。仅在 trace bus 生命周期内有效，服务重启后清空。

---

#### GET /xiaozhi/llm/history

分页查询历史事件，支持多维度过滤。

**Query 参数**:

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `limit` | int | 100 | 返回条数上限 (1–2000) |
| `session` | string | — | 按 session_id 过滤 |
| `device` | string | — | 按 device_id 过滤 |
| `kinds` | string | — | 按事件类型过滤，逗号分隔，如 `query,chunk,tool_call,final` |
| `since` | float | — | Unix 时间戳，只返回此时间之后的事件 |

**响应** `200`:
```json
{
  "items": [
    {
      "id": "a1b2c3...",
      "ts": 1716000000.456,
      "kind": "query",
      "session_id": "abc123",
      "device_id": "12:f3:4b:7f:26:73",
      "content": "今天天气怎么样"
    },
    {
      "id": "d4e5f6...",
      "ts": 1716000001.789,
      "kind": "final",
      "session_id": "abc123",
      "device_id": "12:f3:4b:7f:26:73",
      "content": "今天多云转晴，气温25到32度...",
      "depth": 0
    }
  ],
  "count": 2
}
```

**典型用例**:
```bash
# 最近 20 条用户问题 & 最终回答
curl --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/history?kinds=query,final&limit=20"

# 某设备今天的全部事件
curl --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/history?device=12:f3:4b:7f:26:73&limit=200"

# 查看所有工具调用
curl --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/history?kinds=tool_call&limit=50"

# 时间窗口过滤（只查 2026-05-18T12:00 之后）
curl --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/history?since=1767532800&limit=100"
```

---

#### GET /xiaozhi/llm/stream

Server-Sent Events (SSE) 实时流。连接建立后先回放历史事件，再推送新事件，15 秒无数据发心跳 ping。

**Query 参数**:

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `replay` | int | 50 | 连接建立后回放的历史条数 (0–500) |
| `session` | string | — | 只推送匹配 session_id 的事件 |
| `device` | string | — | 只推送匹配 device_id 的事件 |
| `kinds` | string | — | 只推送匹配的事件类型，逗号分隔 |

**响应** `200` (SSE):
```
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: keep-alive
X-Accel-Buffering: no

data: {"id":"...","ts":...,"kind":"query","session_id":"...","device_id":"...","content":"..."}

: ping

data: {"id":"...","ts":...,"kind":"final","session_id":"...","device_id":"...","content":"...","depth":0}
```

**行为说明**:
- 连接建立 → 先发 `replay` 条历史事件（批量），再进入实时推送
- 每 15 秒无新事件 → 发 `: ping` 心跳保持连接
- 连接断开或服务重启 → 客户端需重连
- 支持 `--noproxy '*'` 避免本地代理干扰

**典型用例**:
```bash
# 实时监听所有事件（先回放最近 50 条）
curl -N --noproxy '*' http://121.205.88.239:8003/xiaozhi/llm/stream

# 实时监听某设备，只看 query+final，不回放历史
curl -N --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/stream?device=12:f3:4b:7f:26:73&kinds=query,final&replay=0"

# 前端 EventSource 接入
```

```javascript
// 浏览器 JavaScript
const es = new EventSource("http://121.205.88.239:8003/xiaozhi/llm/stream?replay=10");
es.onmessage = (e) => {
  const ev = JSON.parse(e.data);
  console.log(`[${ev.kind}] ${ev.content}`);
};
```

**Python 客户端示例**:
```python
import requests, json

# history
r = requests.get("http://121.205.88.239:8003/xiaozhi/llm/history",
                 params={"kinds": "query,final", "limit": 10})
for item in r.json()["items"]:
    print(f"[{item['kind']}] {item['content'][:80]}")

# stream
r = requests.get("http://121.205.88.239:8003/xiaozhi/llm/stream",
                 params={"replay": 0}, stream=True)
for line in r.iter_lines():
    if line.startswith(b"data: "):
        ev = json.loads(line[6:])
        print(f"[{ev['kind']}] {ev['content'][:80]}")
```

---

#### 架构说明

```
connection.py:chat()
  ├─ bus.register_session()           # depth==0 时
  ├─ bus.record("query", ...)         # ASR 文本送入 LLM
  ├─ bus.record("chunk", ...)         # 每个 stream delta
  ├─ bus.record("tool_call", ...)     # LLM 函数调用
  └─ bus.record("final", ..., depth)  # 完整回复

llm_trace.py  LLMTraceBus (singleton, thread-safe)
  ├─ deque(maxlen=2000)              # 环形历史
  ├─ sessions: dict                   # session 元信息
  └─ subscribers: List[(loop, Queue)] # SSE 广播

llm_trace_handler.py  (aiohttp routes)
  ├─ GET /xiaozhi/llm/history
  ├─ GET /xiaozhi/llm/sessions
  └─ GET /xiaozhi/llm/stream (SSE)
```

源文件已备份在远端：`core/connection.py.bak`、`core/http_server.py.bak`。`patch_llm_trace.py` 可重跑（sentinel 检测，幂等）。

### 服务侧关键路径

```
/opt/xiaozhi/xiaozhi-esp32-server/main/xiaozhi-server/
├── app.py
├── config.yaml                # 默认配置（不动）
├── data/.config.yaml          # 我们的 override
├── models/SenseVoiceSmall/    # ASR 模型（含 936MB model.pt — 必须在！）
├── plugins_func/functions/    # 工具调用插件（get_weather / handle_exit_intent / 等）
└── core/providers/asr/fun_local.py  # 已 patched

/opt/xiaozhi/keys/qweather_ed25519.pem  # QWeather JWT 私钥（600 权限）
/etc/systemd/system/xiaozhi.service     # systemd 单元
/tmp/xz_server.log                      # 运行日志
```

### 关键凭据

- **DeepSeek**：`sk-aef54638672b4ce89ca156d702f3cf42` (在 data/.config.yaml LLM.DeepSeekLLM.api_key)
- **QWeather** 项目：`3NKPD4FM3X` / 凭据：`CDWGVEV2KV` / Host：`n65hv6un4k.re.qweatherapi.com`
- **设备 Device-Id**：`12:f3:4b:7f:26:73` (IMEI 865261083108979 派生)
- **SSH key auth**：本机私钥 `C:\Users\Neko\.ssh\xz_server_ed25519`，公钥已加进 server `/root/.ssh/authorized_keys`

### 服务管理

```bash
ssh root@121.205.88.239                              # 免密
systemctl status xiaozhi
systemctl restart xiaozhi
tail -f /tmp/xz_server.log
ss -tlnp | grep -E ':8000|:8003'                     # 8000=WSS, 8003=OTA HTTP
```

---

## 3. 当前运行链路

```
┌──────────────────────┐   wake "小远小远"   ┌─────────────────────┐
│ EC800M Audio Core    │ ───────────────►  │ 121.205.88.239      │
│ Board (BETA0927)     │   ws://....8000   │                     │
│                      │                   │ ┌─ SenseVoice ASR   │
│ /usr/main.py         │ ◄── Opus stream ── │ ├─ DeepSeek LLM    │
│ (deploy/)            │                   │ ├─ EdgeTTS          │
└──────────────────────┘                   │ └─ QWeather plugin  │
                                            │   (JWT auth)        │
                                            └─────────────────────┘
```

工作行为：
1. 静默：设备 KWS 持续监听 "小远小远"
2. 唤醒：连 WSS → 服务端 LLM 播报问候 (TTS)
3. 对话：用户说话 → ASR → DeepSeek → 工具调用（天气等）→ TTS 播放
4. 结束：用户说"再见/取消监听" → LLM 调 `handle_exit_intent` → server 关连接 → 设备回 KWS 待命

---

## 4. 关键修复历程（已解决）

| 症状 | 根因 | 解 |
|---|---|---|
| 设备没数据 | 广电流量卡 IMSI 46015，硬件 EC800M-CN-LE 不支持 B28 (700 MHz)，与 CMCC 共享网络白名单不在 | 换中国移动卡 |
| WSS 连通但 LLM 不答 | server fun_local.py 把 string 当 dict 索引，ASR 静默吞异常返回空 | sed patch text['content']→text |
| ASR 全是韩文+英文+中文乱码 | `models/SenseVoiceSmall/model.pt` 权重 936MB **缺失**（modelscope 自动下载没拿到） | curl 从 modelscope 拉回 |
| 设备 mic 增益过低 / 录到的不是用户声 | Audio Core Board mic+spk < 5cm，duplex codec 自启 AEC 把人声当回声压掉 | BETA0927 + xiaozhiAI 原版 utils 含 `gain_set(3,9)`（BETA0820 上会静音，BETA0927 上有效） |
| AI 自激打断自己 | TTS 输出回环到 mic，VAD 触发 abort | main.py 加 `__server_speaking_until` 时间戳门控，TTS 期间 + 300ms post-guard 不发 abort |
| 二次唤醒不稳 | xiaozhiAI 原版 stop_kws 注释掉了 OVKWS 引擎停止；codec 不干净复位 | main.py stop_kws 也调 audio_manager.stop_kws()；KWS 阈值 0.7→0.6 |
| QWeather 默认 API key 401 | 仓库内置示范 key 已失效 | 申请自己的 QWeather 项目 + JWT 认证 patch |

---

## 5. legacy_v1/ — 弃用的早期方案

更早一版自建 server 路径，主要不同：
- 自加了 VAD hangover (800ms) 和 manual listen mode
- POST_TTS_GUARD_MS 自调 1500ms / 300ms / 等
- 自实现 idle timeout

后来发现"完全复刻 xiaozhiAI 原版" + 修服务端 bug 即可，不用这一坨自加逻辑。保留以备出现新 bug 需要参考时翻看。

---

## 6. 下次开机/换设备的部署步骤

1. 设备：刷 BETA0927 → push `deploy/` 7 个文件到 `/usr/` → cold boot 见 boot.log "kws started"
2. 服务器：systemd 已守，开机自起。如换服务器：`apt install python3.10-venv ffmpeg git` → clone xinnan-tech/xiaozhi-esp32-server → 应用 `server_patches/` 三个 patch + `server_config.yaml` 改名 `data/.config.yaml` → 下载 `models/SenseVoiceSmall/model.pt` (936MB from modelscope) → 启
3. 测试：拨"小远小远" + "今天天气怎么样" + "再见"
