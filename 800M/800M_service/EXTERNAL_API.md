# 小远语音助手 — 外部数据 API 规范（LLM 对话接口）

> 脱敏说明：本文为入库归档版。服务器地址用 `<SERVER_IP>` 占位、部署路径用 `<deploy-root>/` 占位；
> API 私钥（`key_id`/`secret`）一律为占位符（`ext_xxxxxxxx` / `<hex secret>`），真实凭证仅存本地、不入库。

把设备语音链路上的两类文字数据，做成**带私钥鉴权**的 HTTP 接口，供外部系统拉取：

1. **ASR 语音转文字**（用户指令）—— 用户对着设备说的话被 SenseVoice 识别出的文本。
2. **LLM 思考与回答**（模型回应）—— DeepSeek 收到的 query、思考过程（reasoning）、以及最终回答。

- **服务器**：`<SERVER_IP>`
- **Base URL**：`http://<SERVER_IP>:8003`
- **部署位置**：`<deploy-root>/`（生产路径见本地部署套件，不入库）
  - 接口代码：`xiaozhi-esp32-server/main/xiaozhi-server/core/api/`（`api_auth.py` + `llm_trace_handler.py`）
  - 运维脚本/文档/密钥工具：`external_api/`
  - 密钥库：`xiaozhi-esp32-server/main/xiaozhi-server/data/.api_keys.json`（权限 600）

> 所有**数据接口都需要鉴权**。只有 `GET /xiaozhi/api/v1/health` 与各路径的 `OPTIONS`（CORS 预检）免鉴权。

---

## 1. 数据模型（事件 kind）

服务端在内存里维护一个最近 **2000 条**事件的环形缓冲（进程级，重启清空），按时间顺序记录：

| kind        | 含义                              | 产生位置                          |
|-------------|-----------------------------------|-----------------------------------|
| `asr`       | 语音转文字（用户指令）            | SenseVoice 识别完成（设备音频路径）|
| `query`     | 真正送入 LLM 的文本（ASR 之后）   | LLM 调用入口                      |
| `reasoning` | LLM 思考过程                      | LLM 流式 `reasoning_content`      |
| `chunk`     | LLM 回答的一个流式片段            | LLM 流式输出                      |
| `final`     | 一轮完整的 LLM 回答               | 一轮回答组装完成                  |
| `tool_call` | LLM 请求调用的函数/工具           | function-call 流                  |

**事件公共字段**：

```json
{
  "id": "d1481029069b41b7bcf707e587df1f98",
  "ts": 1780572930.084,          // unix 浮点秒
  "kind": "asr",
  "session_id": "025d5552-...",  // 一次设备连接
  "device_id": "aa:bb:cc:dd:ee:02",
  "content": "……识别/回答文本……",
  // tool_call 额外带 tool_name / tool_arguments / tool_call_id
  // asr 额外带 speaker
  // final 额外带 depth
}
```

> **关于「思考」**：线上 LLM 为 `deepseek-v4-flash`（OpenAI 兼容，1M 上下文，支持 function call，key/base_url 不变）。
> V4 默认开思考；为保证语音低延迟、回答简洁，已在 provider 的 `THINKING_DISABLED_DOMAINS` 给 `deepseek.com` 关掉思考
> （`extra_body {"thinking":{"type":"disabled"}}`），故 `reasoning` 当前为空、回答更短更快。
> **想恢复思考数据**：把 `core/providers/llm/openai/openai.py` 里 `THINKING_DISABLED_DOMAINS` 的 `"deepseek.com"` 一行删掉并 `systemctl restart xiaozhi`，
> `reasoning` 事件立即恢复（捕获逻辑一直就位，已用 v4-flash 思考模式实测通过）。
>
> **取「干净的用户指令文本」请用 `/asr` 或 `/dialogue` 的 `asr` 字段**。`query` 事件在「设备语音 + FunASR」链路下是带说话人/语言/情绪的 JSON 信封
> （形如 `{"content":"…","language":"zh","emotion":"🙂"}`），那是真正喂给 LLM 的原文；而 `asr` 事件存的是纯文本，更适合外部消费。

---

## 2. 鉴权（HMAC-SHA256 私钥签名）

每个授权方持有一对 `(key_id, secret)`。`secret` 即「私钥」，**只用于本地签名，绝不随请求传输**。

### 2.1 签名算法

```
string_to_sign = "{timestamp}\n{method}\n{path}\n{body_sha256_hex}"
signature      = hex( HMAC_SHA256( secret, string_to_sign ) )
```

