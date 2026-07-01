# OPTIC Android 配套 App (配网/HUD遥控/家居控制)

> 子系统 id: `android-app` · 仓库路径: `E:/2026socgit/a7z_ar/optic-android-app`
> 包名 `com.optic.hud` · 应用名 `OPTIC HUD` · versionCode 1 / versionName 0.1

## 1. 概述

OPTIC HUD Android App 是整个「智能骑行头盔 + AR 眼镜 + 智能家居」融合系统的**手机侧控制平面**。它是一款原生 Android 15 (minSdk 35) 应用，用 Kotlin + Jetpack Compose + Material 3 编写，把三个原本分散的角色收拢进同一个 App（见 `README.md` 第 3-7 行）:

1. **BLE 配网器**（对应设计 spec ②）——替代过去在 A7Z 板上跑的临时配网手段，通过 BLE GATT 把 Wi-Fi SSID/PSK 和 MQTT broker 地址下发给 A7Z 主控。
2. **HUD 遥控**——替代原来的 `remote.html` 网页遥控，通过 BLE 直接向 A7Z 发送单字节控制命令（上一屏/下一屏/暂停/恢复/跳转到第 N 屏）。
3. **智能家居控制**——作为 MQTT 客户端订阅 qsm368 网关的 `mosquitto` broker（对应 spec ①），接收全量快照 + 增量 delta，渲染设备/场景/安防告警，并回发场景切换命令。

它在系统拓扑里的位置：手机（本 App） ⟷ **BLE** ⟷ A7Z（`optic-ble.service`）用于配网与 HUD 遥控；手机（本 App） ⟷ **MQTT/Wi-Fi** ⟷ qsm368（`mosquitto` broker）用于家居状态同步与场景控制。两条链路并行、互不依赖：BLE 走近场直连，MQTT 走同一局域网。

## 2. 硬件与平台

本子系统本体是纯软件（Android APK），不直接驱动传感器/GPIO，但它对接的硬件与平台约束是硬性的：

| 项目 | 值 / 说明 |
|---|---|
| 运行平台 | Android 15 **only**（`minSdk = 35`, `targetSdk = 35`, `compileSdk = 36`） |
| 编译工具链 | JDK 21（`jdk-21.0.7.6-hotspot`），源码/字节码目标 Java 17，`jvmTarget = "17"` |
| Kotlin / AGP | Kotlin 2.1.0 · Android Gradle Plugin 8.6.0 · KSP 2.1.0-1.0.29 |
| UI 框架 | Jetpack Compose（BOM 2025.05.00）+ Material 3 + material-icons-extended |
| MQTT 客户端 | HiveMQ MQTT Client 1.3.5（MQTT 5，异步 API） |
| 序列化 | kotlinx-serialization-json 1.7.3 |
| 协程 | kotlinx-coroutines 1.9.0（android + jdk8） |
| 本地存储 | AndroidX DataStore Preferences 1.1.1 |
| 导航 | Navigation-Compose 2.8.4 |
| BLE 对端 | A7Z 主控板，运行 `optic-ble.service`（GATT 服务端，spec ②） |
| MQTT 对端 | qsm368 网关的 `mosquitto` broker（spec ①），默认 `192.168.3.200:1883` |
| 联网前提 | 手机与 A7Z 同一 Wi-Fi（MQTT）；手机在 A7Z 的 BLE 射程内（配网） |

**权限清单**（`AndroidManifest.xml`）:

- `BLUETOOTH_SCAN`（带 `neverForLocation` 标志）+ `BLUETOOTH_CONNECT` —— BLE 发现与连接
- `ACCESS_FINE_LOCATION` —— Android 12+ BLE 扫描仍需要
- `NEARBY_WIFI_DEVICES`（带 `neverForLocation`）
- `INTERNET` + `ACCESS_NETWORK_STATE` —— MQTT
- `POST_NOTIFICATIONS` —— 告警通知
- `FOREGROUND_SERVICE` + `FOREGROUND_SERVICE_CONNECTED_DEVICE` —— 常驻 MQTT 前台服务

## 3. 软件架构与关键模块

整体是单 Activity + Compose Navigation 的分层架构：`data`（BLE/MQTT/prefs 三个仓库）→ `domain`（`OpticController` 聚合）→ `ui`（各屏 ViewModel + Composable）。所有异步都走 Kotlin 协程 + `Flow`/`StateFlow`。

