# 逸源智能家居 — Android 端 (Kotlin + Jetpack Compose)

实时控制 RK3568 上的所有设备、显示 EC200U 传感参数、显示毫米波雷达实时目标。

## 技术栈
- **Kotlin + Jetpack Compose**(Material3,深色主题)
- **OkHttp** — REST 控制 + WebSocket 实时推送
- **kotlinx.serialization** — JSON(一对一对齐后端 by_alias 的 camelCase 字段)
- **Coroutines / Flow** — 三路实时流(WS×1 + BLE×1)收成 Flow 驱动 Compose
- **原生 BLE**(BluetoothGatt)— 直连雷达,无第三方 BLE 库

## 架构
```
MainActivity (Compose: 三标签 设备/传感器/雷达 + 服务器设置)
        │ collectAsStateWithLifecycle
   AppViewModel  ── UiState(StateFlow)
        ├── SmartHomeClient  →  RK3568 后端
        │      • REST: toggle / value / scene / security / presence
        │      • WS  /api/ws: hello, device_update, telemetry_update,
        │               ec_metrics_update, asr_update, family_update… (自动重连)
        └── RadarBleClient   →  ESP32-S3 雷达(Nordic UART Service)
               • 扫描名含 "BSD" 的设备 → 订阅 Notify → 解 0xBD 二进制帧
```

## 对接的后端接口(smart-home-backend)
- 控制:`POST /api/devices/{id}/toggle`、`PUT /api/devices/{id}/value`、`POST /api/scenes/{id}/activate`、`PUT /api/security/mode`、`PUT /api/family/{id}/presence`
- 实时:`ws://<板子IP>:<端口>/api/ws`(连上即收全量 `hello` 快照,之后增量推送)
- 端口:部署在板子上是 **8765**(后端代码默认 8000);app 内"设置"里可改 IP/端口/Token
- 鉴权:同局域网直连可留空 Token;远程经网关需填后端 `AR_TOKEN`

## EC200U
后端把 EC200U 云端数据(温湿度/GPS/加速度/心率/光照/ASR)通过同一条 WS 以 `ec_metrics_update`、`asr_update` 帧推下来,app 直接显示,**不用单独连 EC200U 云**。

## 雷达
当前 app **直连雷达 BLE**(`6E400001-…` 服务,Notify `6E400003-…`)。帧 `[0xBD][count][r,a,v,id]×count`。
- 距离/角度的物理换算是**固件相关的近似**,在 `RadarBleClient.kt` 顶部 `RANGE_SCALE / ANGLE_FULLSCALE / VELO_SCALE` 三个常量按实测标定。
- **更优方案(推荐后续做)**:在板子后端加一个 BLE→WebSocket 桥,把雷达目标当成 `radar_update` 帧塞进 `/api/ws`。这样 app 只连板子一条 WS 就拿到全部三类数据,不受 BLE 距离限制、也不必申请蓝牙权限。届时把 `RadarScreen` 的数据源从 `RadarBleClient` 换成 WS 事件即可。

## 运行
1. Android Studio 打开 `android-app/`(Giraffe+ / AGP 8.7、JDK 17)。
2. 首次 Sync 会自动下依赖;连真机(BLE 需要真机,模拟器无蓝牙)。
3. 运行后右上角"设置"填板子 IP(如 `192.168.3.199`)、端口 `8765`、Token 留空 → 连接。
4. 三个标签:**设备**(开关/滑杆/场景/安防/在场)、**传感器**(EC200U)、**雷达**(点进去授权蓝牙后自动扫描连接,PPI 图实时显示目标:红=靠近 绿=远离 黄=静止)。

> 注:`gradle wrapper` 文件未包含,用 Android Studio 打开会自动生成;或命令行先 `gradle wrapper`。
