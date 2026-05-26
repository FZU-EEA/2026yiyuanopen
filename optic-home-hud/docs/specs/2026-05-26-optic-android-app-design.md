# Spec · OPTIC Android App (Compose + Material 3)

**Date:** 2026-05-26 · **Status:** design · **Owner:** Neko
**Depends on:**
- [2026-05-26-optic-mqtt-sync-protocol-design.md](./2026-05-26-optic-mqtt-sync-protocol-design.md)
- [2026-05-26-optic-ble-provisioning-design.md](./2026-05-26-optic-ble-provisioning-design.md)

## 1. Purpose

Android 15 原生 app，同时承担：
1. **A7Z 配网器**（BLE → 写 Wi-Fi + MQTT 配置）
2. **HUD 遥控器**（BLE → 控制 rotator.html 5 屏轮播）
3. **智能家居控制端**（MQTT → 同 qsm368 broker 通 → 看设备/场景/告警 + 切场景）

替代当前 `remote.html` Web Bluetooth 路径，提供更原生的体验与系统通知集成。

## 2. Scope

**In scope**
- Compose + Material 3 (含 M3 Expressive Android 15 新组件)
- 4 个主页面 + 1 个 onboarding wizard + 1 个 device detail + 1 个 settings
- BLE GATT client（scan, connect, write, notify subscribe）
- MQTT 5 client（HiveMQ Kotlin client）
- 系统通知（安防告警 level ≥ warn）
- Foreground service 保持 MQTT 连接（用户接受时）
- 本地持久化（DataStore：A7Z BLE addr, MQTT broker）
- 深色主题 + dynamic color 切换