### 3.1 应用入口与导航

- **`OpticApp.kt`**（`Application`）：`onCreate` 里创建高优先级通知渠道 `optic-alerts`（`IMPORTANCE_HIGH`），供告警通知使用。
- **`MainActivity.kt`**：`enableEdgeToEdge()` + `setContent { OpticTheme { PermissionsGate { OpticNav() } } }`。
  - `OpticNav()`：顶层 `NavHost`，`startDestination = "splash"`。在这里**一次性**创建并 `remember` 三个仓库 `BleRepository` / `MqttRepository` / `AppPrefs`，以及一个被 hoist 到顶层的 `OnboardingViewModel`（注释明确说明「state survives screen transitions」——把配网向导的状态提到导航之上，避免翻页丢状态）。
  - `SplashScreen`：`LaunchedEffect` 里读 `prefs.a7zAddr` 与 `prefs.brokerHost`，`delay(200)` 后决定路由——两者都非空 → 直接 `main`；否则 → `onboarding/scan`。
  - `MainScaffold`：4 个底部 Tab —— `遥控 / 设备 / 场景 / 告警`（图标 `Tv/Lightbulb/Bedtime/Shield`）；顶栏齿轮进 `settings`；Tab 切换用 `popUpTo("remote"){saveState=true}` + `launchSingleTop` + `restoreState`。

### 3.2 BLE 数据层（`data/ble/`）

- **`OpticUuids.kt`**：定义 1 个 Service + 4 个 Characteristic + 标准 CCCD，以及 `Cmd` 命令字节常量（见第 5 节）。
- **`BleScanner.kt`**：用 `callbackFlow` 把 `ScanCallback` 包成 `Flow<ScanResult>`；`ScanFilter` 按 **Service UUID** 过滤，`ScanSettings` 用 `SCAN_MODE_LOW_LATENCY`；`awaitClose` 里 `stopScan`。
- **`BleGattClient.kt`**：单设备 GATT 客户端，核心状态机在 `connect()`（`suspendCancellableCoroutine`）：
  - `onConnectionStateChange` → 连上后先 `requestMtu(512)`；断开则 `close()` 并以异常恢复协程。
  - `onMtuChanged` → `discoverServices()`。
  - `onServicesDiscovered` → 成功才置 `Connected` 并 `resume`。
  - `onCharacteristicChanged` → 把通知封成 `NotifEvent(uuid, value)` 发进 `MutableSharedFlow`（`extraBufferCapacity = 64`）。
  - `connectGatt(..., TRANSPORT_LE)`；提供 `writeWithoutResponse` / `write` / `enableNotify`（写 CCCD `ENABLE_NOTIFICATION_VALUE`）。注意为兼容旧 API 大量使用 `@Suppress("DEPRECATION")` 的 `ch.value = ...` + `writeCharacteristic(ch)` 老式写法。
- **`BleRepository.kt`**：对上层暴露语义化方法：`scan()`、`connect(addr)`、`sendCmd(byte)`（写 `CMD`，无响应）、`triggerWifiScan()`（先 `enableNotify(WIFI_SCAN)` 再写 `0x01`）、`wifiScanResults()`（过滤 `WIFI_SCAN` 通知）、`applyConfig(jsonBytes)`（带响应写 `WIFI_CONFIG`）、`subscribeStatus()` / `statusNotifs()`（`STATUS` 通知）。代码里有坦白注释「简化：调用方查 state via this.state；这里手动 sync 一次」——state 同步是手动一次性的（见第 7 节）。

### 3.3 MQTT 数据层（`data/mqtt/`）

- **`MqttRepository.kt`**：用 HiveMQ 构建 MQTT 5 异步客户端，`identifier = "android-" + UUID.randomUUID().take(8)`，开启 `automaticReconnectWithDefaultConfig()`。连接后订阅 `optic/snapshot`（QoS1）与 `optic/delta`（QoS0）。
  - `onMsg`：`optic/snapshot` → 存全量 `JsonObject` 并 `decodeFromJsonElement` 成 `OpticState`；`optic/delta` → 取 `patches` 数组，对当前快照跑 `DeltaPatcher.apply` 得到新快照再重新解码。坏 payload 直接吞掉。
  - `publishSceneCmd(name)` → 向 `optic/cmd/scene` 发 `{"set":"<name>"}`（QoS1）。
  - 暴露 `connectionState` / `snapshot`（`JsonObject?`）/ `opticState`（`OpticState?`）三个 `StateFlow`。
