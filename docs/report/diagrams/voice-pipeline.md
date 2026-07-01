## EC800M 4G 语音助手管线

```mermaid
sequenceDiagram
    autonumber
    actor User as "骑手"
    participant KWS as "OVKWS 本机唤醒<br/>gate=0.6"
    participant Dev as "EC800M-CN-LE<br/>QuecPython 设备端"
    participant FRP as "FRP 隧道 / 4G Cat.1"
    participant WS as "WSS :8000<br/>xiaozhi 服务端"
    participant ASR as "SenseVoice ASR"
    participant LLM as "DeepSeek LLM<br/>function_call"
    participant Plug as "免key插件<br/>农历/汇率/一言/新闻"
    participant TTS as "情感 TTS 火山<br/>(备 EdgeTTS)"

    Note over Dev,KWS: 开机 _boot_worker 等网络就绪<br/>open_opus 16k/60ms + start_kws 全程不停
    User->>KWS: 说「小远小远」/按键
    KWS-->>Dev: 回调 state=[0,2] 唤醒
    Dev->>Dev: 停 record_drain, 起 __chat_session
    Note over Dev: net.getCellInfo 基站(MCC hex→dec)<br/>+ 高德 IP 定位 注入 location
    Dev->>FRP: 手写 usocket+ussl HTTPS 建 WSS<br/>Bearer/Device-Id(IMEI派生)
    FRP->>WS: hello{opus/16000/1ch/100ms, mcp=true}<br/>+ location 基站定位块
    Dev->>WS: listen(start,auto)+wakeword_detected
    loop 录音上行
        Dev->>WS: Opus 16k 60ms 二进制帧
    end
    WS->>ASR: 解码 PCM → 识别文本
    ASR->>LLM: query 文本(+ 基站定位城市)
    LLM->>Plug: function_call 天气/农历/汇率/一言/新闻
    Plug-->>LLM: 结构化结果注入
    LLM->>TTS: 应答文本(情感标签)
    TTS-->>WS: 首音频 208ms opus 流
    WS-->>FRP: 下行 opus + tts:start/stop
    FRP-->>Dev: 音频帧
    Dev->>Dev: opus_write 播放 + 回声门控<br/>__server_speaking_until
    Dev-->>User: 语音应答
    Note over Dev,WS: 说「再见」→ handle_exit_intent<br/>服务端关连接, finally 清门控回 OVKWS 待命
```

本图以 sequenceDiagram 还原 EC800M-CN-LE 4G 蜂窝语音助手「小远」的端到端主链路：设备端 QuecPython 开机后常驻 OVKWS 本机声学唤醒（gate 0.6，无置信度分数），检出「小远小远」后启动会话线程；停掉空闲排空、用手写 usocket+ussl 直连 HTTPS 经 FRP 隧道 / 4G Cat.1 打到自建 xiaozhi 服务端 WSS :8000，hello 帧协商 Opus 16kHz/60ms 单声道并把 net.getCellInfo 基站定位（MCC 需 hex→dec）与高德 IP 定位结果作为 location 块注入。上行 Opus 帧经 SenseVoice ASR 转写，DeepSeek LLM 借 function_call 调用免 key 插件（农历/汇率/一言/新闻/天气，天气吃基站定位城市），最终由火山情感 TTS（首音频 208ms，备 EdgeTTS）合成下行 Opus，设备 opus_write 播放并置回声门控防自触发；说「再见」触发 handle_exit_intent 关连接，finally 清门控回到 OVKWS 待命。