**Out of scope**
- iOS 版（KMP 在 future work）
- App-to-App share / widget / quick settings tile
- 多家庭管理（一台 A7Z, 一个 qsm368）
- Google Play 上架
- 国际化（中文 only MVP）
- 设备级直控（点 light 调亮度。spec ① 中不支持 cmd/devices/*）

## 3. Tech Stack

| 项 | 选择 | 理由 |
|---|---|---|
| 语言 | Kotlin 2.1+ | 现代 Android 标配 |
| UI | Jetpack Compose | 声明式，Material 3 一等公民 |
| 设计 | Material 3 + Expressive | Android 15 新视觉，"丝滑" |
| min/target SDK | 35 (Android 15) | 用户要求 |
| compile SDK | 36 | 取 latest stable |
| 异步 | Coroutines + Flow | 标准 |
| DI | 手注（构造器注入） | MVP 不引 Hilt |
| 持久化 | DataStore Preferences | 几个键值，不上 Room |
| BLE | androidx.bluetooth + 直 `BluetoothGatt` | 1.0-alpha 还不稳，直接用标准 API |
| MQTT | `com.hivemq:hivemq-mqtt-client:1.3.x` | Kotlin coroutines 友好，MQTT 5 |
| Navigation | androidx.navigation.compose | Compose 原生 |
| 构建 | Gradle KTS + version catalog | 现代标准 |
| Lint | ktlint via spotless | 强制风格 |

## 4. Module Structure

单 module（`app`）。不做过早 modularize。

```
app/src/main/java/com/optic/hud/
├── OpticApp.kt                     Application class（初始化 logger）
├── MainActivity.kt                 NavHost 入口
├── data/
│   ├── ble/
│   │   ├── BleRepository.kt        scan/connect/write/notify
│   │   ├── BleGattClient.kt        wrap BluetoothGatt with Flow
│   │   ├── BleScanner.kt           wrap BluetoothLeScanner
│   │   └── OpticCharacteristics.kt UUID 常量 + payload codecs
│   ├── mqtt/
│   │   ├── MqttRepository.kt       HiveMQ client, subscribe snapshot/delta
│   │   ├── MqttConnectionManager.kt 重连退避
│   │   └── DeltaPatcher.kt         JSON Patch 子集 apply 到 snapshot
│   ├── prefs/
│   │   └── AppPrefs.kt             DataStore: ble_addr, broker_host, broker_port
│   └── model/
│       ├── OpticState.kt            数据类对应 spec ① payload
│       ├── ProvisionStatus.kt       BLE status char 解码
│       └── WifiNetwork.kt           BLE scan 一条
├── domain/
│   ├── OpticController.kt          BLE+MQTT 高层 API（暴露给 UI 用）
│   └── ScreenIndex.kt              5 屏字节命令映射
├── ui/
│   ├── theme/
│   │   ├── Color.kt                 OPTIC 深色 token + dynamic color fallback
│   │   ├── Type.kt                  M3 type scale
│   │   └── Theme.kt                 OpticTheme composable
│   ├── onboarding/
│   │   ├── OnboardingViewModel.kt
│   │   ├── ScanScreen.kt            step 1 BLE scan
│   │   ├── WifiPickerScreen.kt      step 2 Wi-Fi list + PSK + broker
│   │   └── ApplyScreen.kt           step 3 watch progress, success
│   ├── remote/
│   │   ├── RemoteViewModel.kt
│   │   └── RemoteScreen.kt          BLE 8 buttons + status chip
│   ├── devices/
│   │   ├── DevicesViewModel.kt
│   │   ├── DevicesListScreen.kt     snapshot.devices grouped by room
│   │   └── DeviceDetailScreen.kt    单设备只读视图（MVP 不下控制）
│   ├── scenes/
│   │   ├── ScenesViewModel.kt
│   │   └── ScenesScreen.kt          场景卡片网格，点击 pub cmd/scene
│   ├── alerts/
│   │   ├── AlertsViewModel.kt
│   │   └── AlertsScreen.kt          实时告警列表 + 时间轴
│   ├── settings/
│   │   ├── SettingsViewModel.kt
│   │   └── SettingsScreen.kt        re-pair / broker host edit / log / about
│   └── common/
│       ├── StatusChip.kt            顶栏 BLE/MQTT 双点状态
│       ├── ConnectingDots.kt        三点动画
│       └── HudIcon.kt               线性 cyan icon set（自画 Path）
└── service/
    ├── MqttForegroundService.kt    保活 MQTT + 推系统通知
    └── NotificationFactory.kt       safety alert 通知 builder
```

## 5. Navigation Graph

```
NavHost(startDestination = "splash")
├── splash             SplashScreen → 决定下个 route
├── onboarding/        OnboardingNavGraph（嵌套 NavHost）
│     ├── scan
│     ├── wifi_picker
│     └── apply
└── main/              MainScaffold（M3 NavigationBar 包 4 tab）
      ├── remote
      ├── devices
      │     └── device/{id}    点 list item 推这层
      ├── scenes
      ├── alerts
      └── settings              抽屉 / 顶栏菜单进入
```

Splash 决策：
- 读 DataStore，若有 `last_a7z_addr` 且 `broker_host` → 直接 `main/remote`
- 否则 → `onboarding/scan`

## 6. Screen-by-Screen

### 6.1 SplashScreen
- 极简：OPTIC logo + 加载圈
- 200ms 内完成路由判断
- 无 user interaction

### 6.2 Onboarding · ScanScreen
- 顶部 H1 "找到你的 OPTIC HUD"
- M3 LinearProgressIndicator (indeterminate)
- 扫描 5s，列出所有 `name == "OPTIC HUD"` 设备
- 多个时显 RSSI 排序，让用户选最近的
- 点击 → connect → 成功跳 `wifi_picker`，失败显 Snackbar
- "重新扫描" FAB

### 6.3 Onboarding · WifiPickerScreen
- 顶部输入 broker host（默认 qsm368 ip 自动填，可改）+ port 1883
- 触发 write `wifi_scan` 0x01
- 订阅 `wifi_scan` notify 流 → LazyColumn 渲染列表
- 每项：SSID（左） + RSSI 信号条（右） + 加锁图标（有 sec）
- 点击 → 弹底部 BottomSheet 输 PSK（明文显，眼睛切换隐藏）
- 确认 → write `wifi_config` JSON → 跳 `apply`

### 6.4 Onboarding · ApplyScreen
- 中央大 M3 CircularProgressIndicator 配自定义动画
- 旁边 LinearProgressIndicator 4 段：
  1. 正在连接 Wi-Fi（监听 status notify wifi.state=connecting）
  2. Wi-Fi 已连接 ✓
  3. 正在连接 MQTT
  4. MQTT 已连接 ✓
- 失败任一步：红色错误卡 + "返回" 按钮回上一步
- 全成功：1s 后 navigate `main/remote`，DataStore 写 `last_a7z_addr` + broker

### 6.5 Main · RemoteScreen
- 顶部 StatusChip：BLE 🟢 + MQTT 🟢（或灰）
- 5 大屏按钮：网格 2×3（最后一个 span 2），含 icon + label
- 底部三按钮：← Prev / ⏸ Pause / → Next，超大触摸目标
- 点按钮 → BLE Write 1 byte
- 长按 5 屏按钮 → ripple + haptic
- 断 BLE → 黄色 banner "正在重连"
- 进入页面时若 BLE 未连 → 自动 reconnect 上次 addr

### 6.6 Main · DevicesScreen
- snapshot.devices 按 room 分组
- 每 group 一个 M3 Card，内含 LazyColumn 设备
- Device row：icon + name + value+unit + on/off 状态点
- 点击 → 推 DeviceDetailScreen
- 顶部 PullRefresh → publish optic/cmd/refresh 请求 snapshot

### 6.7 Main · DeviceDetailScreen
- 全屏设备只读视图（MVP 不下控制）
- 大数值显示（hero numeric M3 displayLarge）
- extra 字段 grid（色温/功率/...）
- 顶栏返回箭头

### 6.8 Main · ScenesScreen
- snapshot.scene.available 渲染场景卡片网格 2 列
- 当前激活场景卡有 M3 OutlinedCard + accent border + "当前" badge
- 点其它卡 → 弹 ModalBottomSheet 确认 "切换到 X？" 
- 确认 → publish optic/cmd/scene `{set:"X"}` → 顶部 LinearProgressIndicator 显示 "正在切换..." 直到 snapshot.scene.switching_to=null

### 6.9 Main · AlertsScreen
- snapshot.security.alerts 倒序时间轴
- 每条 alert：color stripe（warn 黄 / danger 红） + device name + msg + 相对时间
- 点击 → 跳对应设备 DeviceDetailScreen

### 6.10 SettingsScreen
- "重新配网" → 跳 onboarding/scan（保留旧配置直到成功）
- "MQTT broker" 可编辑（host + port）→ 保存后 disconnect/reconnect
- "BLE 已配对设备" 显当前 + 解除按钮
- "通知" 开关
- "前台服务" 开关
- "日志" 查看最近 100 行（Logcat 自带）
- "关于" 版本号 + GitHub

## 7. Data Layer

### 7.1 BleRepository

```kotlin
class BleRepository(private val ctx: Context) {
    private val scanner = ctx.getSystemService<BluetoothManager>()!!.adapter.bluetoothLeScanner

    val scanResults: Flow<List<ScanResult>> = callbackFlow { /* ScanCallback adapter */ }

    suspend fun connect(addr: String): Result<BleGattClient>
    suspend fun disconnect()

    val cmdChar: BleCharacteristic           // 1-byte write
    val wifiScanChar: BleCharacteristic       // write + notify
    val wifiConfigChar: BleCharacteristic     // write
    val statusChar: BleCharacteristic         // read + notify

    val provisionStatus: StateFlow<ProvisionStatus?>
}
```

### 7.2 MqttRepository

```kotlin
class MqttRepository(
    private val prefs: AppPrefs,
    scope: CoroutineScope,
) {
    private val client = MqttClient.builder().useMqttVersion5().build()
    val state: StateFlow<MqttConnectionState> = ...
    val snapshot: StateFlow<OpticState?> = ...           // last snapshot
    private val patcher = DeltaPatcher()
    init {
        scope.launch {
            prefs.brokerHost.collectLatest { host ->
                client.disconnect()
                client.toAsync().connect()
                client.subscribe("optic/snapshot") { msg -> updateSnapshot(parse(msg.payload)) }
                client.subscribe("optic/delta")    { msg -> applyDelta(parse(msg.payload)) }
            }
        }
    }
    suspend fun publishSceneCmd(name: String): Result<Unit>
}
```

### 7.3 OpticController

```kotlin
class OpticController(val ble: BleRepository, val mqtt: MqttRepository) {
    // HUD remote (BLE)
    suspend fun next()   = ble.cmdChar.writeWithoutResponse(byteArrayOf(0x01))
    suspend fun prev()   = ble.cmdChar.writeWithoutResponse(byteArrayOf(0x00))
    suspend fun jump(idx: Int) = ble.cmdChar.writeWithoutResponse(byteArrayOf((0x10 + idx).toByte()))
    // ... etc.