- `timestamp`：当前 **unix 秒**（整数）。
- `method`：HTTP 方法大写，如 `GET`。
- `path`：**不含 query** 的路径，如 `/xiaozhi/api/v1/llm`。
- `body_sha256_hex`：请求体字节的 SHA-256 十六进制。GET（空体）固定为
  `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- **query 参数不参与签名**（只是过滤条件，不影响授权范围）。

### 2.2 传输方式

**Header 模式**（GET/POST 通用，推荐）：

```
X-Api-Key:   <key_id>
X-Timestamp: <unix 秒>
X-Signature: <hex 签名>
```

**Query 模式**（用于浏览器 EventSource/SSE，无法自定义 header）：

```
?api_key=<key_id>&ts=<unix 秒>&sign=<hex 签名>
```

### 2.3 服务端校验

1. `key_id` 存在且 `enabled`；
2. `|服务器时间 - timestamp| <= replay_window_seconds`（默认 **300s**，防重放）；
3. 重算签名并做常量时间比较。

### 2.4 鉴权错误

| HTTP | error                                   | 原因                         |
|------|-----------------------------------------|------------------------------|
| 401  | `missing auth credentials ...`          | 缺 key/timestamp/signature   |
| 401  | `invalid timestamp`                     | 时间戳非法                   |
| 401  | `timestamp outside replay window (...)` | 时间戳超出 ±300s             |
| 403  | `unknown or disabled api key`           | key_id 不存在/被禁用         |
| 403  | `signature mismatch`                    | 签名不匹配（secret 错/被篡改）|
| 503  | `no api keys configured on server`      | 服务端无密钥库               |

> 客户端与服务器**时钟需大致同步**。可先调 `/health` 拿 `server_time` 校准本地偏差。

---

## 3. 接口清单

| 方法 | 路径                          | 鉴权 | 说明                          |
|------|-------------------------------|------|-------------------------------|
| GET  | `/xiaozhi/api/v1/health`      | 否   | 健康检查 + 服务器时间         |
| GET  | `/xiaozhi/api/v1/sessions`    | 是   | 活跃会话列表                  |
| GET  | `/xiaozhi/api/v1/asr`         | 是   | 用户指令（语音转文字）        |
| GET  | `/xiaozhi/api/v1/llm`         | 是   | LLM 思考 + 回答               |
| GET  | `/xiaozhi/api/v1/dialogue`    | 是   | 按轮次聚合的对话视图          |
| GET  | `/xiaozhi/api/v1/stream`      | 是   | SSE 实时推送（query 模式鉴权）|

通用过滤参数：`session`（按会话）、`device`（按设备 MAC）、`since`（unix 秒，只取之后的）、`limit`。

### 3.1 `GET /health`（免鉴权）

```json
{ "ok": true, "service": "xiaozhi-external-api",
  "server_time": 1780572782, "replay_window_seconds": 300 }
```

### 3.2 `GET /asr` — 用户指令

参数：`limit`(默认100)、`session`、`device`、`since`。

```json
{ "items": [
    { "id": "...", "ts": 1780572930.084,
      "session_id": "025d5552-...", "device_id": "aa:bb:cc:dd:ee:02",
      "text": "不好意思，我现在有事情要忙……拜拜。", "speaker": "" }
  ], "count": 1 }
```

### 3.3 `GET /llm` — 思考 + 回答

参数：`limit`(默认200)、`session`、`device`、`since`、`include`。
`include` 取值（逗号分隔，默认 `query,reasoning,answer`）：
`query` / `reasoning`(=`think`) / `answer`(=`final`) / `chunk` / `tool`(=`tool_call`)。

```json
{ "items": [
    { "kind": "query",  "content": "用十个字介绍你自己", "session_id": "1f33ff74-...", "ts": 1780572750.57 },
    { "kind": "final",  "content": "我是小远，你的贴心语音助手！😊", "depth": 0, "ts": 1780572751.65 }
  ], "count": 2, "kinds": ["query","reasoning","final"] }
```

### 3.4 `GET /dialogue` — 对话轮次

参数：`limit`(默认500)、`session`、`device`、`since`。
按 `session` 聚合，每遇到一条 `final` 收束为一轮：

```json
{ "sessions": [
    { "session_id": "1f33ff74-...", "device_id": "aa:bb:cc:dd:ee:01",
      "turns": [
        { "asr": "", "query": "用十个字介绍你自己", "reasoning": "",
          "answer": "我是小远，你的贴心语音助手！😊", "tools": [], "ts": 1780572750.57 }
      ] }
  ], "count": 1 }
