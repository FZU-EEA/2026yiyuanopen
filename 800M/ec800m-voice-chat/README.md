# EC800M 语音对话系统

> ⚠️ **暂时遗弃（2026-06-25）** — 这条"小菲音色"自建后端线（FireRedASR + GPT-5.4 + Bert-VITS2 小菲音色 + 手写 usocket HTTPS）暂停维护。
> 当前在用的是接开源小智服务端的那条线，见 [`../code/xz/README.md`](../code/xz/README.md)（SenseVoice ASR / DeepSeek / EdgeTTS / WSS）。
> 本目录代码、固件、服务端配置原样保留，需要回滚或参考手写 HTTPS / 情感多音色方案时再启用。

基于 Quectel EC800M-CNLE + RTX 5090 服务器的自建语音对话系统，小智风格，**猫娘喵 prompt + 情感多音色 + 网络搜索**。

## 架构

```
EC800M-CNLE (4G + MIC + 喇叭)        按住 GPIO27 说话
        │ HTTPS (usocket+ussl 手写，绕开 QPY request 污染 bug)
        ▼
FRP 隧道 (https://www.u25204.nyat.app:33879)
        │
        ▼
RTX 5090 服务器 (systemd managed)
  ├── FireRedASR-LLM-L  (中文 ASR, CER 3.05%，+18× 软件增益补偿弱麦)
  ├── GPT-5.4           (cch.inmoe.org responses API, 流式 + web_search 工具)
  ├── Bert-VITS2 V1.0.1 (小菲音色，6 种情感参数，并行 per-sentence TTS)
  └── SQLite            (conversations.db 对话历史持久化)
        │
        ▼
106.126.2.127:8080 实时监控面板（延迟折线图 + MP3 回放）
```

## 组件

### 服务器端（`/home/eea/voice-chat-server/` 上 RTX 5090 服务器）

- `server.py` — FastAPI：`/chat`（HTTP）、`/stream/*`（实验流式）、`/status`（面板）、`/recordings/{id}.mp3`（回放）
- `server_ws.py` — WebSocket 实验版（已弃用，替代由 `/stream/*` 实现）
- **systemd**：`voice-chat.service` — 开机自启、挂掉 5s 自拉起

### 监控面板（`root@106.126.2.127`）

- `voice_monitor.py` — 单文件 python stdlib http.server，代理 voice server `/status` + `/recordings`
- **systemd**：`voice-monitor.service` 自启，监听 :8080
- 浏览器访问 `http://106.126.2.127:8080`：延迟趋势折线图、p50/p95 统计、对话 MP3 回放、情感 emoji

### 设备端（QuecPython on EC800M-CNLE，`/usr/`）

- `main.py` — 开机自启，`_thread` 保活 worker 调 `app_simple()`
- `ec800m_client.py` — 按住说话（hold-to-talk）:
  - GPIO27 **polling**（绕 ExtInt/audio 冲突）
  - 麦克风 `_rec.gain_set(4, 12)` 最大增益
  - HTTP 通信用**手写 `_https_post_raw`**（`usocket` + `ussl`，彻底绕开 QPY `request` 模块 SSL 上下文污染 bug）
  - `play_reply()` 播放中再按按键可**打断**（interrupt），直接接新问题
  - Watchdog：`_thread` 跑 upload，30s 没响应 `Power.powerRestart()` 自愈

### 硬件配置

- 按键：GPIO27（上拉，按下为低，polling 模式）
- PA 功放：GPIO33（高电平开）
- 音频通道：0（听筒 + MIC）
- 音量：7，麦增益：codec=4 / dsp=12 (max)

## 情感多音色映射（Bert-VITS2 参数）

LLM 回复开头打 `[tag]`，服务器解析后用不同参数合成（`noise_scale / noise_scale_w / length_scale / sdp_ratio`）：