    // Provisioning (BLE)
    suspend fun triggerWifiScan() = ble.wifiScanChar.writeWithoutResponse(byteArrayOf(0x01))
    val scannedWifi: Flow<WifiNetwork> = ble.wifiScanChar.notifications.mapNotNull { decode(it) }
    suspend fun applyConfig(cfg: ProvisionConfig) = ble.wifiConfigChar.write(json(cfg).toByteArray())

    // Sync (MQTT)
    val state: StateFlow<OpticState?> = mqtt.snapshot
    suspend fun switchScene(name: String) = mqtt.publishSceneCmd(name)
}
```

## 8. State Management

ViewModel per screen, `OpticController` shared via Activity scope（暴露为 `LocalOpticController.current`）。

**关键 flows**
- `BleStatus`: disconnected | connecting | connected (addr, mtu)
- `MqttStatus`: disconnected | connecting | connected (broker, latency)
- `OpticState?`: 最新 snapshot
- `ProvisionStatus?`: 来自 BLE status notify

UI 一律 `collectAsStateWithLifecycle()`。

## 9. Permissions（manifest + runtime grants）

```xml
<uses-permission android:name="android.permission.BLUETOOTH_SCAN" android:usesPermissionFlags="neverForLocation" />
<uses-permission android:name="android.permission.BLUETOOTH_CONNECT" />
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />  <!-- 仍要：BLE scan 强制 -->
<uses-permission android:name="android.permission.NEARBY_WIFI_DEVICES" android:usesPermissionFlags="neverForLocation" />
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
<uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE" />
```

Onboarding 第一步：runtime ask BLUETOOTH_SCAN + ACCESS_FINE_LOCATION。
首次进 Alerts 页或开 Foreground service：runtime ask POST_NOTIFICATIONS。

## 10. Theme

**Color tokens**（`ui/theme/Color.kt`）：
```kotlin
val OpticAccent = Color(0xFF7BE3FF)
val OpticBg = Color(0xFF000000)
val OpticFg = Color(0xFFFFFFFF)
val OpticOk = Color(0xFF7DF5B4)
val OpticWarn = Color(0xFFFFD166)
val OpticDanger = Color(0xFFFF7A7A)
```

**Theme 选择**：
- 默认 OPTIC dark scheme（贴 HUD 风格）
- 设置中可切到 Material You dynamic color（用户喜好）
- 浅色 scheme 也提供但不是默认（M3 强制双 scheme）

**Typography**：
- displayLarge: SF Pro Display 200, -0.04em（hero metrics）
- titleLarge: SF Pro Display 300
- bodyLarge: Inter 400
- labelMedium: JetBrains Mono 500, 0.32em uppercase（数据 label）

**M3 Expressive 用法**：
- `MaterialExpressiveTheme` 包裹
- `ExpressiveLoadingIndicator` 在 Apply 页
- `expressiveSpring` 给场景切换/页面转场

## 11. Build & Distribution

**Project setup**
```
android-app/
├── build.gradle.kts                root, version catalog ref
├── settings.gradle.kts
├── gradle/
│   └── libs.versions.toml          所有 dep 版本集中
├── gradle.properties               kotlin.code.style=official, AGP, JVM=17
└── app/
    ├── build.gradle.kts
    ├── proguard-rules.pro          MQTT/BLE 反混淆 keep
    └── src/main/...