- **`DeltaPatcher.kt`**：RFC 6902 JSON Patch 的**子集**实现，只支持 `replace` / `add` / `remove`，path 用 JSON Pointer（如 `/devices/0/value`）。递归 `setAt` / `removeAt` 同时处理 `JsonObject` 与 `JsonArray`（数组按下标索引，越界 add 到末尾）；未知 op（如 `move`）为 no-op。

### 3.4 领域层与本地存储

- **`domain/OpticController.kt`**：把 BLE + MQTT + prefs 聚合成语义动作：`prev/next/pause/resume` → BLE 命令字节；`jump(idx)` → `JUMP_BASE + idx`；`switchScene(name)` → MQTT 发布。
- **`data/prefs/AppPrefs.kt`**：DataStore（名 `optic`）持久化三键——`a7z_addr` / `broker_host` / `broker_port`；全部以 `Flow` 暴露读、`suspend` 方法写。

### 3.5 前台服务与通知

- **`service/MqttForegroundService.kt`**：`connectedDevice` 型前台服务，创建渠道 `optic-mqtt`（`IMPORTANCE_LOW`），`startForeground(1, ..., FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)`，返回 `START_STICKY` 维持 MQTT 长连。
- **`service/NotificationFactory.kt`**：`notifyAlert()` 在 `optic-alerts` 渠道发告警，点击 `PendingIntent`（`FLAG_IMMUTABLE`）拉起 `MainActivity`，`setAutoCancel(true)`。

### 3.6 UI 层（`ui/`）

配网向导 3 屏（`onboarding/`）+ 主功能 4 屏 + 设置 + 主题。逐屏见第 4/6 节；主题 `theme/Color.kt` 是深色霓虹青（accent `0xFF7BE3FF`），告警三色 `OpticOk 0xFF7DF5B4` / `OpticWarn 0xFFFFD166` / `OpticDanger 0xFFFF7A7A`。

## 4. 关键文件清单

| 路径（相对 `optic-android-app/`） | 作用 |
|---|---|
| `README.md` | 三角色说明、Stack、build/deploy 命令、首启流程 |
| `app/src/main/AndroidManifest.xml` | 权限、Activity、前台服务声明 |
| `app/build.gradle.kts` | SDK/编译选项、依赖、Netty META-INF 排除 |
| `gradle/libs.versions.toml` | 版本目录（Kotlin/AGP/HiveMQ/Compose 等） |
| `build_debug.bat` | 本地 Windows 一键 `assembleDebug`（含 JDK21/SDK 环境变量） |
| `data/ble/OpticUuids.kt` | BLE Service/Char UUID + Cmd 命令字节常量 |
| `data/ble/BleScanner.kt` | 按 Service UUID 过滤的低时延扫描，Flow 化 |
| `data/ble/BleGattClient.kt` | GATT 连接/MTU512/发现/读写/通知状态机 |
| `data/ble/BleRepository.kt` | BLE 语义仓库（扫描/连接/命令/配网/状态） |
| `data/mqtt/MqttRepository.kt` | HiveMQ MQTT5 订阅快照+delta、发场景命令 |
| `data/mqtt/DeltaPatcher.kt` | RFC6902 JSON Patch 子集（replace/add/remove） |
| `data/model/OpticState.kt` | 家居状态数据模型（scene/devices/sensors/security） |
| `data/model/WifiNetwork.kt` | Wi-Fi 扫描结果轻量模型（ssid/rssi/sec） |
| `data/prefs/AppPrefs.kt` | DataStore 持久化 A7Z 地址 + broker |
| `domain/OpticController.kt` | 聚合 BLE+MQTT+prefs 的领域动作 |
| `service/MqttForegroundService.kt` | connectedDevice 前台服务保活 MQTT |
| `service/NotificationFactory.kt` | 告警通知构造 |
| `OpticApp.kt` / `MainActivity.kt` | Application 初始化 / 单 Activity + 导航图 |
| `ui/onboarding/{Scan,WifiPicker,Apply}Screen.kt` + `OnboardingViewModel.kt` | 配网 3 步向导 |
| `ui/remote/{RemoteScreen,RemoteViewModel}.kt` | HUD 遥控（5 跳转 + 上一/暂停/下一） |
| `ui/devices/*` | 设备列表（按房间分组）+ 只读详情 |
| `ui/scenes/*` | 场景网格 + 确认对话框 + 发布命令 |
| `ui/alerts/*` | 安防告警时间线（按 level 着色条） |
| `ui/settings/*` | broker 编辑 / 断连 / 重新配网入口 |
| `ui/common/PermissionsGate.kt` | 运行时权限门 |
| `app/src/test/java/.../DeltaPatcherTest.kt` | JSON Patch 单测 |
| `app/src/test/java/.../OpticStateTest.kt` | 快照解析单测 |

