# 800M — Quectel EC800M-CNLE 4G 语音模块项目

| 目录 | 内容 |
|------|------|
| `ec800m-voice-chat/` | **语音对话系统**（主项目，见其 README）：EC800M (4G+MIC+喇叭) 按键录音 → 手写 usocket+ussl HTTPS（绕开 QPY request 污染 bug）→ FRP 隧道 → RTX 5090 服务器（FireRedASR-LLM-L 中文 ASR + LLM + 情感多音色 TTS），小智风格猫娘 prompt + 网络搜索 |
| `code/` | QuecPython 板侧工具箱：boot 诊断（`check_boot/diag_boot/read_log`）、音频链路调试（`mic_*/speaker_test/self_loopback/pcm_amp`）、离线 KWS（`ovkws_loopback/mic_kws_check`）、TTS/短语缓存生产线（`prepare_phrases/gen_phrases_pc/play_phrase/cached/`）、REPL 抢救（`rescue_repl/set_replflag`）、文件同步（`push_big/pull_usr`） |

与 A7Z / 网关项目无关，独立的 4G 语音硬件项目。