```

**build commands**
```bash
cd android-app
./gradlew assembleDebug              # → app/build/outputs/apk/debug/app-debug.apk
adb install -r app-debug.apk          # 推到手机
```

**signing**
- debug: Android Studio 默认 debug keystore
- release: 生成本地 keystore，存 `~/.android/optic-release.jks`，路径 + 密码走 `gradle.properties` 私有版本

**CI（future work，不在 MVP）**

## 12. Risks & Mitigations

| 风险 | 缓解 |
|---|---|
| Android Studio 没装 | 先列依赖：JDK 17、AS Iguana 2024.1+、SDK 35。一次装齐 |
| BLE 在模拟器上不能测 | 用真机（Pixel 6+ 或任何 Android 15 设备）adb install |
| HiveMQ Kotlin client 大小（~700KB） | R8 shrink + ProGuard rules 启用 |
| M3 Expressive 在国产 ROM 上回退 | 默认走标准 M3 fallback，不依赖 Expressive 才能工作 |
| BLE GATT 在小米/华为 ROM 上有兼容问题 | 测试矩阵包含一台国产 ROM，问题用通用 Android BLE workaround |
| Web Bluetooth remote.html 共存 | 保留 remote.html 不删，作 fallback；Android app 是 first-class |

## 13. Testing

**unit (JVM)**
- `DeltaPatcher` apply JSON Patch op 正确性
- `OpticState` 反序列化覆盖 snapshot schema
- `ProvisionStatus` 解码 BLE notify payload

**instrumented (androidTest)**
- ScanScreen UI test：mock BleRepository 注入假 ScanResult → 列表渲染
- ApplyScreen state machine：mock ProvisionStatus flow 推进 → UI 进度正确

**手测**
- 真机 + A7Z 走完整 onboarding 一遍
- 真机 + qsm368 broker → 看 snapshot 渲染
- 强拔网 / 关蓝牙 → 断线 UI 显示正常

## 14. Open Questions

- 是否 day-1 就要 Foreground service？（user 接受电耗为代价换 alert 推送即时性）
- M3 Expressive 实际可用度（Android 15 SDK 35 上是否成熟）
- BLE addr 跨手机重启会变（randomized）— 是否需要按 device name 重连而非 MAC？

## 15. Future Work

- iOS 版（KMP + Compose Multiplatform）
- 设备级直控（依赖 spec ① 加 `optic/cmd/devices/{id}`）
- 多家庭/多 A7Z 切换
- Widget / Quick Settings tile
- Voice intent（"Hey Google, 切到影院模式" via App Action）
- 上 Play Store