## 5. 协议与数据格式

### 5.1 BLE GATT（App ⟷ A7Z `optic-ble.service`）

**UUID 表**（`OpticUuids.kt`）:

| 角色 | UUID |
|---|---|
| Service | `12345678-1234-5678-1234-56789abcdef0` |
| CMD（HUD 命令） | `12345678-1234-5678-1234-56789abcdef1` |
| WIFI_SCAN（触发+结果） | `12345678-1234-5678-1234-56789abcdef2` |
| WIFI_CONFIG（下发配置） | `12345678-1234-5678-1234-56789abcdef3` |
| STATUS（配网状态回报） | `12345678-1234-5678-1234-56789abcdef4` |
| CCCD（标准通知描述符） | `00002902-0000-1000-8000-00805f9b34fb` |

**HUD 命令字节**（写 `CMD`，`WRITE_TYPE_NO_RESPONSE`，单字节 payload）:

| 动作 | 字节 |
|---|---|
| PREV（上一屏） | `0x00` |
| NEXT（下一屏） | `0x01` |
| PAUSE | `0x02` |
| RESUME | `0x03` |
| JUMP 到第 idx 屏 | `0x10 + idx`（`JUMP_BASE = 0x10`） |

遥控页的 5 个跳转按钮（`RemoteScreen.kt`）：idx 0..4 对应 `01·MAIN 主控` / `02·SCENE 场景` / `03·DEVICE 设备` / `04·OVERVIEW 能源` / `05·BATHROOM 洗漱`，即发送字节 `0x10`~`0x14`。

**Wi-Fi 扫描**：先 `enableNotify(WIFI_SCAN)`，再向 `WIFI_SCAN` 写 `0x01` 触发；A7Z 逐条以通知回 JSON：
```json
{"ssid":"<名称>","rssi":-55,"sec":"WPA2"}
```
扫描结束回 `{"done":true}`（App 端遇 `done==true` 停止收集）。

**下发配置**（带响应写 `WIFI_CONFIG`，`OnboardingViewModel.applyConfig`）:
```json
{"ssid":"<SSID>","psk":"<密码>","mqtt_host":"192.168.3.200","mqtt_port":1883}
```

**配网状态**（订阅 `STATUS` 通知，`ApplyScreen` 轮询判定）：payload 为 JSON 文本，当同时包含子串 `"mqtt"` 与 `"connected"` 时判定配网成功、跳主界面。

### 5.2 MQTT（App ⟷ qsm368 `mosquitto`）

| Topic | 方向 | QoS | Payload |
|---|---|---|---|
| `optic/snapshot` | 订阅 | 1 (AT_LEAST_ONCE) | 全量 `OpticState` JSON |
| `optic/delta` | 订阅 | 0 (AT_MOST_ONCE) | `{"patches":[ {op,path,value}, ... ]}` |
| `optic/cmd/scene` | 发布 | 1 | `{"set":"<场景名>"}` |

**快照 `OpticState` schema**（`OpticState.kt`，`ignoreUnknownKeys=true`）:
```json
{
  "version": 1,
  "ts": 123,
  "scene": {"current":"夜灯","switching_to":null,"available":["夜灯","阅读"]},
  "devices": [
    {"id":"hue-1","room":"主卧","name":"Hue","type":"light","on":true,"value":18.0,"unit":"%"}
  ],
  "sensors": {"主卧.pm25": {"value":12,"unit":"μg/m³","ts":120}},
  "security": {"mode":"home","alerts":[
    {"device":"门磁","level":"danger","msg":"...","ts":0}
  ]}
}
```
`scene.switching_to` 映射自 JSON 键 `switching_to`（`@SerialName`）。告警 `level` 取 `info|warn|danger`，UI 分别用 `OpticOk/OpticWarn/OpticDanger` 着色。

