## 项目演进里程碑时间线

```mermaid
timeline
    title 项目演进里程碑时间线
    section 初代原型 (Android / pygame)
        XRHUD 骑行 HUD : Android Kotlin 800x480 Canvas : BLE XR_HUD_ESP32 4fafc201 svc : 文本包 HR/SPD/DEST/TURN 2Hz
        BSD 60GHz 盲区雷达 : AT6010 / MS60-3015 毫米波 : ESP32 切帧校验 + 扇形可视化 : threat 8m/20m zone 正负13度
        pygame / Chromium HUD : A7Z SDL2 KMSDRM + OSM 瓦片 : 撞上 IMG BXM EGL offscreen 黑屏 : 归档转 Slint 路线
    section 家居中控移植 (RK3568 Ubuntu)
        Buildroot 转 Ubuntu 22.04 : QSM368ZP-WF RK3568 + Mali G52 : GT911 用户空间触摸绕 IRQ 不触发 : uinput 竖屏 800x1280 旋转
        Flutter 家居 UI : flutter-pi DRM/GBM 无 X11 : Pi5 FastAPI 后端 REST/WS 8765 : Mali G52 约 20fps 已弃用
        前后端解耦重构 : FastAPI 独占 MQTT/MIoT/WiFi 唯一真源 : Slint 单一 HTTP+WS 端点 62.97fps : DSLamp MQTT lamp/SUFFIX/cmd
    section A7Z Slint 重构 (Cubie A7Z)
        DP Alt 点亮救砖 : fdtput 三处 DTB 补丁 VDO 0x0c0c47 : edp0 extcon 0x235 + xhci2 phys 96 1ff : postinst 钩子幂等重打
        居家 UI 移植上板 : Flutter 全量迁 Rust+Slint 软渲染 : 米家云桥 + 三路 MJPEG + 环形导航 : systemd 服务现役
        骑行 HUD V2 : ar-hud-slint 1920x1080 软光栅 : mbtiles heading-up 地图 + 威胁横幅 : socket/BLE/UDP/demo 可切换
    section BLE 中枢 v2 (统一 hci0)
        v1 模式仲裁 : ar-mode-switcher 短窗扫 200helmet/qsm368_home : ar-hud 与 smart-home 二选一 : 适配器接力争用无法常驻
        裸 L2CAP 中枢 : ar-ble-hub 独占 hci0 唯一 central : SOF/LEN/CRC8/EOF 手套帧 + 三 reader : 手势注入 /dev/uinput
        统一蓝牙栈修黑屏 : hci0 冲突致骑行黑屏根因 : 手套+头盔+雷达单槽错峰建链 : 迟滞仲裁热重载 calib.json
    section 手套判定下沉 (FCM360 C 固件)
        QuecPython 备份实现 : FCM360W ECR6600F GATT Server : addOrClearService 固件级死缺陷 EOL : 逐指 40B 帧 notify 5c8e7a...0002
        C 固件生产路径 : Eswin SDK 寄存器级带超时 I2C : Schmitt 滞回逐指布尔判定下沉 : ADS1115 0x48 + MPU6500 0x68
        端到端验证 : 5 指 + IMU 约 28fps 流控有界 0 丢帧 : A7Z 只融合 IMU + 组合手势 : 经 /run/ar-helmet.sock 送 ar-hud
    section RK3588 雷达端到端 (VLP-16 -> RKNN -> BLE)
        点云检测管线 : VLP-16 UDP 6699 az/100 dist x0.002 : RKNN PointPillars 跨 3 NPU 核 + 几何法 : 贪心跟踪确认 n>=3
        BLE 外设 ar_radar : RADAR:fid,bearing,dist,type 10Hz : RADAR_OK 心跳 >=2Hz svc 5c8e7a...0005 : 12 扇 30 度威胁环
        生产端上云与验收 : 旁路 zlib 上云 TCP 114.66.31.212:8096 : A7Z 裸 L2CAP 订阅驱动 OmniThreatRingV2 : cargo test 14/14 + 眼镜实拍
    section EC800M 语音双唤醒 (4G 蜂窝)
        小远语音助手 : EC800M-CN-LE 4G Cat.1 无 GNSS : OVKWS 本机唤醒 gate 0.6 : WSS opus 16k 60ms 流式
        自建服务端主链路 : xiaozhi-esp32-server 114.66.31.212 : SenseVoice ASR + DeepSeek + 火山 TTS : Thread stack 修 opus 栈溢出复位
        双唤醒与调音台 : 本机 + 服务端双唤醒固件 : VAD/KWS 在线调音台 8003 SSE 热更 : 基站 + 高德 IP 定位喂天气
```

本时间线按七个阶段梳理「移远智能骑行头盔 + AR 眼镜融合系统」的技术演进：从 Android/pygame 初代 XRHUD 骑行 HUD 与 60GHz BSD 盲区雷达原型起步（受 A7Z IMG BXM EGL 黑屏所迫放弃 pygame 路线），到 RK3568 家居中控从 Buildroot 移植到 Ubuntu 并完成 Flutter 到 FastAPI 前后端解耦；随后在 Cubie A7Z 上用 fdtput 三处 DTB 补丁修好 USB-C DP Alt 点亮 AR 眼镜，并把居家与骑行 HUD 全量重构为 Rust+Slint 软件光栅。BLE 侧从 v1 单源模式仲裁进化到 ar-ble-hub 独占 hci0 的裸 L2CAP 唯一 central，统一蓝牙栈根治骑行黑屏；手套逐指判定从 QuecPython 下沉到 FCM360W C 固件，40B 二进制帧经 /run/ar-helmet.sock 汇入。RK3588 端把 VLP-16 点云跑 RKNN PointPillars 归约为方位×距离×类型，做成 BLE 外设 ar_radar 驱动全向威胁环并旁路上云。最后 EC800M-CN-LE 以 OVKWS 本机唤醒 + WSS opus 流式接自建 xiaozhi 服务端，落地双唤醒固件与 VAD/KWS 在线调音台及基站/IP 定位。
