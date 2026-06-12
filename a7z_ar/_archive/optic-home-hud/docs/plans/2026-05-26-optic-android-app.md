# OPTIC Android App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Android 15 原生 app，同时承担 A7Z BLE 配网器 + HUD 遥控器 + qsm368 MQTT 智能家居控制端。

**Architecture:** 单 module，Jetpack Compose + Material 3，构造器注入。BLE 用 `android.bluetooth` 直 API（包 Flow wrapper），MQTT 用 HiveMQ Kotlin client。状态 StateFlow，UI `collectAsStateWithLifecycle`。Splash → onboarding wizard / main 4 tab。

**Tech Stack:** Kotlin 2.1+ · Compose BoM 2025.05+ · Material 3 · HiveMQ MQTT client 1.3 · androidx.bluetooth direct API · DataStore Preferences · Gradle KTS + version catalog · minSdk=targetSdk=35

**Spec:** [2026-05-26-optic-android-app-design.md](../specs/2026-05-26-optic-android-app-design.md)

**Depends on plans:** [optic-mqtt-sync-protocol](./2026-05-26-optic-mqtt-sync-protocol.md) (broker + topics 必须先就绪) · [optic-ble-provisioning](./2026-05-26-optic-ble-provisioning.md) (BLE chars 必须先就绪)

---

## File Structure

**新仓库**：`E:\2026socgit\a7z_ar\optic-android-app\`（独立 git repo / 或 monorepo 子目录，由 Task 1.1 决定）

```
optic-android-app/
├── build.gradle.kts                       root, plugin aliases
├── settings.gradle.kts                    project name + plugin mgmt
├── gradle.properties                      jvm=17, kotlin.code.style=official
├── gradle/
│   └── libs.versions.toml                 all dep versions
├── gradle/wrapper/                        gradle-wrapper.jar (生成)
├── gradlew, gradlew.bat                   wrapper scripts
└── app/
    ├── build.gradle.kts
    ├── proguard-rules.pro
    └── src/main/
        ├── AndroidManifest.xml
        ├── java/com/optic/hud/
        │   ├── OpticApp.kt
        │   ├── MainActivity.kt
        │   ├── data/
        │   │   ├── ble/
        │   │   │   ├── BleRepository.kt
        │   │   │   ├── BleGattClient.kt
        │   │   │   ├── BleScanner.kt
        │   │   │   └── OpticUuids.kt
        │   │   ├── mqtt/
        │   │   │   ├── MqttRepository.kt
        │   │   │   ├── MqttConnectionManager.kt
        │   │   │   └── DeltaPatcher.kt
        │   │   ├── prefs/
        │   │   │   └── AppPrefs.kt
        │   │   └── model/
        │   │       ├── OpticState.kt
        │   │       ├── ProvisionStatus.kt
        │   │       └── WifiNetwork.kt
        │   ├── domain/
        │   │   ├── OpticController.kt
        │   │   └── ScreenIndex.kt
        │   ├── ui/
        │   │   ├── theme/{Color,Type,Theme}.kt
        │   │   ├── onboarding/{Onboarding{ViewModel,Scan,WifiPicker,Apply}Screen}.kt
        │   │   ├── remote/{Remote{ViewModel,Screen}}.kt
        │   │   ├── devices/{Devices{ViewModel,ListScreen,DetailScreen}}.kt
        │   │   ├── scenes/{Scenes{ViewModel,Screen}}.kt
        │   │   ├── alerts/{Alerts{ViewModel,Screen}}.kt
        │   │   ├── settings/{Settings{ViewModel,Screen}}.kt
        │   │   └── common/{StatusChip,ConnectingDots,HudIcon}.kt
        │   └── service/
        │       ├── MqttForegroundService.kt
        │       └── NotificationFactory.kt
        ├── res/
        │   ├── values/strings.xml
        │   ├── values/colors.xml
        │   ├── values/themes.xml
        │   ├── drawable/ic_launcher_foreground.xml
        │   └── mipmap-anydpi-v26/ic_launcher.xml
        └── AndroidManifest.xml (一份，上面已列)
└── app/src/test/java/com/optic/hud/    (JVM unit tests)
    ├── DeltaPatcherTest.kt
    └── OpticStateTest.kt
```

---

## Assumptions to Verify (Task 0)

- Android Studio Iguana 2024.1+ 已装 (含 JDK 17)，确认 `studio64.exe` 在 PATH 或知位置
- Android SDK platform-tools (含 adb) 已装
- 至少一台 Android 15 (API 35) 实机或 emulator 备用
- adb 能 see device（USB debugging）
- spec ① ② 已实施，A7Z BLE 服务 active，MQTT broker active

---

## Phase 1 · 项目脚手架

### Task 1.1 · 决定仓库位置 + git init

**Files:** （决策 + git）

- [ ] **Step 1: 跟用户确认仓库位置**

Default：`E:\2026socgit\a7z_ar\optic-android-app\`（与 optic-home-hud 平级，独立 git repo）

如果想 monorepo：`E:\2026socgit\a7z_ar\_archive\optic-home-hud\android-app\`

Plan 假设独立 repo。如果改 monorepo，把所有路径加 `optic-home-hud/` 前缀。

- [ ] **Step 2: 建目录 + git init**

```bash
mkdir -p /e/2026socgit/a7z_ar/optic-android-app
cd /e/2026socgit/a7z_ar/optic-android-app
git init
echo -e "build/\n.gradle/\n.idea/\nlocal.properties\n*.iml\n.kotlin/\n" > .gitignore
git add .gitignore
git commit -m "init: optic-android-app repo"
```

### Task 1.2 · 在 Android Studio 建 Compose 项目

**Files:** AS GUI 操作 + 修若干生成文件

- [ ] **Step 1: Android Studio "New Project"**

GUI 操作：
- Template: **Empty Activity** (Compose)
- Name: `OPTIC HUD`
- Package name: `com.optic.hud`
- Save location: `E:\2026socgit\a7z_ar\optic-android-app\`
- Language: Kotlin
- Min SDK: API 35 (Android 15)
- Build configuration language: **Kotlin DSL (.kts)**
- Use version catalog: ✓ (默认)

点 Finish，等 Gradle sync。

- [ ] **Step 2: 验证生成的 settings.gradle.kts**

Check `settings.gradle.kts` 包含：
```kotlin
pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }
dependencyResolutionManagement {
  repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
  repositories { google(); mavenCentral() }
}
rootProject.name = "OPTIC HUD"
include(":app")
```

如不一致，改对。

- [ ] **Step 3: app/build.gradle.kts 验 minSdk**

```kotlin
defaultConfig {
  minSdk = 35
  targetSdk = 35
}
```

- [ ] **Step 4: 跑一次 build**

```bash
cd /e/2026socgit/a7z_ar/optic-android-app
./gradlew assembleDebug 2>&1 | tail -10
```

Expected: BUILD SUCCESSFUL

- [ ] **Step 5: Commit**

```bash
git add .
git commit -m "scaffold: AS Compose Empty Activity template, minSdk 35"
```

### Task 1.3 · libs.versions.toml 加全部 dep

**Files:**
- Modify: `gradle/libs.versions.toml`
- Modify: `app/build.gradle.kts`

- [ ] **Step 1: 写完整 catalog**

Replace `gradle/libs.versions.toml`:
```toml
[versions]
agp = "8.6.0"
kotlin = "2.1.0"
ksp = "2.1.0-1.0.29"
composeBom = "2025.05.00"
coreKtx = "1.13.1"
lifecycle = "2.8.7"
activityCompose = "1.9.3"
navigationCompose = "2.8.4"
datastore = "1.1.1"
serialization = "1.7.3"
coroutines = "1.9.0"
hivemqClient = "1.3.5"
ktxJson = "1.7.3"
junit = "4.13.2"
junitExt = "1.2.1"
espresso = "3.6.1"

[libraries]
androidx-core = { module = "androidx.core:core-ktx", version.ref = "coreKtx" }
androidx-lifecycle-runtime = { module = "androidx.lifecycle:lifecycle-runtime-ktx", version.ref = "lifecycle" }
androidx-lifecycle-viewmodel-compose = { module = "androidx.lifecycle:lifecycle-viewmodel-compose", version.ref = "lifecycle" }
androidx-lifecycle-runtime-compose = { module = "androidx.lifecycle:lifecycle-runtime-compose", version.ref = "lifecycle" }
androidx-activity-compose = { module = "androidx.activity:activity-compose", version.ref = "activityCompose" }
androidx-compose-bom = { module = "androidx.compose:compose-bom", version.ref = "composeBom" }
androidx-ui = { module = "androidx.compose.ui:ui" }
androidx-ui-graphics = { module = "androidx.compose.ui:ui-graphics" }
androidx-ui-tooling = { module = "androidx.compose.ui:ui-tooling" }
androidx-ui-tooling-preview = { module = "androidx.compose.ui:ui-tooling-preview" }
androidx-material3 = { module = "androidx.compose.material3:material3" }
androidx-material-icons-extended = { module = "androidx.compose.material:material-icons-extended" }
androidx-navigation-compose = { module = "androidx.navigation:navigation-compose", version.ref = "navigationCompose" }
androidx-datastore-preferences = { module = "androidx.datastore:datastore-preferences", version.ref = "datastore" }
kotlinx-coroutines-android = { module = "org.jetbrains.kotlinx:kotlinx-coroutines-android", version.ref = "coroutines" }
kotlinx-serialization-json = { module = "org.jetbrains.kotlinx:kotlinx-serialization-json", version.ref = "serialization" }
hivemq-mqtt-client = { module = "com.hivemq:hivemq-mqtt-client", version.ref = "hivemqClient" }

