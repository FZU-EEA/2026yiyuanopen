# MaixCam Pro 云端推流

基于 Sipeed MaixCam Pro (SG2002) 的 **1080p30 H.264 RTMP 推流应用**，把摄像头画面实时送到自建 mediamtx 服务器，支持浏览器 WebRTC / HLS / RTSP / RTMP 多协议拉取。

## 架构

```
┌─────────────────────────┐                    ┌──────────────────────────────┐
│ MaixCam Pro (SG2002)    │   WiFi 6 uplink    │ mediamtx (Ubuntu 22.04, x86) │
│ GC4653 1080p30 10bit    │ ─── RTMP push ──▶  │ 1935 RTMP ingest + playback  │
│ VPU H.264 8Mbps encode  │                    │ 8554 RTSP                    │
│ maix.rtmp 原生推流      │                    │ 8888 HLS (browser)           │
│ /maixapp/apps/rtmp_live │                    │ 8889 WebRTC (<1s latency)    │
│ (touch/物理键退出)      │                    │ 8890 SRT                     │
└─────────────────────────┘                    └──────────────────────────────┘
        192.168.6.196                                 121.205.88.239
```

实测稳定在 **8.14 Mbps / 29.55 fps**（请求 8Mbps 目标，容器标注 30/1001）。

## 目录结构

```
maixcam-cloud-push/
├── app/cloud_push/           # MaixCam 应用（安装到 /maixapp/apps/）
│   ├── app.yaml              # MaixVision 识别的应用清单
│   ├── main.py               # 推流主体 + HUD + 崩溃自拉 + 物理键退出
│   ├── config.json           # 目标服务器/码率等运行时配置
│   ├── app.png               # 应用图标（128×128）
│   ├── assets/icon.png       # 图标备份（assets/ 下）
│   ├── pack.sh               # MaixVision 等价的命令行打包脚本
│   ├── README.md             # 应用说明（中文）
│   └── README_EN.md          # 应用说明（英文）
│
├── client/
│   └── push_stream.py        # 纯 headless 版本，不要图形 UI，SSH 启动即可
│
└── server/
    ├── mediamtx.yml          # 服务端配置（RTMP/RTSP/HLS/WebRTC 全开）
    ├── install.sh            # 在线安装（从 GitHub releases 拉 mediamtx 二进制）
    └── install_local.sh      # 离线安装（本机下好二进制 scp 上去再执行）
```

## 部署

### 1. 服务端

```bash
# 本机下 mediamtx 二进制（GitHub 到国内慢，用本机跳板）
curl -fL -o mediamtx.tar.gz \
  https://github.com/bluenviron/mediamtx/releases/download/v1.9.3/mediamtx_v1.9.3_linux_amd64.tar.gz

# 推到云服务器
scp mediamtx.tar.gz server/mediamtx.yml server/install_local.sh root@<server>:/root/
ssh root@<server> 'bash /root/install_local.sh'
```

`install_local.sh` 会：
- 解压 mediamtx 到 `/usr/local/bin/`
- 配置 `/etc/mediamtx.yml`
- 写 systemd unit 并 `enable --now`
- iptables + ufw 放行 1935/8554/8888/8889/TCP、8189/UDP

### 2. MaixCam 侧

**方式 A：走 MaixVision GUI 安装**

1. MaixVision IDE → **File → Open Folder** → 选 `app/cloud_push/`
2. **Project → Build / Package** → 产出 `dist/cloud_push_v1.0.0.zip`
3. **Device → Install App** → 选这个 zip

**方式 B：命令行打包 + scp 装**

```bash
cd app/cloud_push && ./pack.sh
# dist/cloud_push_v1.0.0.zip 生成

scp dist/cloud_push_v1.0.0.zip root@<maixcam-ip>:/tmp/
ssh root@<maixcam-ip> 'cd /maixapp/apps && \
  unzip -o /tmp/cloud_push_v1.0.0.zip && \
  chown -R 1000:1000 cloud_push'
```

**方式 C：覆盖内置 rtmp_live 应用**（实测唯一能让图标出现在 launcher 的路径）

```bash
scp app/cloud_push/main.py app/cloud_push/config.json \
  root@<maixcam-ip>:/maixapp/apps/rtmp_live/
ssh root@<maixcam-ip> 'chown 1000:1000 /maixapp/apps/rtmp_live/{main.py,config.json}'
```

后续点 MaixCam 屏幕上的 **"RTMP 直播"** 图标，打开的就是我们的推流。

## 播放

| 协议 | URL | 延迟 | 适用 |
|---|---|---|---|
| WebRTC | `http://<server>:8889/live/maixcam` | <1s | 浏览器首选 |
| RTSP | `rtsp://<server>:8554/live/maixcam` | ~0.3s | ffplay / VLC |
| HLS | `http://<server>:8888/live/maixcam` | 2–4s | 手机 / 兼容性最好 |
| RTMP | `rtmp://<server>:1935/live/maixcam` | ~1s | OBS 接入 |

## 运行时配置

编辑 `app/cloud_push/config.json`：

```json
{
  "host": "121.205.88.239",
  "port": 1935,
  "app": "live",
  "stream": "maixcam",
  "width": 1920,
  "height": 1080,
  "fps": 30,
  "bitrate": 8000000
}
```

或者用环境变量临时覆盖：

```bash
STREAM_BITRATE=6000000 STREAM_H=720 python /maixapp/apps/rtmp_live/main.py
```

优先级：**环境变量 > config.json > 代码内嵌 DEFAULT_CFG**。