**Delta（JSON Patch 子集）**：`op ∈ {replace, add, remove}`，`path` 为 JSON Pointer；`replace`/`add` 用 `value` 落地，越界数组 add 追加到末尾；`move` 等未实现的 op 为 no-op（`DeltaPatcherTest` 验证）。

## 6. 数据流与工作流程

**首启配网流程**（`README.md` 第 48-57 行 + `OnboardingViewModel`）:

1. 授权弹窗（BLE_SCAN/CONNECT + FINE_LOCATION + POST_NOTIFICATIONS，`PermissionsGate`）。
2. Splash 读 prefs：无 A7Z 地址/broker → 进 `onboarding/scan`。
3. BLE 扫描，按 Service UUID + 设备名 `"OPTIC HUD"` 过滤，按 RSSI 降序列出；点选设备 → `connect` 并存 `a7z_addr`。
4. Wi-Fi 页：触发 A7Z Wi-Fi 扫描收集 SSID 列表；填 broker host（默认 `192.168.3.200`）/port（默认 `1883`）；选 SSID + 输入 PSK → 「应用配置」下发 JSON。
5. Apply 页轮询 `STATUS` 通知，出现 `mqtt`+`connected` → 跳 `main`（`popUpTo("splash"){inclusive}`）。
6. 主界面 4 Tab；后续再启动因 prefs 已有值直接进主界面。

```mermaid
flowchart TD
  A["手机 App 启动"] --> B{"prefs 有 A7Z+broker?"}
  B -- "无" --> C["BLE 扫描 (Service UUID + 名 OPTIC HUD)"]
  C --> D["连接 A7Z, MTU=512, 发现服务"]
  D --> E["写 WIFI_SCAN=0x01, 收 SSID 通知"]
  E --> F["写 WIFI_CONFIG JSON (ssid/psk/mqtt_host/mqtt_port)"]
  F --> G["订阅 STATUS 通知轮询"]
  G -- "含 mqtt+connected" --> H["进主界面 4 Tab"]
  B -- "有" --> H
  H --> I["MQTT 连 broker, 订阅 optic/snapshot+optic/delta"]
  I --> J["snapshot 全量 -> OpticState"]
  J --> K["delta patches -> DeltaPatcher.apply -> 新快照"]
  K --> L["设备/场景/告警页渲染"]
  H --> M["遥控页: 写 CMD 字节 (BLE 直连)"]
  L --> N["场景切换: 发布 optic/cmd/scene"]
```

**运行期两条链路并行**：BLE 链路负责 HUD 遥控（写 `CMD` 单字节，实时、无 Wi-Fi 依赖）；MQTT 链路负责家居快照/增量/场景命令（依赖同网 broker）。设备/场景/告警三页均只读订阅 `mqtt.opticState`，用 `collectAsStateWithLifecycle` 驱动 Compose 重组。

## 7. 关键技术与攻坚

- **问题：HiveMQ 打包时 Netty META-INF 重复导致 APK 打包失败。**
  根因：HiveMQ MQTT client 传递依赖 Netty，多个 jar 带同名 `META-INF` 资源（`INDEX.LIST`、`io.netty.versions.properties`、`DEPENDENCIES`）触发 mergeResources 冲突。
  解决：`build.gradle.kts` `packaging.resources.excludes` 显式排除这三项（对应提交 `561f20e fix(build): exclude Netty META-INF duplicates`）。

- **问题：配网向导翻页会丢状态（已扫到的设备/Wi-Fi/输入）。**
  根因：若每屏各自 `viewModel()`，随 NavController 目的地销毁而丢失。
  解决：在 `OpticNav()` 顶层单例 `remember { OnboardingViewModel(...) }` 并注入三屏，注释「Single onboarding VM hoisted here so state survives screen transitions」。

- **问题：配网成功如何判定。**
  根因：BLE 侧不给结构化握手，A7Z 只以 `STATUS` 通知回一段 JSON 文本。
  解决：`ApplyScreen` 用字符串包含判定——同时含 `"mqtt"` 与 `"connected"` 即视为连接成功并跳主界面（一种务实但脆弱的字符串匹配）。