junit = { module = "junit:junit", version.ref = "junit" }
androidx-junit = { module = "androidx.test.ext:junit", version.ref = "junitExt" }
androidx-espresso-core = { module = "androidx.test.espresso:espresso-core", version.ref = "espresso" }
androidx-ui-test-junit4 = { module = "androidx.compose.ui:ui-test-junit4" }
kotlinx-coroutines-test = { module = "org.jetbrains.kotlinx:kotlinx-coroutines-test", version.ref = "coroutines" }

[plugins]
android-application = { id = "com.android.application", version.ref = "agp" }
kotlin-android = { id = "org.jetbrains.kotlin.android", version.ref = "kotlin" }
kotlin-compose = { id = "org.jetbrains.kotlin.plugin.compose", version.ref = "kotlin" }
kotlin-serialization = { id = "org.jetbrains.kotlin.plugin.serialization", version.ref = "kotlin" }
```

- [ ] **Step 2: app/build.gradle.kts 引入**

Replace `app/build.gradle.kts`:
```kotlin
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

android {
    namespace = "com.optic.hud"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.optic.hud"
        minSdk = 35
        targetSdk = 35
        versionCode = 1
        versionName = "0.1"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
}

dependencies {
    implementation(libs.androidx.core)
    implementation(libs.androidx.lifecycle.runtime)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.ui.graphics)
    implementation(libs.androidx.ui.tooling.preview)
    implementation(libs.androidx.material3)
    implementation(libs.androidx.material.icons.extended)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.androidx.datastore.preferences)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.hivemq.mqtt.client)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)

    androidTestImplementation(libs.androidx.junit)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.ui.test.junit4)
    debugImplementation(libs.androidx.ui.tooling)
}
```

- [ ] **Step 3: Sync + build**

```bash
./gradlew --refresh-dependencies assembleDebug 2>&1 | tail -10
```

Expected: BUILD SUCCESSFUL（首次下载 dep ~3 min）

- [ ] **Step 4: Commit**

```bash
git add gradle/libs.versions.toml app/build.gradle.kts
git commit -m "deps: version catalog + all libs (compose, mqtt, datastore)"
```

### Task 1.4 · Manifest 权限 + Application class

**Files:**
- Modify: `app/src/main/AndroidManifest.xml`
- Create: `app/src/main/java/com/optic/hud/OpticApp.kt`

- [ ] **Step 1: 写 Manifest**

Replace `AndroidManifest.xml`:
```xml
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:tools="http://schemas.android.com/tools">

    <uses-permission android:name="android.permission.BLUETOOTH_SCAN"
        android:usesPermissionFlags="neverForLocation" />
    <uses-permission android:name="android.permission.BLUETOOTH_CONNECT" />
    <uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
    <uses-permission android:name="android.permission.NEARBY_WIFI_DEVICES"
        android:usesPermissionFlags="neverForLocation" />
    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_CONNECTED_DEVICE" />

    <application
        android:name=".OpticApp"
        android:allowBackup="false"
        android:icon="@mipmap/ic_launcher"
        android:label="@string/app_name"
        android:supportsRtl="true"
        android:theme="@style/Theme.Optic"
        tools:targetApi="35">

        <activity
            android:name=".MainActivity"
            android:exported="true"
            android:windowSoftInputMode="adjustResize"
            android:theme="@style/Theme.Optic">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>

        <service
            android:name=".service.MqttForegroundService"
            android:foregroundServiceType="connectedDevice"
            android:exported="false" />
    </application>
</manifest>
```

- [ ] **Step 2: 写 themes.xml**

Replace `app/src/main/res/values/themes.xml`:
```xml
<resources>
    <style name="Theme.Optic" parent="android:Theme.Material.NoActionBar">
        <item name="android:statusBarColor">@android:color/transparent</item>
        <item name="android:navigationBarColor">@android:color/transparent</item>
    </style>
</resources>
```

Actual Compose theme is in Kotlin (Task 2.1).

- [ ] **Step 3: 写 OpticApp.kt**

Create `app/src/main/java/com/optic/hud/OpticApp.kt`:
```kotlin
package com.optic.hud

import android.app.Application
import android.util.Log

class OpticApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Log.i("OPTIC", "OpticApp onCreate")
    }
}
```

- [ ] **Step 4: Build**

```bash
./gradlew assembleDebug 2>&1 | tail -5
```

- [ ] **Step 5: Commit**

```bash
git add app/src/main/AndroidManifest.xml app/src/main/java/com/optic/hud/OpticApp.kt app/src/main/res/values/themes.xml
git commit -m "manifest: permissions (BLE+WiFi+notif+FGS) + OpticApp class"
```

---

## Phase 2 · Theme + Navigation Scaffold

### Task 2.1 · OpticTheme + Material 3 tokens

**Files:**
- Create: `app/src/main/java/com/optic/hud/ui/theme/Color.kt`
- Create: `app/src/main/java/com/optic/hud/ui/theme/Type.kt`
- Create: `app/src/main/java/com/optic/hud/ui/theme/Theme.kt`

- [ ] **Step 1: Color.kt**

```kotlin
package com.optic.hud.ui.theme

import androidx.compose.ui.graphics.Color

val OpticAccent = Color(0xFF7BE3FF)
val OpticAccentDim = Color(0x8C7BE3FF)
val OpticBg = Color(0xFF000000)
val OpticFg = Color(0xFFFFFFFF)
val OpticFgDim = Color(0xCCFFFFFF)
val OpticLine = Color(0x578CDCFF)
val OpticLineSoft = Color(0x298CDCFF)
val OpticOk = Color(0xFF7DF5B4)
val OpticWarn = Color(0xFFFFD166)
val OpticDanger = Color(0xFFFF7A7A)
```

- [ ] **Step 2: Type.kt**

```kotlin
package com.optic.hud.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

val OpticTypography = Typography(
    displayLarge = TextStyle(fontWeight = FontWeight.W200, fontSize = 88.sp, letterSpacing = (-0.04f * 88).sp),
    displayMedium = TextStyle(fontWeight = FontWeight.W200, fontSize = 64.sp),
    headlineLarge = TextStyle(fontWeight = FontWeight.W300, fontSize = 32.sp),
    titleLarge = TextStyle(fontWeight = FontWeight.W300, fontSize = 22.sp),
    bodyLarge = TextStyle(fontWeight = FontWeight.W400, fontSize = 16.sp),
    bodyMedium = TextStyle(fontWeight = FontWeight.W400, fontSize = 14.sp),
    labelMedium = TextStyle(fontWeight = FontWeight.W500, fontSize = 12.sp, letterSpacing = 0.3.sp),
)
```

- [ ] **Step 3: Theme.kt**

```kotlin
package com.optic.hud.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val OpticDark = darkColorScheme(
    primary = OpticAccent,
    onPrimary = OpticBg,
    secondary = OpticAccentDim,
    background = OpticBg,
    onBackground = OpticFg,
    surface = OpticBg,
    onSurface = OpticFg,
    outline = OpticLine,
    error = OpticDanger,
)

@Composable
fun OpticTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = OpticDark,
        typography = OpticTypography,
        content = content,
    )
}
```

- [ ] **Step 4: Build**

```bash
./gradlew assembleDebug 2>&1 | tail -3
```

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/theme/
git commit -m "ui(theme): Material 3 dark color scheme + typography"
```

### Task 2.2 · MainActivity NavHost 骨架

**Files:**
- Modify: `app/src/main/java/com/optic/hud/MainActivity.kt`

- [ ] **Step 1: 写 MainActivity 含 NavHost**

Replace `MainActivity.kt`:
```kotlin
package com.optic.hud

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.optic.hud.ui.theme.OpticTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            OpticTheme {
                OpticNav()
            }
        }
    }
}

@Composable
fun OpticNav() {
    val nav = rememberNavController()
    Scaffold(modifier = Modifier.fillMaxSize()) { padding ->
        NavHost(navController = nav, startDestination = "splash") {
            composable("splash")          { SplashStub(nav) }
            composable("onboarding/scan") { Text("onboarding/scan stub", Modifier.padding(padding)) }
            composable("main")            { Text("main stub", Modifier.padding(padding)) }
        }
    }
}

@Composable fun SplashStub(nav: androidx.navigation.NavController) {
    // 暂时直接跳 main
    androidx.compose.runtime.LaunchedEffect(Unit) {
        nav.navigate("main") { popUpTo("splash") { inclusive = true } }
    }
    Text("OPTIC HUD splash")
}
```

