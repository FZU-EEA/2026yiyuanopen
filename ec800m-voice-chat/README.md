# EC800M 语音对话系统

基于 Quectel EC800M-CNLE 模块 + RTX 5090 服务器的自建语音对话系统，小智风格。

## 架构

```
EC800M-CNLE (4G + MIC + 喇叭)
        │ HTTPS / WSS
        ▼
FRP 隧道 (https://www.u25204.nyat.app:33879)
        │
        ▼
RTX 5090 服务器 (Xeon Silver 4210R, 251GB RAM)
  ├── FireRedASR-LLM-L  (中文 ASR, CER 3.05%)
  ├── GPT-5.4           (via cch.inmoe.org responses API)
  └── Bert-VITS2 V1.0.1 (小菲音色克隆)
```

## 组件

### 服务器端

- `server.py` — FastAPI HTTP `/chat` 端点（按键模式，稳定）
- `server_ws.py` — WebSocket `/ws` 端点（连续监听模式，含 webrtcvad；当前有稳定性问题）

### 设备端 (QuecPython on EC800M-CNLE)

- `main.py` — 开机自启入口，使用 `_thread` 派生 worker 线程保持引用常驻
- `ec800m_client.py` — 按键模式客户端：GPIO27 按键 + 本地简易 VAD（AMR 大小法）
- `ec800m_ws_client.py` — WebSocket 客户端（连续监听）
- `_main.py` — 开发用备用入口

### 硬件配置

- 按键：GPIO27（上拉，按下为低）
- PA 功放：GPIO33（高电平开）
- 音频通道：0（听筒，接到 PA 后驱动喇叭）
- 音量：7（0-11）

## 关键经验

1. **模型架构匹配**：checkpoint 是 Stardust-minus/Bert-VITS2 tag 1.0.1，必须 patch `models.py` 让 `emb_g` 总是创建（不论 n_speakers）
2. **音频 API 只能 FP32 → 用 `.half().cuda()` 手动转 FP16**（FP16 加载会 NaN）
3. **FireRedASR 需要 transformers ≥ 4.46, peft ≥ 0.13**（旧版 LoRA 行为不匹配，导致输出乱码）
4. **EC800M 用户分区只有 589KB** — 小心 reply.mp3 累积爆磁盘
5. **EC800M MP3 解码器不支持多段 MP3 拼接** — 服务器必须生成单个完整 MP3
6. **开机自启 main.py 必须用 `_thread` 保活**，否则 main 返回后全局被 GC
7. **SakuraFrp 强制 HTTPS**，且 ~40s 空闲超时（WS 需要 keep-alive ping）
8. **GPIO27 ExtInt 与 audio 硬件冲突** — audio 初始化后按键中断失效，用**轮询**代替

## 部署

### 服务器端

```bash
ssh -p 2424 eea@10.24.79.1  # 构建服务器
cd ~/voice-chat-server
CUDA_VISIBLE_DEVICES=0 python3 server.py  # HTTP 模式
# 或
CUDA_VISIBLE_DEVICES=0 python3 server_ws.py  # WS 模式
```

### 设备端

- 设备首次部署：通过 QPYcom / 串口工具把 `main.py` + `ec800m_client.py` 传到 `/usr/`
- 后续更新：通过服务器 `/ota/client.py` 端点下载

## 版本

- 2026-04-18：按键模式 + 本地 VAD（当前稳定版）
- 2026-04-18：WebSocket 连续监听版（实验，有 VAD 稳定性问题）
- 2026-04-18：准备刷小智 AI 固件，两个固件已归档在 `firmware/`
- 2026-04-17：Bert-VITS2 小菲音色集成
- 2026-04-16：首次端到端跑通（HTTP 按键 + edge-tts）

## 固件归档

`firmware/` 目录下有：
- `QPY_OCPU_V0004_EC800M_CNLF_FW.zip` — 官方稳定版（当前板子装的，回滚用）
- `EC800MCNLER06A01M08_AI_OCPU_QPY_TEST04181526.zip` — 小智 AI 特供（含 KWS+VAD 硬件 API，将要刷入）

具体刷机说明见 [firmware/README.md](firmware/README.md)。