- **问题：家居状态数据量大、刷新频繁，全量推送浪费带宽。**
  根因：`OpticState` 含多房间设备 + 传感器 + 安防，实时全推成本高。
  解决：snapshot（全量、QoS1 保证到达）+ delta（增量 JSON Patch、QoS0 低成本）双通道；App 端 `DeltaPatcher` 在本地把 patch 应用到上一份快照，仅 `replace/add/remove` 三种 op 就覆盖了设备值/场景切换等所有场景。

- **问题：MQTT 断连后需要保活并自动重连。**
  根因：Android 后台会杀普通连接。
  解决：HiveMQ `automaticReconnectWithDefaultConfig()` + `connectedDevice` 类型前台服务（`START_STICKY`，`optic-mqtt` 低优先级常驻通知）。

- **BLE 兼容性坑**：`BleGattClient` 里 `ch.value = ...` / `writeCharacteristic(ch)` / `desc.value = ...` 都是 Android 13 起废弃的旧 API，代码用 `@Suppress("DEPRECATION")` 显式保留旧写法以兼容当前实现；`connect()` 里先 `requestMtu(512)` 再 `discoverServices()`，把 MTU 协商放在服务发现之前，保证后续 `WIFI_CONFIG` 大 JSON 一次写入不被默认 23 字节 MTU 截断。

- **`BleRepository` state 同步是「手动一次性」**：代码注释坦白「简化：调用方查 state via this.state；这里手动 sync 一次」——`connect()` 后仅把 `client.state.value` 拷贝一次给仓库 `state`，并未持续订阅内层 `BleGattClient.state`。这是一处已知的简化/技术债。

- **构建脚本路径不一致（潜在坑）**：`build_debug.bat` 第 5 行 `cd /d E:\2026socgit\optic-android-app`，而工程实际位于 `E:\2026socgit\a7z_ar\optic-android-app`；README 里 `../optic-home-hud/docs/specs/...` 指向的详细规格仓库在当前树中也不存在。直接跑该 bat 会 `cd` 到错误目录。

## 8. 部署 / 运行 / 状态

**编译环境**（`README.md` + `build_debug.bat`）:
```bash
export JAVA_HOME="/c/Program Files/Microsoft/jdk-21.0.7.6-hotspot"
export ANDROID_HOME="/c/Users/Neko/AppData/Local/Android/Sdk"
./gradlew assembleDebug
```
Windows 一键：`build_debug.bat`（设 `JAVA_HOME` = `C:\Program Files\Microsoft\jdk-21.0.7.6-hotspot`、`ANDROID_HOME` = `C:\Users\Neko\AppData\Local\Android\Sdk`，注意其 `cd` 路径需更正为 `a7z_ar\optic-android-app`）。

**安装 / 拉起**:
```bash
./gradlew installDebug
# 或直接 adb
D:/adb/adb.exe install -r app/build/outputs/apk/debug/app-debug.apk
D:/adb/adb.exe shell am start -n com.optic.hud/.MainActivity
```

**运行时依赖**（`README.md` 依赖表）：A7Z `optic-ble.service` 需 active（BLE 配网目标）；qsm368 `mosquitto` broker 需 active（MQTT 快照+delta+cmd）；手机与 A7Z 需同一 Wi-Fi（MQTT）且在 BLE 射程内（配网）。

**Gradle 配置要点**：`gradle.properties` 设 `-Xmx2g`、`org.gradle.parallel=true`、`org.gradle.caching=true`、`android.suppressUnsupportedCompileSdk=36`（用 compileSdk 36 但抑制未支持告警）；`settings.gradle.kts` 仓库 `FAIL_ON_PROJECT_REPOS` + google/mavenCentral。release 构建 `isMinifyEnabled=false`（暂未开启混淆）。

**测试**：JVM 单测两支——`DeltaPatcherTest`（replace scene/current、replace device value、未知 op no-op）与 `OpticStateTest`（全量/最小快照解析）。

**状态**：工程为 debug 阶段（versionName 0.1、versionCode 1、未开混淆），BLE/MQTT/UI 三大链路均已实现并有单测覆盖核心解析逻辑；README 标注对应外部 spec ①/②，但 `optic-home-hud/docs/specs/` 详细规格与 `build_debug.bat` 路径在当前仓库树中缺失/过期，属可查证的遗留问题。