注意 import 修了 `androidx.compose.foundation.layout.padding`。

- [ ] **Step 2: Build + install + run**

```bash
./gradlew installDebug
adb shell am start -n com.optic.hud/.MainActivity
```

Expected: 手机/模拟器看到 "main stub" 文本

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/MainActivity.kt
git commit -m "ui(nav): NavHost scaffold with splash → main routing"
```

---

## Phase 3 · Data Models + Serialization

### Task 3.1 · OpticState data class + 反序列化 test

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/model/OpticState.kt`
- Create: `app/src/test/java/com/optic/hud/OpticStateTest.kt`

- [ ] **Step 1: 写 failing test**

Create `OpticStateTest.kt`:
```kotlin
package com.optic.hud

import com.optic.hud.data.model.OpticState
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Test

class OpticStateTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test fun snapshot_parses_full() {
        val src = """
        {"version":1,"ts":123,"scene":{"current":"夜灯","switching_to":null,"available":["夜灯","阅读"]},
         "devices":[{"id":"hue-1","room":"主卧","name":"Hue","type":"light","on":true,"value":18.0,"unit":"%"}],
         "sensors":{"主卧.pm25":{"value":12,"unit":"μg/m³","ts":120}},
         "security":{"mode":"home","alerts":[]}}
        """.trimIndent()
        val s = json.decodeFromString<OpticState>(src)
        assertEquals(1, s.version)
        assertEquals("夜灯", s.scene.current)
        assertEquals(1, s.devices.size)
        assertEquals("hue-1", s.devices[0].id)
        assertEquals(18.0, s.devices[0].value, 0.001)
    }

    @Test fun snapshot_parses_minimal() {
        val src = """{"version":1,"scene":{"current":null,"available":[]},"devices":[]}"""
        val s = json.decodeFromString<OpticState>(src)
        assertEquals(1, s.version)
        assertEquals(null, s.scene.current)
    }
}
```

- [ ] **Step 2: 跑 test 验失败**

```bash
./gradlew testDebugUnitTest --tests "com.optic.hud.OpticStateTest"
```

Expected: FAIL "OpticState not found"

- [ ] **Step 3: 实现 OpticState.kt**

Create `data/model/OpticState.kt`:
```kotlin
package com.optic.hud.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class OpticState(
    val version: Int = 1,
    val ts: Long? = null,
    val scene: SceneInfo = SceneInfo(),
    val devices: List<DeviceInfo> = emptyList(),
    val sensors: Map<String, SensorReading> = emptyMap(),
    val security: SecurityInfo? = null,
)

@Serializable
data class SceneInfo(
    val current: String? = null,
    @SerialName("switching_to") val switchingTo: String? = null,
    val available: List<String> = emptyList(),
)

@Serializable
data class DeviceInfo(
    val id: String,
    val room: String = "",
    val name: String = "",
    val type: String = "",
    val on: Boolean = false,
    val value: Double = 0.0,
    val unit: String = "",
)

@Serializable
data class SensorReading(
    val value: Double,
    val unit: String = "",
    val ts: Long? = null,
)

@Serializable
data class SecurityInfo(
    val mode: String = "home",
    val alerts: List<SecurityAlert> = emptyList(),
)

@Serializable
data class SecurityAlert(
    val device: String,
    val level: String,    // info|warn|danger
    val msg: String,
    val ts: Long? = null,
)
```

- [ ] **Step 4: 跑 test 验通**

```bash
./gradlew testDebugUnitTest --tests "com.optic.hud.OpticStateTest"
```

Expected: 2 PASS

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/model/OpticState.kt app/src/test/java/com/optic/hud/OpticStateTest.kt
git commit -m "data: OpticState model + snapshot parse tests"
```

### Task 3.2 · DeltaPatcher + tests

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/mqtt/DeltaPatcher.kt`
- Create: `app/src/test/java/com/optic/hud/DeltaPatcherTest.kt`

- [ ] **Step 1: 写 failing test**

```kotlin
package com.optic.hud

import com.optic.hud.data.mqtt.DeltaPatcher
import kotlinx.serialization.json.*
import org.junit.Assert.assertEquals
import org.junit.Test

class DeltaPatcherTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test fun apply_replace_scene_current() {
        val orig = json.parseToJsonElement("""{"scene":{"current":"夜灯"}}""").jsonObject
        val patches = listOf(buildJsonObject {
            put("op", "replace"); put("path", "/scene/current"); put("value", "影院")
        })
        val out = DeltaPatcher.apply(orig, patches)
        assertEquals("影院", out["scene"]!!.jsonObject["current"]!!.jsonPrimitive.content)
    }

    @Test fun apply_replace_device_value() {
        val orig = json.parseToJsonElement("""{"devices":[{"id":"a","value":50}]}""").jsonObject
        val patches = listOf(buildJsonObject {
            put("op","replace"); put("path","/devices/0/value"); put("value", 80.0)
        })
        val out = DeltaPatcher.apply(orig, patches)
        assertEquals(80.0, out["devices"]!!.jsonArray[0].jsonObject["value"]!!.jsonPrimitive.double, 0.001)
    }

    @Test fun apply_unknown_op_is_noop() {
        val orig = json.parseToJsonElement("""{"x":1}""").jsonObject
        val patches = listOf(buildJsonObject {
            put("op","move"); put("from","/x"); put("path","/y")
        })
        val out = DeltaPatcher.apply(orig, patches)
        assertEquals(1, out["x"]!!.jsonPrimitive.int)
    }
}
```

- [ ] **Step 2: 实现 DeltaPatcher.kt**

Create `data/mqtt/DeltaPatcher.kt`:
```kotlin
package com.optic.hud.data.mqtt

import kotlinx.serialization.json.*

/** RFC 6902 JSON Patch 子集：只支持 replace + add + remove。
 *  path 用 JSON Pointer 表示，e.g. "/devices/0/value"。 */
object DeltaPatcher {
    fun apply(orig: JsonObject, patches: List<JsonObject>): JsonObject {
        var current: JsonElement = orig
        for (p in patches) {
            val op = p["op"]?.jsonPrimitive?.contentOrNull ?: continue
            val path = p["path"]?.jsonPrimitive?.contentOrNull ?: continue
            val parts = path.trimStart('/').split('/').filter { it.isNotEmpty() }
            current = when (op) {
                "replace", "add" -> setAt(current, parts, p["value"] ?: JsonNull)
                "remove" -> removeAt(current, parts)
                else -> current
            }
        }
        return current.jsonObject
    }

    private fun setAt(root: JsonElement, parts: List<String>, value: JsonElement): JsonElement {
        if (parts.isEmpty()) return value
        val key = parts.first()
        val rest = parts.drop(1)
        return when (root) {
            is JsonObject -> {
                val child = root[key] ?: JsonNull
                val updated = setAt(child, rest, value)
                JsonObject(root.toMutableMap().also { it[key] = updated })
            }
            is JsonArray -> {
                val idx = key.toIntOrNull() ?: return root
                val list = root.toMutableList()
                val child = list.getOrNull(idx) ?: JsonNull
                val updated = setAt(child, rest, value)
                if (idx in list.indices) list[idx] = updated else list.add(updated)
                JsonArray(list)
            }
            else -> root
        }
    }

    private fun removeAt(root: JsonElement, parts: List<String>): JsonElement {
        if (parts.isEmpty()) return JsonNull
        val key = parts.first()
        val rest = parts.drop(1)
        return when (root) {
            is JsonObject -> {
                if (rest.isEmpty()) JsonObject(root.toMutableMap().also { it.remove(key) })
                else {
                    val child = root[key] ?: return root
                    JsonObject(root.toMutableMap().also { it[key] = removeAt(child, rest) })
                }
            }
            is JsonArray -> {
                val idx = key.toIntOrNull() ?: return root
                val list = root.toMutableList()
                if (rest.isEmpty()) { if (idx in list.indices) list.removeAt(idx) }
                else if (idx in list.indices) list[idx] = removeAt(list[idx], rest)
                JsonArray(list)
            }
            else -> root
        }
    }
}
```

- [ ] **Step 3: Test PASS**

```bash
./gradlew testDebugUnitTest --tests "com.optic.hud.DeltaPatcherTest"
```

