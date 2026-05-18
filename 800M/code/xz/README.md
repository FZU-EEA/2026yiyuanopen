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

### LLM trace HTTP 接口（端口 8003，无鉴权）

| 路径 | 方法 | 说明 |
|---|---|---|
| `/xiaozhi/llm/sessions` | GET | 最近活跃 session 列表（session_id / device_id / client_id / last_seen） |
| `/xiaozhi/llm/history` | GET | 历史事件 JSON；query 参数：`limit`(≤2000) `session` `device` `kinds`(逗号分隔) `since`(unix秒) |
| `/xiaozhi/llm/stream` | GET (SSE) | 实时事件流，先回放 `replay=N` 条（默认 50），之后 15s 心跳 |

事件 `kind`：`query`（ASR 用户输入）/ `chunk`（LLM 流式输出片段）/ `tool_call`（函数调用，含 `tool_name` / `tool_arguments`）/ `final`（assistant 完整回复，含 `depth`）。每条事件字段：`id` `ts` `kind` `session_id` `device_id` `content` + kind 扩展字段。

用例：
```bash
curl --noproxy '*' http://121.205.88.239:8003/xiaozhi/llm/sessions
curl --noproxy '*' "http://121.205.88.239:8003/xiaozhi/llm/history?kinds=query,final&limit=20"
curl -N --noproxy '*' http://121.205.88.239:8003/xiaozhi/llm/stream
```

源文件已备份在远端：`core/connection.py.bak`、`core/http_server.py.bak`。patcher 可重跑（sentinel 检测）。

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