```

### 3.5 `GET /sessions` — 活跃会话

```json
{ "sessions": [ { "session_id": "...", "device_id": "...", "client_id": "...", "last_seen": 1780572930.0 } ],
  "count": 1 }
```

### 3.6 `GET /stream` — SSE 实时

参数：`session`、`device`、`kinds`(逗号分隔，如 `asr,final`)、`replay`(回放最近 N 条，默认50，上限500)。
鉴权用 **query 模式**（`api_key/ts/sign`，签名 path 用 `/xiaozhi/api/v1/stream`）。
每条事件一行 `data: {json}\n\n`，15s 无事件发 `: ping` 心跳。

---

## 4. 密钥管理

在 `xiaozhi-server` 目录下运行（密钥库 `data/.api_keys.json`，权限 600）：

```bash
PY=.venv/bin/python
$PY ../../../external_api/gen_keys.py            # 首次创建一把默认密钥（已存在则不动）
$PY ../../../external_api/gen_keys.py --add 对接方A   # 追加一把
$PY ../../../external_api/gen_keys.py --show     # 查看现有密钥（含 secret）
```

密钥库格式：

```json
{ "replay_window_seconds": 300,
  "keys": [ { "key_id": "ext_xxxxxxxx", "secret": "<64位hex>", "label": "default", "enabled": true } ] }
```

改动后**无需重启**（按文件 mtime 自动热加载）。禁用某把：把 `enabled` 置 `false`。

---

## 5. 调用示例

### 5.1 curl（Header 模式）

```bash
BASE=http://<SERVER_IP>:8003
KEY=ext_xxxxxxxx
SECRET=<hex secret>
PATH_=/xiaozhi/api/v1/llm
TS=$(date +%s)
EMPTY=e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
SIG=$(printf '%s\nGET\n%s\n%s' "$TS" "$PATH_" "$EMPTY" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $2}')
curl -s "$BASE$PATH_?limit=20&include=query,reasoning,answer" \
  -H "X-Api-Key: $KEY" -H "X-Timestamp: $TS" -H "X-Signature: $SIG"
```

### 5.2 Python

见 `external_api/client_example.py`：

```bash
XZ_API_BASE=http://<SERVER_IP>:8003 \
XZ_API_KEY=ext_xxxxxxxx \
XZ_API_SECRET=<hex> \
  python client_example.py all        # health / 401 演示 / sessions / asr / llm / dialogue
python client_example.py stream       # SSE 实时
```

### 5.3 JavaScript（Node / 浏览器）

见 `external_api/client_example.js`（Node：fetch + crypto；浏览器 SSE：EventSource + query 模式）。

---

## 6. 运维

- **服务**：`systemctl {status|restart} xiaozhi`，日志 `/tmp/xz_server.log`。
- **改 IP/模型**：改 `data/.config.yaml` 后 `systemctl restart xiaozhi`。
- **LLM 模型**：`deepseek-v4-flash`（`data/.config.yaml` 的 `LLM.DeepSeekLLM.model_name`；可选 `deepseek-v4-pro`）。
- **思考开关**：当前走非思考(快速)模式。开思考 → 删 `openai.py` 中 `THINKING_DISABLED_DOMAINS` 的 `deepseek.com` 行后重启。
- **接口代码备份**：每个被改的文件旁有 `.bak`（首版有 `.orig`）。
- **自检**：`external_api/client_example.py`（鉴权+数据）、`ws_test_turn.py`（注入一轮文本对话）、`ws_test_audio.py`（注入一段真实语音走 ASR）。

---

## 7. 已验证（部署自检结论）

| 项目 | 结果 |
|------|------|
| ASR 服务 (FunASR/SenseVoice) | ✅ 初始化成功，真实语音识别通过 |
| LLM 服务 (DeepSeek) | ✅ 初始化成功，真实问答通过 |
| `/health` 免鉴权 | ✅ 200 |
| 无凭证访问数据接口 | ✅ 401 拒绝 |
| 错误 secret | ✅ 403 signature mismatch |
| 过期时间戳 | ✅ 401 replay window |
| 合法签名 | ✅ 200 |
| `/asr` 真实语音转文字 | ✅ 返回 SenseVoice 识别文本 |
| `/llm` 真实 query+回答 | ✅ 返回 DeepSeek 真实回答 |
| `/dialogue` 轮次聚合 | ✅ 正确分轮 |
| LLM 模型 | ✅ `deepseek-v4-flash`（function call 正常，无报错） |
| `reasoning` 思考 | ✅ 逻辑就位且 v4-flash 思考模式实测捕获；当前按需关闭(快速模式) |