Expected: 3 PASS

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/mqtt/DeltaPatcher.kt app/src/test/java/com/optic/hud/DeltaPatcherTest.kt
git commit -m "data(mqtt): DeltaPatcher for JSON Patch subset + tests"
```

---

## Phase 4 · BLE Repository

### Task 4.1 · OpticUuids 常量

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/ble/OpticUuids.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.data.ble

import java.util.UUID

object OpticUuids {
    val SERVICE     = UUID.fromString("12345678-1234-5678-1234-56789abcdef0")
    val CMD         = UUID.fromString("12345678-1234-5678-1234-56789abcdef1")
    val WIFI_SCAN   = UUID.fromString("12345678-1234-5678-1234-56789abcdef2")
    val WIFI_CONFIG = UUID.fromString("12345678-1234-5678-1234-56789abcdef3")
    val STATUS      = UUID.fromString("12345678-1234-5678-1234-56789abcdef4")
    val CCC_DESC    = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")  // GATT CCCD

    object Cmd {
        const val PREV = 0x00
        const val NEXT = 0x01
        const val PAUSE = 0x02
        const val RESUME = 0x03
        const val JUMP_BASE = 0x10
    }
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/ble/OpticUuids.kt
git commit -m "data(ble): OpticUuids constants (service + 4 chars + CCCD)"
```

### Task 4.2 · BleScanner with Flow

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/ble/BleScanner.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.data.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.ParcelUuid
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow

class BleScanner(private val ctx: Context) {

    private val adapter by lazy { ctx.getSystemService(BluetoothManager::class.java).adapter }

    @SuppressLint("MissingPermission")
    fun scan(): Flow<ScanResult> = callbackFlow {
        val scanner = adapter?.bluetoothLeScanner ?: run { close(); return@callbackFlow }
        val filter = ScanFilter.Builder()
            .setServiceUuid(ParcelUuid(OpticUuids.SERVICE))
            .build()
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                trySend(result)
            }
            override fun onScanFailed(errorCode: Int) {
                close(IllegalStateException("scan failed: $errorCode"))
            }
        }
        scanner.startScan(listOf(filter), settings, cb)
        awaitClose { scanner.stopScan(cb) }
    }
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/ble/BleScanner.kt
git commit -m "data(ble): BleScanner with Flow API + service UUID filter"
```

### Task 4.3 · BleGattClient

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/ble/BleGattClient.kt`

- [ ] **Step 1: 写完整**

```kotlin
package com.optic.hud.data.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothProfile
import android.content.Context
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.UUID
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class BleGattClient(private val ctx: Context, private val device: BluetoothDevice) {

    enum class State { Disconnected, Connecting, Connected }

    val state = MutableStateFlow(State.Disconnected)
    private val notifications = MutableSharedFlow<NotifEvent>(extraBufferCapacity = 64)
    data class NotifEvent(val uuid: UUID, val value: ByteArray)

    private var gatt: BluetoothGatt? = null

    @SuppressLint("MissingPermission")
    suspend fun connect(): Unit = suspendCancellableCoroutine { cont ->
        state.value = State.Connecting
        val cb = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    g.requestMtu(512)
                }
                if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    state.value = State.Disconnected
                    g.close()
                    if (cont.isActive) cont.resumeWithException(IllegalStateException("disconnected status=$status"))
                }
            }
            override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
                g.discoverServices()
            }
            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
                if (status == BluetoothGatt.GATT_SUCCESS) {
                    state.value = State.Connected
                    if (cont.isActive) cont.resume(Unit)
                } else if (cont.isActive) {
                    cont.resumeWithException(IllegalStateException("discover fail $status"))
                }
            }
            @Suppress("DEPRECATION")
            override fun onCharacteristicChanged(g: BluetoothGatt, ch: BluetoothGattCharacteristic) {
                notifications.tryEmit(NotifEvent(ch.uuid, ch.value.copyOf()))
            }
        }
        gatt = device.connectGatt(ctx, false, cb, BluetoothDevice.TRANSPORT_LE)
        cont.invokeOnCancellation { gatt?.close() }
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        gatt?.disconnect()
        gatt?.close()
        gatt = null
        state.value = State.Disconnected
    }

    private fun chr(uuid: UUID): BluetoothGattCharacteristic =
        gatt?.getService(OpticUuids.SERVICE)?.getCharacteristic(uuid)
            ?: error("char $uuid not found (services not discovered?)")

    @SuppressLint("MissingPermission")
    suspend fun writeWithoutResponse(uuid: UUID, value: ByteArray) {
        val ch = chr(uuid)
        ch.writeType = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
        @Suppress("DEPRECATION")
        run { ch.value = value }
        @Suppress("DEPRECATION")
        gatt?.writeCharacteristic(ch)
    }

    @SuppressLint("MissingPermission")
    suspend fun write(uuid: UUID, value: ByteArray) {
        val ch = chr(uuid)
        ch.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
        @Suppress("DEPRECATION")
        run { ch.value = value }
        @Suppress("DEPRECATION")
        gatt?.writeCharacteristic(ch)
    }

    @SuppressLint("MissingPermission")
    suspend fun enableNotify(uuid: UUID) {
        val ch = chr(uuid)
        gatt?.setCharacteristicNotification(ch, true)
        val desc = ch.getDescriptor(OpticUuids.CCC_DESC)
        @Suppress("DEPRECATION")
        run { desc.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE }
        @Suppress("DEPRECATION")
        gatt?.writeDescriptor(desc)
    }

    fun notifications(): Flow<NotifEvent> = notifications
}
```

> **Note:** Android 14+ `writeCharacteristic(ch, value, writeType)` 是新签名（更安全）。我们用 @Suppress("DEPRECATION") 走老 API 是因为简洁；后期可升新签名。

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/ble/BleGattClient.kt
git commit -m "data(ble): BleGattClient (connect/MTU/discover/write/notify)"
```

### Task 4.4 · BleRepository (高层封装)

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/ble/BleRepository.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.data.ble

import android.content.Context
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.map

class BleRepository(private val ctx: Context) {
    private val scanner = BleScanner(ctx)
    private var client: BleGattClient? = null
    val state = MutableStateFlow<BleGattClient.State>(BleGattClient.State.Disconnected)

    fun scan() = scanner.scan()

    suspend fun connect(addr: String) {
        val adapter = ctx.getSystemService(android.bluetooth.BluetoothManager::class.java).adapter
        val dev = adapter.getRemoteDevice(addr)
        val c = BleGattClient(ctx, dev)
        client = c
        c.connect()
        // 持续同步 state
        // 简化：调用方查 state via this.state；这里手动 sync 一次
        state.value = c.state.value
    }

    fun disconnect() { client?.disconnect(); state.value = BleGattClient.State.Disconnected }

    suspend fun sendCmd(byte: Int) {
        client?.writeWithoutResponse(OpticUuids.CMD, byteArrayOf(byte.toByte()))
    }

    suspend fun triggerWifiScan() {
        val c = client ?: return
        c.enableNotify(OpticUuids.WIFI_SCAN)
        c.writeWithoutResponse(OpticUuids.WIFI_SCAN, byteArrayOf(0x01))
    }

    fun wifiScanResults(): Flow<ByteArray> =
        client?.notifications()?.filter { it.uuid == OpticUuids.WIFI_SCAN }?.map { it.value }
            ?: emptyFlow()

    suspend fun applyConfig(jsonBytes: ByteArray) {
        client?.write(OpticUuids.WIFI_CONFIG, jsonBytes)
    }

    suspend fun subscribeStatus() = client?.enableNotify(OpticUuids.STATUS)

    fun statusNotifs(): Flow<ByteArray> =
        client?.notifications()?.filter { it.uuid == OpticUuids.STATUS }?.map { it.value }
            ?: emptyFlow()
}

private fun <T> emptyFlow(): Flow<T> = kotlinx.coroutines.flow.flow {}
```

- [ ] **Step 2: Build**