| 情感 | 参数 | 听感 |
|------|------|------|
| `[neutral]` | 0.50 / 0.90 / 1.00 / 0.20 | 中性 |
| `[happy]`   | 0.60 / 0.95 / 0.90 / 0.30 | 快而俏皮 |
| `[angry]`   | 0.70 / 1.00 / 0.88 / 0.35 | 快而激昂 |
| `[sad]`     | 0.40 / 0.85 / 1.22 / 0.10 | 很慢 |
| `[cute]`    | 0.45 / 1.00 / 1.08 / 0.15 | 稍慢柔和 |
| `[serious]` | 0.32 / 0.80 / 0.96 / 0.40 | 稳定少波动 |

## 关键经验（踩过的坑）

1. **模型架构匹配**：Bert-VITS2 checkpoint 是 Stardust-minus tag 1.0.1，patch `models.py` 让 `emb_g` 总创建
2. **FP16 加载会 NaN** — 用 `.half().cuda()` 手动转
3. **FireRedASR 需 transformers ≥ 4.46, peft ≥ 0.13**
4. **EC800M 用户分区仅 589KB** — 每次上传前清 reply.mp3；TTS ≤ 32kHz 64kbps 保证 <500KB
5. **EC800M MP3 解码器不支持多段 MP3 拼接** — 服务端 per-sentence PCM 拼接 + 一次 MP3 encode
6. **开机自启 main.py 必须 `_thread` 保活**
7. **SakuraFrp 强制 HTTPS + 40s 空闲超时** — WS 需 keep-alive ping
8. **GPIO27 ExtInt 与 audio 硬件冲突** — audio 初始化后按键中断失效 → **polling** 代替
9. **QPY `request` 模块 HTTPS 后 SSL 上下文污染**（`InvalidSchema: No connection adapters`）— 用 `usocket + ussl` 手写 POST 根治
10. **QPY `ussl.read()` 遇连接关闭抛 OSError**（非返回空 bytes）— 包 `_safe_read` 吞异常
11. **麦克风灵敏度低** — `_rec.gain_set(4, 12)` + 服务端 ffmpeg `volume=18` 双重增益
12. **`httpx.AsyncClient` 新版本参数名** `proxy=` 非 `proxies=`
13. **systemd `StandardOutput=append:` 需要目录权限** — 用 `journal` 最稳
14. **LLM 回复过长导致 MP3 超分区** — system prompt 限制 80 字 + 服务端 500KB 保护截短

## 部署

### 服务器端（已 systemd 自启）

```bash
ssh -p 2424 eea@10.24.79.1
sudo systemctl status voice-chat   # 查看
sudo journalctl -u voice-chat -f   # 实时日志
sudo systemctl restart voice-chat  # 重启
```

### 监控面板（已 systemd 自启）

```bash
ssh root@106.126.2.127
systemctl status voice-monitor
# 浏览器: http://106.126.2.127:8080
```

### 设备端

- OTA 更新：板子 REPL 跑 `_ota()`，从 `https://.../ota/client.py` 拉最新
- 首次部署：QPYcom 或 `pyserial` REPL paste

## 版本

- 2026-04-19：**usocket 手写 HTTPS** 彻底修复 QPY SSL 污染 bug（`InvalidSchema`）
- 2026-04-19：打断播放、情感多音色、流式 TTS 并行、SQLite 持久化、MP3 回放、折线图
- 2026-04-19：systemd 自启 voice-chat + voice-monitor
- 2026-04-19：麦克风 18× 软增益补偿、猫娘喵 prompt + 网络搜索工具
- 2026-04-18：按键模式 + 本地 VAD（曾经的"稳定"版，后被 polling+hold-to-talk 替代）
- 2026-04-18：WebSocket 流式版（实验，多 MP3 拼接问题，弃用）
- 2026-04-17：Bert-VITS2 小菲音色集成
- 2026-04-16：首次端到端跑通

## 固件归档

`firmware/` 下两个固件 zip 见 [firmware/README.md](firmware/README.md)：
- `QPY_OCPU_V0004_EC800M_CNLF_FW.zip` — 官方稳定版（回滚用）
- `EC800MCNLER06A01M08_AI_OCPU_QPY_TEST04181526.zip` — 小智 AI 特供（含 KWS+VAD 硬件 API）