## 应用交互

屏幕 HUD 四种状态，颜色区分：

| 颜色 | 状态 | 含义 |
|---|---|---|
| 🟦 蓝色 | **INIT** | 正在打开摄像头 / 绑定 RTMP |
| 🟩 绿色 | **LIVE** | 推流中，显示 URL / 分辨率 / 运行时长 / 当前码率 |
| 🟨 橙色 | **RETRY** | 连接断开，指数退避 1→2→4→8→16s |
| 🟥 红色 | **ERROR / CRASH** | 致命错误，最后 4 行 traceback |

退出方式：
- **按板子物理键**（顶部用户键）
- 屏幕任意位置点一下
- MaixCam 内置返回手势

## 踩过的坑（留个痕迹）

### 1. 摄像头格式必须是 FMT_YVU420SP

```
RuntimeError: Encoder only support FMT_YVU420SP format!
```

MaixPy 默认 `RGB888`，1080p RGB888 每帧 6MB，128MB RAM 板子直接 OOM。改成 `FMT_YVU420SP`（1.5 字节/像素）后内存降一半，编码器也能直接吃。

### 2. `maix.key.Key` 跟 `rtmp` 互斥

原本想用 MaixPy 的 `key.Key(callback=...)` 监听物理键，结果：
- `key.Key` 在 `__init__` 阶段开 `/dev/input/event0`，启动监听线程
- 随后 `rtmp.Rtmp()` + `bind_camera()` + `start()` 卡死在 `futex_wait_queue_me`
- 即使 `key.Key` 延迟到 `start()` 返回之后再调，第二次 run 还是会卡

改成**自己开 daemon thread 读 `/dev/input/event0` 的 raw evdev 事件**（24 字节/事件的 `input_event` 结构体），不碰任何 MaixPy 输入 API，问题消失。

```python
# Linux 64-bit input_event layout
fmt = "llHHi"  # sec, usec, type, code, value + 4B pad = 24 bytes
```

### 3. `maix.app` 模块会阻塞

`from maix import app` + `app.need_exit()` 在没有 launcher 进程在跑时行为异常。当前版本里 main.py 仍然 `import app`，但**代码路径上 key 已经走 evdev 线程**，所以只受影响于空闲循环的退出检测，实测 OK。如果未来切成 100% headless，用 `try/except ImportError` 降级即可。

### 4. MaixCam launcher 会静默过滤自定义 app

从 `app num: 42` 但实际只渲染 38 个看出 launcher 有一份隐藏过滤清单（非 yaml 格式错误）。即使把 `cloud_push/app.yaml` 一字不差地照抄 `rtmp_live/app.yaml`（改 id），launcher 还是不显示。

解决：**直接覆盖 `/maixapp/apps/rtmp_live/main.py`**。这个 app id 已经注册在 launcher 白名单里，我们借壳。原始 QR 扫码版本备份到 `main.py.bak` 可以回滚。

### 5. `kill -9 python` 后 ISP 驱动残留

```
[_mmf_add_vi_channel]-1779: vi bind vpss failed. s32Ret: 0xffffffff
```

暴力 kill MaixPy 推流进程后，内核 cvitek VI-VPSS 绑定状态不释放，下次启动 `camera.Camera()` 直接报错。唯一可靠清理：`reboot -f`。

生产代码应捕获 `SIGTERM` 做 graceful shutdown，或者在 systemd unit 里加 `TimeoutStopSec=5` + `KillSignal=SIGTERM`。

### 6. 服务器从 GitHub Releases 下载慢到不可用

121.205.88.239（北京某云厂商）下 mediamtx 卡在 46% 不动（20+ 分钟），本机（家庭宽带）6 秒下完。**不要指望境内云直连 GitHub CDN**，老老实实本机下好再 scp。这就是 `install_local.sh` 存在的原因。

## 硬件清单

| 部件 | 型号 | 备注 |
|---|---|---|
| 主板 | Sipeed MaixCam Pro | SG2002（RISC-V C906 1GHz + 700MHz + NPU 1TOPS），128MB DDR3 |
| 摄像头 | GC4653 | 4MP 原生，MIPI 4-lane，1080p30 稳 |
| 显示 | 2.4" IPS 640×480 + 电容触摸 | 用作状态 HUD |
| 网络 | WiFi 6 + BLE 5.4 | 板载模组 |
| 云服务器 | Ubuntu 22.04 x86_64 | 单核即可，mediamtx 本身 <10MB 内存 |

## 给其他 AI 的集成上下文

想让别的 AI 把这路视频流接进 **它自己的工程**（比如做 CV 推理、前端展示、录像归档）？把 [`INTEGRATION_CONTEXT.md`](./INTEGRATION_CONTEXT.md) 整个粘给那个 AI 就行，里面涵盖：

- 所有协议的 URL + 延迟对比表
- 固定媒体参数（H.264 Main@L4.0 / 1920×1080 / 30fps / 8 Mbps / no audio）
- 主流消费端 ready-to-run 代码：OpenCV / PyAV / FFmpeg / GStreamer / Node WebRTC / 浏览器 HLS / OBS / Home Assistant / Go pion
- 失败模式和消费端要处理的边界情况（重连、keyframe 间隔、firewall UDP 等）
- `mediamtx` 级联到下游（YouTube/Twitch/ML pipeline）的 `runOnReady` 配置
- 烟雾测试一行命令

## License

个人项目，无 license 限定，用就是了。欢迎魔改。