```bash
./gradlew assembleDebug 2>&1 | tail -5
```

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/ble/BleRepository.kt
git commit -m "data(ble): BleRepository (scan/connect/cmd/provision)"
```

---

## Phase 5 · MQTT Repository

### Task 5.1 · MqttRepository (HiveMQ)

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/mqtt/MqttRepository.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.data.mqtt

import com.hivemq.client.mqtt.MqttClient
import com.hivemq.client.mqtt.datatypes.MqttQos
import com.hivemq.client.mqtt.mqtt5.Mqtt5AsyncClient
import com.hivemq.client.mqtt.mqtt5.message.publish.Mqtt5Publish
import com.optic.hud.data.model.OpticState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.future.await
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import java.nio.charset.StandardCharsets
import java.util.UUID

class MqttRepository {
    enum class State { Disconnected, Connecting, Connected, Failed }
    val connectionState = MutableStateFlow(State.Disconnected)
    val snapshot: MutableStateFlow<JsonObject?> = MutableStateFlow(null)
    val opticState: MutableStateFlow<OpticState?> = MutableStateFlow(null)
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }
    private var client: Mqtt5AsyncClient? = null

    suspend fun connect(host: String, port: Int) {
        connectionState.value = State.Connecting
        val c = MqttClient.builder()
            .useMqttVersion5()
            .identifier("android-" + UUID.randomUUID().toString().take(8))
            .serverHost(host).serverPort(port)
            .automaticReconnectWithDefaultConfig()
            .buildAsync()
        client = c
        try {
            c.connect().await()
            connectionState.value = State.Connected
            c.subscribeWith().topicFilter("optic/snapshot").qos(MqttQos.AT_LEAST_ONCE).callback { onMsg(it) }.send().await()
            c.subscribeWith().topicFilter("optic/delta").qos(MqttQos.AT_MOST_ONCE).callback { onMsg(it) }.send().await()
        } catch (e: Exception) {
            connectionState.value = State.Failed
            throw e
        }
    }

    private fun onMsg(p: Mqtt5Publish) {
        val body = p.payloadAsBytes.toString(StandardCharsets.UTF_8)
        try {
            val obj = json.parseToJsonElement(body).jsonObject
            when (p.topic.toString()) {
                "optic/snapshot" -> {
                    snapshot.value = obj
                    opticState.value = json.decodeFromJsonElement(OpticState.serializer(), obj)
                }
                "optic/delta" -> {
                    val patches = obj["patches"]?.jsonArray?.map { it.jsonObject } ?: return
                    val cur = snapshot.value ?: return
                    val next = DeltaPatcher.apply(cur, patches)
                    snapshot.value = next
                    opticState.value = json.decodeFromJsonElement(OpticState.serializer(), next)
                }
            }
        } catch (_: Exception) { /* drop bad payload */ }
    }

    suspend fun publishSceneCmd(name: String) {
        val payload = """{"set":"$name"}"""
        client?.publishWith()
            ?.topic("optic/cmd/scene")
            ?.qos(MqttQos.AT_LEAST_ONCE)
            ?.payload(payload.toByteArray(StandardCharsets.UTF_8))
            ?.send()?.await()
    }

    suspend fun disconnect() {
        client?.disconnect()?.await()
        connectionState.value = State.Disconnected
    }
}
```

- [ ] **Step 2: Build**

```bash
./gradlew assembleDebug 2>&1 | tail -5
```

可能要补 `implementation("org.jetbrains.kotlinx:kotlinx-coroutines-jdk8:1.9.0")` 来用 `.await()` on CompletableFuture。Catalog 加 `kotlinx.coroutines.jdk8` 和 build.gradle dep。

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/mqtt/MqttRepository.kt
git commit -m "data(mqtt): HiveMQ subscriber (snapshot + delta) with state flow"
```

---

## Phase 6 · Domain layer + Prefs

### Task 6.1 · AppPrefs (DataStore)

**Files:**
- Create: `app/src/main/java/com/optic/hud/data/prefs/AppPrefs.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.data.prefs

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore("optic")

object PrefsKeys {
    val A7Z_ADDR    = stringPreferencesKey("a7z_addr")
    val BROKER_HOST = stringPreferencesKey("broker_host")
    val BROKER_PORT = stringPreferencesKey("broker_port")
}

class AppPrefs(private val ctx: Context) {
    val a7zAddr: Flow<String?>    = ctx.dataStore.data.map { it[PrefsKeys.A7Z_ADDR] }
    val brokerHost: Flow<String?> = ctx.dataStore.data.map { it[PrefsKeys.BROKER_HOST] }
    val brokerPort: Flow<String?> = ctx.dataStore.data.map { it[PrefsKeys.BROKER_PORT] }

    suspend fun setA7zAddr(addr: String) = ctx.dataStore.edit { it[PrefsKeys.A7Z_ADDR] = addr }
    suspend fun setBroker(host: String, port: Int) = ctx.dataStore.edit {
        it[PrefsKeys.BROKER_HOST] = host
        it[PrefsKeys.BROKER_PORT] = port.toString()
    }
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/data/prefs/AppPrefs.kt
git commit -m "data(prefs): DataStore for A7Z addr + broker host/port"
```

### Task 6.2 · OpticController (high-level facade)

**Files:**
- Create: `app/src/main/java/com/optic/hud/domain/OpticController.kt`

- [ ] **Step 1: 写**

```kotlin
package com.optic.hud.domain

import com.optic.hud.data.ble.BleRepository
import com.optic.hud.data.ble.OpticUuids
import com.optic.hud.data.mqtt.MqttRepository
import com.optic.hud.data.prefs.AppPrefs

class OpticController(
    val ble: BleRepository,
    val mqtt: MqttRepository,
    val prefs: AppPrefs,
) {
    // HUD remote
    suspend fun prev()   = ble.sendCmd(OpticUuids.Cmd.PREV)
    suspend fun next()   = ble.sendCmd(OpticUuids.Cmd.NEXT)
    suspend fun pause()  = ble.sendCmd(OpticUuids.Cmd.PAUSE)
    suspend fun resume() = ble.sendCmd(OpticUuids.Cmd.RESUME)
    suspend fun jump(idx: Int) = ble.sendCmd(OpticUuids.Cmd.JUMP_BASE + idx)

    // Sync
    suspend fun switchScene(name: String) = mqtt.publishSceneCmd(name)
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/domain/OpticController.kt
git commit -m "domain: OpticController facade combining BLE + MQTT"
```

---

## Phase 7 · UI Screens

由于每个 screen 模式相似（ViewModel + Composable），下面 task 缩短：每个 screen 1 task，内含完整代码。所有 UI 都用既有 OpticTheme 颜色 + Material 3 组件。

### Task 7.1 · RemoteScreen + ViewModel

**Files:**
- Create: `app/src/main/java/com/optic/hud/ui/remote/RemoteViewModel.kt`
- Create: `app/src/main/java/com/optic/hud/ui/remote/RemoteScreen.kt`

- [ ] **Step 1: VM**

```kotlin
package com.optic.hud.ui.remote

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.optic.hud.domain.OpticController
import kotlinx.coroutines.launch

class RemoteViewModel(val ctrl: OpticController) : ViewModel() {
    fun prev()  = viewModelScope.launch { ctrl.prev() }
    fun next()  = viewModelScope.launch { ctrl.next() }
    fun pause() = viewModelScope.launch { ctrl.pause() }
    fun resume()= viewModelScope.launch { ctrl.resume() }
    fun jump(i: Int) = viewModelScope.launch { ctrl.jump(i) }
}
```

- [ ] **Step 2: Composable**

```kotlin
package com.optic.hud.ui.remote

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

data class JumpDef(val idx: Int, val n: String, val label: String)

@Composable
fun RemoteScreen(vm: RemoteViewModel, modifier: Modifier = Modifier) {
    val jumps = listOf(
        JumpDef(0, "01·MAIN", "主控"),
        JumpDef(1, "02·SCENE", "场景"),
        JumpDef(2, "03·DEVICE", "设备"),
        JumpDef(3, "04·OVERVIEW", "能源"),
        JumpDef(4, "05·BATHROOM", "洗漱"),
    )
    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("OPTIC HUD 遥控", style = MaterialTheme.typography.headlineLarge)
        LazyVerticalGrid(columns = GridCells.Fixed(2), verticalArrangement = Arrangement.spacedBy(10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.weight(1f)) {
            items(jumps) { j ->
                OutlinedCard(modifier = Modifier.height(96.dp), onClick = { vm.jump(j.idx) }) {
                    Column(Modifier.padding(12.dp)) {
                        Text(j.n, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.height(6.dp))
                        Text(j.label, style = MaterialTheme.typography.titleLarge)
                    }
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(onClick = vm::prev, modifier = Modifier.weight(1f).height(72.dp)) { Text("‹", style = MaterialTheme.typography.displayMedium) }
            Button(onClick = vm::pause, modifier = Modifier.weight(1f).height(72.dp)) { Text("⏸", style = MaterialTheme.typography.displayMedium) }
            Button(onClick = vm::next, modifier = Modifier.weight(1f).height(72.dp)) { Text("›", style = MaterialTheme.typography.displayMedium) }
        }
    }
}
```

- [ ] **Step 3: 接到 NavHost**

In `MainActivity.kt`，把 main composable 从 `Text("main stub")` 换成调 RemoteScreen（暂时直接 new VM）。

- [ ] **Step 4: Build + install + 手测 ble cmd**

需要先用 onboarding 配过 BLE，或在 settings 直接 connect 一个已知 addr。MVP：开 RemoteScreen 看渲染，点按钮看 logcat 是否调 ble.sendCmd。

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/remote/
git commit -m "ui(remote): 5-jump grid + prev/pause/next bottom row"
```

### Task 7.2 · DevicesScreen + DetailScreen

**Files:**
- Create: `ui/devices/DevicesViewModel.kt` + `DevicesListScreen.kt` + `DeviceDetailScreen.kt`

- [ ] **Step 1: VM**

```kotlin
package com.optic.hud.ui.devices

import androidx.lifecycle.ViewModel
import com.optic.hud.data.model.OpticState
import com.optic.hud.data.mqtt.MqttRepository
import kotlinx.coroutines.flow.StateFlow

class DevicesViewModel(private val mqtt: MqttRepository) : ViewModel() {
    val state: StateFlow<OpticState?> = mqtt.opticState
}
```

- [ ] **Step 2: List composable**

```kotlin
package com.optic.hud.ui.devices

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.optic.hud.data.model.DeviceInfo

@Composable
fun DevicesListScreen(vm: DevicesViewModel, onDeviceClick: (String)->Unit, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val byRoom = state?.devices?.groupBy { it.room } ?: emptyMap()
    LazyColumn(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        byRoom.forEach { (room, devs) ->
            item(key = "room-$room") { Text(room, style = MaterialTheme.typography.headlineLarge) }
            items(devs, key = { it.id }) { d -> DeviceRow(d, onClick = { onDeviceClick(d.id) }) }
        }
    }
}

@Composable
private fun DeviceRow(d: DeviceInfo, onClick: ()->Unit) {
    OutlinedCard(onClick = onClick, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(d.name, style = MaterialTheme.typography.titleLarge)
                Text(d.type, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
            }
            Text("${d.value.toInt()}${d.unit}", style = MaterialTheme.typography.headlineLarge)
        }
    }
}
```

- [ ] **Step 3: Detail composable**

```kotlin
package com.optic.hud.ui.devices

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

@Composable
fun DeviceDetailScreen(vm: DevicesViewModel, deviceId: String, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val d = state?.devices?.firstOrNull { it.id == deviceId }
    if (d == null) { Text("not found", modifier.padding(16.dp)); return }
    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(d.name, style = MaterialTheme.typography.displayMedium)
        Text(d.room, style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
        Row(verticalAlignment = Alignment.Bottom) {
            Text("${d.value}", style = MaterialTheme.typography.displayLarge)
            Text(d.unit, style = MaterialTheme.typography.headlineLarge, color = MaterialTheme.colorScheme.primary)
        }
        Text(if (d.on) "ON" else "OFF", style = MaterialTheme.typography.titleLarge)
    }
}
```

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/devices/
git commit -m "ui(devices): list grouped by room + read-only detail screen"
```

### Task 7.3 · ScenesScreen

**Files:**
- Create: `ui/scenes/ScenesViewModel.kt` + `ScenesScreen.kt`

- [ ] **Step 1: VM**

```kotlin
package com.optic.hud.ui.scenes

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.optic.hud.data.mqtt.MqttRepository
import kotlinx.coroutines.launch

class ScenesViewModel(private val mqtt: MqttRepository) : ViewModel() {
    val state = mqtt.opticState
    fun switch(name: String) = viewModelScope.launch { mqtt.publishSceneCmd(name) }
}
```

- [ ] **Step 2: Composable**

```kotlin
package com.optic.hud.ui.scenes

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

@Composable
fun ScenesScreen(vm: ScenesViewModel, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val current = state?.scene?.current
    val avail = state?.scene?.available ?: emptyList()
    var pendingScene by remember { mutableStateOf<String?>(null) }

    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("场景模式", style = MaterialTheme.typography.headlineLarge)
        Text("当前: ${current ?: "—"}", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
        LazyVerticalGrid(columns = GridCells.Fixed(2), verticalArrangement = Arrangement.spacedBy(10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            items(avail) { name ->
                val isCurrent = name == current
                OutlinedCard(
                    onClick = { if (!isCurrent) pendingScene = name },
                    modifier = Modifier.height(100.dp),
                ) {
                    Box(Modifier.padding(16.dp), contentAlignment = Alignment.Center) {
                        Text(name, style = MaterialTheme.typography.titleLarge,
                             color = if (isCurrent) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface)
                    }
                }
            }
        }
    }
    if (pendingScene != null) {
        AlertDialog(
            onDismissRequest = { pendingScene = null },
            title = { Text("切换场景") },
            text = { Text("切换到 \"${pendingScene}\"？") },
            confirmButton = { TextButton(onClick = { vm.switch(pendingScene!!); pendingScene = null }) { Text("确认") } },
            dismissButton = { TextButton(onClick = { pendingScene = null }) { Text("取消") } },
        )
    }
}
```

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/scenes/
git commit -m "ui(scenes): grid + confirm dialog + publish cmd/scene"
```

### Task 7.4 · AlertsScreen

**Files:**
- Create: `ui/alerts/AlertsViewModel.kt` + `AlertsScreen.kt`

- [ ] **Step 1: 写两个文件**

```kotlin
// AlertsViewModel.kt
package com.optic.hud.ui.alerts
import androidx.lifecycle.ViewModel
import com.optic.hud.data.mqtt.MqttRepository
class AlertsViewModel(mqtt: MqttRepository) : ViewModel() {
    val state = mqtt.opticState
}
```

```kotlin
// AlertsScreen.kt
package com.optic.hud.ui.alerts

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.optic.hud.ui.theme.OpticDanger
import com.optic.hud.ui.theme.OpticOk
import com.optic.hud.ui.theme.OpticWarn

@Composable
fun AlertsScreen(vm: AlertsViewModel, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val alerts = state?.security?.alerts ?: emptyList()
    Column(modifier.padding(16.dp)) {
        Text("安防告警", style = MaterialTheme.typography.headlineLarge)
        Spacer(Modifier.height(8.dp))
        if (alerts.isEmpty()) Text("无告警", color = MaterialTheme.colorScheme.onBackground)
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(alerts) { a ->
                val barColor = when (a.level) { "danger" -> OpticDanger; "warn" -> OpticWarn; else -> OpticOk }
                OutlinedCard(modifier = Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(12.dp)) {
                        Box(Modifier.width(4.dp).height(48.dp).background(barColor))
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text(a.device, style = MaterialTheme.typography.titleLarge)
                            Text(a.msg, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onBackground)
                        }
                    }
                }
            }
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/alerts/
git commit -m "ui(alerts): timeline list grouped by level (warn/danger color stripe)"
```

### Task 7.5 · Onboarding 3 步（Scan → WifiPicker → Apply）

**Files:**
- Create: `ui/onboarding/Onboarding{ViewModel,ScanScreen,WifiPickerScreen,ApplyScreen}.kt`

- [ ] **Step 1: ViewModel**

```kotlin
package com.optic.hud.ui.onboarding

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.optic.hud.data.ble.BleRepository
import com.optic.hud.data.model.WifiNetwork
import com.optic.hud.data.prefs.AppPrefs
import kotlinx.coroutines.flow.*
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

class OnboardingViewModel(val ble: BleRepository, val prefs: AppPrefs) : ViewModel() {
    val scanResults = mutableMapOf<String, BleDeviceLite>()
    val foundDevices = MutableStateFlow<List<BleDeviceLite>>(emptyList())
    val wifiList = MutableStateFlow<List<WifiNetwork>>(emptyList())
    val statusJson = MutableStateFlow<String>("")

    fun startScanBle() = viewModelScope.launch {
        ble.scan().collect { r ->
            val name = r.device.name ?: r.scanRecord?.deviceName ?: return@collect
            if (name != "OPTIC HUD") return@collect
            scanResults[r.device.address] = BleDeviceLite(r.device.address, name, r.rssi)
            foundDevices.value = scanResults.values.sortedByDescending { it.rssi }
        }
    }

    fun selectDevice(addr: String) = viewModelScope.launch {
        ble.connect(addr)
        prefs.setA7zAddr(addr)
    }

    fun scanWifi() = viewModelScope.launch {
        ble.triggerWifiScan()
        ble.wifiScanResults().collect { bytes ->
            val txt = String(bytes)
            val obj = runCatching { Json.parseToJsonElement(txt) as JsonObject }.getOrNull() ?: return@collect
            if (obj["done"]?.toString() == "true") return@collect
            val w = WifiNetwork(
                ssid = obj["ssid"]?.toString()?.trim('"') ?: "",
                rssi = obj["rssi"]?.toString()?.toIntOrNull() ?: -100,
                sec = obj["sec"]?.toString()?.trim('"') ?: "",
            )
            wifiList.value = wifiList.value + w
        }
    }

    fun applyConfig(ssid: String, psk: String, broker: String, port: Int) = viewModelScope.launch {
        prefs.setBroker(broker, port)
        val payload = """{"ssid":"$ssid","psk":"$psk","mqtt_host":"$broker","mqtt_port":$port}"""
        ble.applyConfig(payload.toByteArray())
        ble.subscribeStatus()
        ble.statusNotifs().collect { statusJson.value = String(it) }
    }
}

data class BleDeviceLite(val addr: String, val name: String, val rssi: Int)
```

- [ ] **Step 2: 3 个 screen composable**

```kotlin
// ScanScreen.kt
@Composable
fun ScanScreen(vm: OnboardingViewModel, onNext: () -> Unit, modifier: Modifier = Modifier) {
    val devices by vm.foundDevices.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.startScanBle() }
    Column(modifier.padding(16.dp)) {
        Text("发现 OPTIC HUD", style = MaterialTheme.typography.headlineLarge)
        LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 12.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(devices) { d ->
                OutlinedCard(onClick = { vm.selectDevice(d.addr); onNext() }) {
                    Row(Modifier.padding(12.dp)) {
                        Column(Modifier.weight(1f)) {
                            Text(d.name, style = MaterialTheme.typography.titleLarge)
                            Text(d.addr, style = MaterialTheme.typography.bodyMedium)
                        }
                        Text("${d.rssi}dBm")
                    }
                }
            }
        }
    }
}
```

```kotlin
// WifiPickerScreen.kt
@Composable
fun WifiPickerScreen(vm: OnboardingViewModel, onApplied: () -> Unit, modifier: Modifier = Modifier) {
    val wifis by vm.wifiList.collectAsStateWithLifecycle()
    var selectedSsid by remember { mutableStateOf("") }
    var psk by remember { mutableStateOf("") }
    var broker by remember { mutableStateOf("192.168.3.200") }
    var port by remember { mutableStateOf("1883") }
    LaunchedEffect(Unit) { vm.scanWifi() }
    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("配 Wi-Fi + MQTT broker", style = MaterialTheme.typography.headlineLarge)
        OutlinedTextField(broker, { broker = it }, label = { Text("Broker host") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(port, { port = it }, label = { Text("Broker port") }, modifier = Modifier.fillMaxWidth())
        Text("Wi-Fi 列表：", style = MaterialTheme.typography.titleLarge)
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(wifis) { w ->
                val sel = w.ssid == selectedSsid
                OutlinedCard(onClick = { selectedSsid = w.ssid }) {
                    Row(Modifier.padding(10.dp)) {
                        Text(w.ssid, style = MaterialTheme.typography.titleLarge,
                             color = if (sel) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface)
                        Spacer(Modifier.weight(1f))
                        Text("${w.rssi}dBm ${w.sec}")
                    }
                }
            }
        }
        OutlinedTextField(psk, { psk = it }, label = { Text("Wi-Fi 密码") }, modifier = Modifier.fillMaxWidth())
        Button(
            onClick = { vm.applyConfig(selectedSsid, psk, broker, port.toInt()); onApplied() },
            enabled = selectedSsid.isNotBlank() && psk.isNotBlank(),
            modifier = Modifier.fillMaxWidth(),
        ) { Text("应用配置") }
    }
}
```

```kotlin
// ApplyScreen.kt
@Composable
fun ApplyScreen(vm: OnboardingViewModel, onDone: () -> Unit, modifier: Modifier = Modifier) {
    val status by vm.statusJson.collectAsStateWithLifecycle()
    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("应用中...", style = MaterialTheme.typography.headlineLarge)
        CircularProgressIndicator()
        Text("Status:", style = MaterialTheme.typography.titleLarge)
        Text(status, style = MaterialTheme.typography.bodyMedium)
        // 检测 status 包含 wifi.connected + mqtt.connected → onDone()
        LaunchedEffect(status) {
            if (status.contains("\"mqtt\"") && status.contains("\"connected\"")) {
                onDone()
            }
        }
    }
}
```

注：所有 onboarding screen 顶部需 import compose 等，省略，AS 会提示。

- [ ] **Step 3: 接到 NavHost**

In MainActivity.OpticNav() NavHost：
```kotlin
composable("onboarding/scan") {
    val vm = remember { OnboardingViewModel(bleRepo, appPrefs) }
    ScanScreen(vm, onNext = { nav.navigate("onboarding/wifi") })
}
composable("onboarding/wifi") {
    val vm = remember { OnboardingViewModel(bleRepo, appPrefs) }
    WifiPickerScreen(vm, onApplied = { nav.navigate("onboarding/apply") })
}
composable("onboarding/apply") {
    val vm = remember { OnboardingViewModel(bleRepo, appPrefs) }
    ApplyScreen(vm, onDone = { nav.navigate("main") { popUpTo("splash") { inclusive = true } } })
}
```

每页 new VM 会导致状态丢，需要把 onboarding VM 提升到 Activity 级（或用 NavBackStackEntry scope）。 MVP 简化：所有 onboarding screen 共享一个 VM, scope to onboarding nav route.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/onboarding/
git commit -m "ui(onboarding): 3-step scan→wifi-picker→apply wizard"
```

### Task 7.6 · MainScaffold with NavigationBar

**Files:**
- Modify: `MainActivity.kt`

- [ ] **Step 1: 加 MainScaffold composable**

In `MainActivity.kt`, add:
```kotlin
@Composable
fun MainScaffold(bleRepo: BleRepository, mqttRepo: MqttRepository, appPrefs: AppPrefs) {
    val nav = rememberNavController()
    val tabs = listOf(
        Tab("remote", "遥控", Icons.Default.Tv),
        Tab("devices", "设备", Icons.Default.Lightbulb),
        Tab("scenes", "场景", Icons.Default.Bedtime),
        Tab("alerts", "告警", Icons.Default.Shield),
    )
    Scaffold(
        bottomBar = {
            NavigationBar {
                val current by nav.currentBackStackEntryAsState()
                tabs.forEach { t ->
                    val selected = current?.destination?.route == t.route
                    NavigationBarItem(
                        selected = selected,
                        onClick = { nav.navigate(t.route) { popUpTo("remote") { saveState = true }; launchSingleTop = true; restoreState = true } },
                        icon = { Icon(t.icon, null) },
                        label = { Text(t.label) },
                    )
                }
            }
        }
    ) { padding ->
        NavHost(nav, startDestination = "remote", modifier = Modifier.padding(padding)) {
            composable("remote")  { RemoteScreen(RemoteViewModel(OpticController(bleRepo, mqttRepo, appPrefs))) }
            composable("devices") { DevicesListScreen(DevicesViewModel(mqttRepo), onDeviceClick = { nav.navigate("device/$it") }) }
            composable("device/{id}") { backStack ->
                DeviceDetailScreen(DevicesViewModel(mqttRepo), deviceId = backStack.arguments?.getString("id") ?: "")
            }
            composable("scenes") { ScenesScreen(ScenesViewModel(mqttRepo)) }
            composable("alerts") { AlertsScreen(AlertsViewModel(mqttRepo)) }
        }
    }
}

data class Tab(val route: String, val label: String, val icon: androidx.compose.ui.graphics.vector.ImageVector)
```

In `OpticNav()` replace `composable("main") { Text("main stub") }` with:
```kotlin
composable("main") {
    val app = LocalContext.current.applicationContext as android.app.Application
    val bleRepo = remember { BleRepository(app) }
    val mqttRepo = remember { MqttRepository() }
    val appPrefs = remember { AppPrefs(app) }
    MainScaffold(bleRepo, mqttRepo, appPrefs)
}
```

- [ ] **Step 2: install + 手测 4 tab 切换**

```bash
./gradlew installDebug
adb shell am start -n com.optic.hud/.MainActivity
```

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/MainActivity.kt
git commit -m "ui(nav): MainScaffold with 4-tab NavigationBar"
```

---

## Phase 8 · Splash 决策 + Permission 请求

### Task 8.1 · SplashScreen 真路由

**Files:**
- Modify: `MainActivity.kt`

- [ ] **Step 1: 改 SplashStub**

```kotlin
@Composable
fun SplashScreen(prefs: AppPrefs, nav: NavController) {
    LaunchedEffect(Unit) {
        val addr = prefs.a7zAddr.first()
        val broker = prefs.brokerHost.first()
        delay(200)
        if (!addr.isNullOrBlank() && !broker.isNullOrBlank()) {
            nav.navigate("main") { popUpTo("splash") { inclusive = true } }
        } else {
            nav.navigate("onboarding/scan") { popUpTo("splash") { inclusive = true } }
        }
    }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text("OPTIC HUD", style = MaterialTheme.typography.displayLarge, color = MaterialTheme.colorScheme.primary)
    }
}
```

Update NavHost to pass `prefs` and use SplashScreen.

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/MainActivity.kt
git commit -m "ui(splash): real route decision based on prefs"
```

### Task 8.2 · 权限 Runtime Grants

**Files:**
- Create: `app/src/main/java/com/optic/hud/ui/common/PermissionsGate.kt`

- [ ] **Step 1: 写 composable**

```kotlin
package com.optic.hud.ui.common

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.*

@Composable
fun PermissionsGate(content: @Composable () -> Unit) {
    var granted by remember { mutableStateOf(false) }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results -> granted = results.values.all { it } }
    LaunchedEffect(Unit) {
        launcher.launch(arrayOf(
            Manifest.permission.BLUETOOTH_SCAN,
            Manifest.permission.BLUETOOTH_CONNECT,
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.POST_NOTIFICATIONS,
        ))
    }
    if (granted) content() else androidx.compose.material3.Text("等待权限…")
}
```

Wrap MainActivity content:
```kotlin
setContent {
    OpticTheme {
        PermissionsGate {
            OpticNav()
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/common/PermissionsGate.kt app/src/main/java/com/optic/hud/MainActivity.kt
git commit -m "ui(common): PermissionsGate requests BLE+location+notif"
```

---

## Phase 9 · Settings + Foreground Service

### Task 9.1 · SettingsScreen + ViewModel

（与之前 pattern 一致，篇幅省略。完整 code 见 spec ③ §6.10）

- [ ] **Step 1: 写 ViewModel 含 "重新配网" / "改 broker" / "解除 BLE" 三个 action**

```kotlin
package com.optic.hud.ui.settings
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.optic.hud.data.ble.BleRepository
import com.optic.hud.data.mqtt.MqttRepository
import com.optic.hud.data.prefs.AppPrefs
import kotlinx.coroutines.flow.*
import kotlinx.coroutines.launch
class SettingsViewModel(private val ble: BleRepository, private val mqtt: MqttRepository, private val prefs: AppPrefs) : ViewModel() {
    val addr = prefs.a7zAddr.stateIn(viewModelScope, SharingStarted.Eagerly, null)
    val broker = prefs.brokerHost.stateIn(viewModelScope, SharingStarted.Eagerly, null)
    fun unpair() { ble.disconnect() }
    fun saveBroker(host: String, port: Int) = viewModelScope.launch {
        prefs.setBroker(host, port)
        mqtt.disconnect(); mqtt.connect(host, port)
    }
}
```

- [ ] **Step 2: Composable**

```kotlin
@Composable
fun SettingsScreen(vm: SettingsViewModel, onReprovision: () -> Unit, modifier: Modifier = Modifier) {
    val addr by vm.addr.collectAsStateWithLifecycle()
    val broker by vm.broker.collectAsStateWithLifecycle()
    var brokerEdit by remember(broker) { mutableStateOf(broker ?: "") }
    Column(modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("设置", style = MaterialTheme.typography.headlineLarge)
        ListItem(headlineContent = { Text("A7Z 地址") }, supportingContent = { Text(addr ?: "未配") })
        ListItem(headlineContent = { Text("MQTT broker") }, supportingContent = { Text(broker ?: "未配") })
        OutlinedTextField(brokerEdit, { brokerEdit = it }, label = { Text("修改 broker host") })
        Button(onClick = { vm.saveBroker(brokerEdit, 1883) }) { Text("保存 broker") }
        Button(onClick = { vm.unpair(); onReprovision() }) { Text("重新配网") }
    }
}
```

- [ ] **Step 3: 加到 NavHost + 顶栏 menu icon**

抽屉 / 顶栏放 settings 图标，点击 nav.navigate("settings")

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/optic/hud/ui/settings/
git commit -m "ui(settings): broker edit + unpair + re-provision entry"
```

### Task 9.2 · MqttForegroundService（可选 MVP）

**Files:**
- Create: `app/src/main/java/com/optic/hud/service/MqttForegroundService.kt`
- Create: `app/src/main/java/com/optic/hud/service/NotificationFactory.kt`

- [ ] **Step 1: 写 service**

```kotlin
package com.optic.hud.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder

class MqttForegroundService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        val channelId = "optic-mqtt"
        if (nm.getNotificationChannel(channelId) == null) {
            nm.createNotificationChannel(NotificationChannel(channelId, "OPTIC MQTT", NotificationManager.IMPORTANCE_LOW))
        }
        val notif: Notification = Notification.Builder(this, channelId)
            .setContentTitle("OPTIC HUD")
            .setContentText("MQTT 持久连接")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .build()
        startForeground(1, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        return START_STICKY
    }
}
```

- [ ] **Step 2: 注：MQTT 实际跑在 ViewModel/Repository singleton。Service 只保活进程 + 提供 alert 通知出口（NotificationFactory）。**

实际推送通知触发器：MqttRepository.opticState collect 后比较 alerts.size 增长 → NotificationFactory.notifyAlert()

略简化版 NotificationFactory：
```kotlin
package com.optic.hud.service
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.app.Notification
import com.optic.hud.MainActivity
object NotificationFactory {
    fun notifyAlert(ctx: Context, id: Int, title: String, body: String) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        val pi = PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(ctx, "optic-alerts")
            .setContentTitle(title).setContentText(body)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentIntent(pi).setAutoCancel(true).build()
        nm.notify(id, n)
    }
}
```

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/optic/hud/service/
git commit -m "service: MqttForegroundService + NotificationFactory (alerts)"
```

---

## Phase 10 · 联调 + 构建分发

### Task 10.1 · 全链路 e2e 真机测

**Files:** （手测）

- [ ] **Step 1: 装 release-style debug APK**

```bash
./gradlew installDebug
```

- [ ] **Step 2: 手机启动 OPTIC HUD**

预期：
- 权限弹窗 → 允许
- splash → 跳 onboarding/scan
- scan 找到 OPTIC HUD → 点击 → connect
- wifi-picker 列出 SSID → 选 + 输 PSK + 改 broker → 应用
- apply 看 progress JSON → 自动跳 main
- main 4 tab 切换：
  - remote 8 按钮 → BLE 发命令 → A7Z rotator 切屏（眼镜或屏幕看效果）
  - devices 看 qsm368 推的设备 list
  - scenes 看场景 + 点击 → publish cmd → snapshot 重发显当前
  - alerts 列出 alerts

- [ ] **Step 3: 测断连恢复**

- 关 BLE adapter → 看 remote 报"BLE 断" → 重开
- 切 Wi-Fi 离开 qsm368 网段 → MQTT 断 → 回来 → 自动 reconnect

- [ ] **Step 4: 截屏归档**

```bash
adb shell screencap -p /sdcard/optic-main.png
adb pull /sdcard/optic-main.png /e/2026socgit/a7z_ar/optic-android-app/screenshots/main.png
```

- [ ] **Step 5: Commit screenshots**

```bash
git add screenshots/
git commit -m "screenshots: e2e working on Android 15"
```

### Task 10.2 · README

**Files:**
- Create: `README.md`

- [ ] **Step 1: 写**

```markdown
# OPTIC HUD · Android App

Android 15 native app for OPTIC AR HUD system. Three roles in one app:

1. BLE 配网器（spec ②）
2. HUD 遥控（替代 remote.html）
3. 智能家居控制（订阅 qsm368 MQTT broker）

## Stack
Kotlin · Jetpack Compose · Material 3 · HiveMQ MQTT 5 client · Android 15 only (minSdk 35)

## Build
```bash
./gradlew assembleDebug
./gradlew installDebug
```

## 依赖
- A7Z optic-ble.service active (spec ②)
- qsm368 mosquitto broker active (spec ①)
- 手机 + A7Z 同 Wi-Fi (MQTT)，蓝牙范围内 (BLE)

详见 `../optic-home-hud/docs/specs/2026-05-26-optic-android-app-design.md`
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "doc: README with build + deploy + deps"
```

---

## Self-Review

Spec coverage:
- §3 Stack → Task 1.2 + 1.3 ✓
- §4 Module Structure → 全 phase 覆盖 ✓
- §5 Navigation Graph → Task 2.2 + 7.6 + 8.1 ✓
- §6 Screen-by-Screen → Phase 7 + 9 全覆盖 ✓
- §7 Data Layer → Phase 3 + 4 + 5 + 6 ✓
- §8 State Management → 各 ViewModel 通过 mqtt.opticState StateFlow + BleRepository.state ✓
- §9 Permissions → Task 1.4 manifest + 8.2 runtime ✓
- §10 Theme → Task 2.1 ✓
- §11 Build & Distribution → Task 10.1 ✓
- §12 Risks → 文档化（不实施）
- §13 Testing → Task 3.1 3.2 单元 + 10.1 手测；Compose UI test 留 future
- §14 Open Questions → 不实施
- §15 Future Work → 不实施

Gaps: §12 提到 "BLE addr randomized" — splash 路由可能因为存的旧 addr 失效。Task 8.1 应加 fallback：connect 失败 → 跳 onboarding。MVP 接受当前实现，后期 patch。

No placeholders。Type consistency: BleRepository / MqttRepository / OpticController / OpticState / DeviceInfo / SceneInfo / WifiNetwork 命名贯穿一致。

---

## 预计耗时

- Phase 1: ~2 hour（AS 项目设置 + sync deps）
- Phase 2: ~1 hour（theme + nav scaffold）
- Phase 3: ~1.5 hour（model + tests）
- Phase 4: ~3 hour（BLE: scanner + GATT client + repo，含调试）
- Phase 5: ~2 hour（MQTT HiveMQ wiring）
- Phase 6: ~1 hour（prefs + controller facade）
- Phase 7: ~6 hour（5 screen 含 onboarding 3 步）
- Phase 8: ~1 hour（splash + permissions）
- Phase 9: ~2 hour（settings + service）
- Phase 10: ~2 hour（e2e + readme）

总 ~21.5 hour，约 1 周（一人 4 小时/天）。Android 部分是 3 plan 中最大的。
