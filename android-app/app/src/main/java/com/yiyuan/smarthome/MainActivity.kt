package com.yiyuan.smarthome

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.animation.Crossfade
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bluetooth
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Radar
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.outlined.GraphicEq
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Radar
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.yiyuan.smarthome.ui.AmbientBackground
import com.yiyuan.smarthome.ui.AppTheme
import com.yiyuan.smarthome.ui.DevicesScreen
import com.yiyuan.smarthome.ui.GlassSurface
import com.yiyuan.smarthome.ui.EspProvisionScreen
import com.yiyuan.smarthome.ui.HumanThereRemoteScreen
import com.yiyuan.smarthome.ui.LocalHazeState
import com.yiyuan.smarthome.ui.MmwaveScreen
import com.yiyuan.smarthome.ui.PresenceScreen
import com.yiyuan.smarthome.ui.MonitorScreen
import com.yiyuan.smarthome.ui.ProvisioningSheet
import com.yiyuan.smarthome.ui.RadarScreen
import com.yiyuan.smarthome.ui.SensorScreen
import com.yiyuan.smarthome.ui.Tok
import com.yiyuan.smarthome.ui.pressScale
import dev.chrisbanes.haze.HazeState
import dev.chrisbanes.haze.hazeSource

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startDemo = intent.getBooleanExtra("demo", false)    // CI 预览:--ez demo true
        val startRemote = intent.getBooleanExtra("remote", false) // CI 预览:--ez remote true 直开光斑遥控
        val startSim = intent.getBooleanExtra("sim", false)       // CI 预览:--ez sim true 毫米波放点模拟
        val startProv = intent.getBooleanExtra("prov", false)     // CI 预览:--ez prov true 设备直连配网
        setContent { AppTheme { AppRoot(startDemo = startDemo, startRemote = startRemote, startSim = startSim, startProv = startProv) } }
    }
}

private data class TabSpec(
    val title: String,
    val filled: androidx.compose.ui.graphics.vector.ImageVector,
    val outlined: androidx.compose.ui.graphics.vector.ImageVector,
    val label: String,
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppRoot(startDemo: Boolean = false, startRemote: Boolean = false, startSim: Boolean = false,
            startProv: Boolean = false, vm: AppViewModel = viewModel()) {
    val ui by vm.ui.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) {
        if (startDemo && !ui.demoMode) vm.toggleDemo()       // demo 先(toggleDemo 会整体重置 UiState)
        if (startSim) { vm.setMmwaveSim(true); vm.updateMmwaveSim(-1.2f, 3.0f) }  // 再种模拟点,避免被重置
    }
    var tab by remember { mutableStateOf(if (startRemote || startSim) 4 else 0) }
    var showRemote by remember { mutableStateOf(startRemote) }
    var showEspProv by remember { mutableStateOf(startProv) }
    var showSettings by remember { mutableStateOf(false) }
    var showProvision by remember { mutableStateOf(false) }
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(Unit) { vm.events.collect { snackbar.showSnackbar(it) } }
    LaunchedEffect(tab, ui.demoMode) {        // 只在对应页拉流,离开即停省流量(LiDAR 帧 ~70KB × 10fps)
        if (tab == 2 && !ui.demoMode) vm.startLidar() else vm.stopLidar()
        if (tab == 3 && !ui.demoMode) vm.startMonitor() else vm.stopMonitor()
    }

    val tabs = listOf(
        TabSpec("我的家", Icons.Filled.Lightbulb, Icons.Outlined.Lightbulb, "设备"),
        TabSpec("传感器", Icons.Filled.Sensors, Icons.Outlined.Sensors, "传感器"),
        TabSpec("雷达", Icons.Filled.Radar, Icons.Outlined.Radar, "雷达"),
        TabSpec("监控", Icons.Filled.Videocam, Icons.Outlined.Videocam, "监控"),
        TabSpec("毫米波", Icons.Filled.GraphicEq, Icons.Outlined.GraphicEq, "毫米波"),
        TabSpec("在场", Icons.Filled.Person, Icons.Outlined.Person, "在场"),
    )
    val scroll = TopAppBarDefaults.exitUntilCollapsedScrollBehavior()
    val hazeState = remember { HazeState() }

    CompositionLocalProvider(LocalHazeState provides hazeState) {
        Box(Modifier.fillMaxSize()) {
            // 玻璃的"内容":彩色环境底,所有 GlassSurface 对它做背景模糊
            AmbientBackground(Modifier.fillMaxSize().hazeSource(hazeState))

            Scaffold(
                modifier = Modifier.nestedScroll(scroll.nestedScrollConnection),
                containerColor = Color.Transparent,
                snackbarHost = { SnackbarHost(snackbar) },
                topBar = {
                    LargeTopAppBar(
                        title = { Text(tabs[tab].title, fontWeight = FontWeight.Bold, color = Tok.Text1) },
                        colors = TopAppBarDefaults.largeTopAppBarColors(
                            containerColor = Color.Transparent,
                            scrolledContainerColor = Color(0xCCF3F6FC),
                            titleContentColor = Tok.Text1),
                        actions = {
                            TopStatusPill(ui.demoMode, ui.connected)
                            Spacer(Modifier.width(8.dp))
                            IconButton(onClick = { showProvision = true }) {
                                Icon(Icons.Filled.Bluetooth, "蓝牙配网", tint = Tok.Text2)
                            }
                            IconButton(onClick = { showSettings = true }) {
                                Icon(Icons.Filled.Settings, "设置", tint = Tok.Text2)
                            }
                        },
                        scrollBehavior = scroll,
                    )
                },
                bottomBar = {
                    // 悬浮玻璃胶囊导航(iOS 26 液态玻璃标志元素)
                    Box(Modifier.fillMaxWidth().navigationBarsPadding()
                        .padding(start = 20.dp, end = 20.dp, bottom = 14.dp, top = 6.dp)) {
                        GlassSurface(shape = RoundedCornerShape(34.dp),
                            modifier = Modifier.fillMaxWidth().height(66.dp)) {
                            Row(Modifier.fillMaxSize().padding(horizontal = 8.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                tabs.forEachIndexed { i, t ->
                                    val sel = tab == i
                                    val bg by animateColorAsState(
                                        if (sel) Tok.Blue.copy(alpha = 0.13f) else Color.Transparent,
                                        tween(250), label = "navBg")
                                    val tint by animateColorAsState(
                                        if (sel) Tok.Blue else Tok.Text2, tween(250), label = "navTint")
                                    Column(
                                        Modifier.weight(1f)
                                            .then(pressScale(RoundedCornerShape(22.dp)) { tab = i })
                                            .background(bg, RoundedCornerShape(22.dp))
                                            .padding(vertical = 7.dp),
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                    ) {
                                        Icon(if (sel) t.filled else t.outlined, null,
                                            Modifier.size(24.dp), tint = tint)
                                        Spacer(Modifier.height(2.dp))
                                        Text(t.label, fontSize = 11.sp,
                                            fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Normal,
                                            color = tint)
                                    }
                                }
                            }
                        }
                    }
                },
            ) { pad ->
                Box(Modifier.padding(pad)) {
                    Crossfade(targetState = tab, animationSpec = tween(220), label = "tab") { t ->
                        when (t) {
                            0 -> DevicesScreen(ui, vm)
                            1 -> SensorScreen(ui, vm)
                            2 -> RadarScreen(ui)
                            3 -> MonitorScreen(ui, vm)
                            4 -> MmwaveScreen(ui, vm) { showRemote = true }
                            5 -> PresenceScreen(ui)
                        }
                    }
                }
            }

            // 全屏光斑遥控(盖住底栏),从毫米波页入口或 --ez remote true 打开
            if (showRemote) HumanThereRemoteScreen(demo = ui.demoMode) { showRemote = false }
            if (showEspProv) EspProvisionScreen(demo = ui.demoMode) { showEspProv = false }
        }
    }

    if (showSettings) ServerSettingsDialog(vm, ui.demoMode, onDismiss = { showSettings = false })
    if (showProvision) ProvisioningSheet(ui, vm,
        onOpenEspProv = { showProvision = false; showEspProv = true },
        onDismiss = { showProvision = false })
}

/** 顶栏状态胶囊:演示(橙) / 在线(绿) / 离线(红)。 */
@Composable
private fun TopStatusPill(demo: Boolean, connected: Boolean) {
    val (bg, fg, label) = when {
        demo -> Triple(Tok.OrangeBg, Tok.OrangeText, "演示")
        connected -> Triple(Tok.GreenBg, Tok.GreenText, "在线")
        else -> Triple(Tok.RedBg, Color(0xFFD93025), "离线")
    }
    Surface(shape = RoundedCornerShape(50), color = bg.copy(alpha = 0.85f)) {
        Row(Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(6.dp).background(fg, CircleShape))
            Spacer(Modifier.width(5.dp))
            Text(label, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = fg)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ServerSettingsDialog(vm: AppViewModel, demoMode: Boolean, onDismiss: () -> Unit) {
    var host by remember { mutableStateOf(vm.client.host) }
    var port by remember { mutableStateOf(vm.client.port.toString()) }
    var token by remember { mutableStateOf(vm.client.token) }
    var lidarHost by remember { mutableStateOf(vm.lidarClient.host) }
    var lidarPort by remember { mutableStateOf(vm.lidarClient.port.toString()) }
    var ecHost by remember { mutableStateOf(vm.ecCloud.host) }
    var ecPort by remember { mutableStateOf(vm.ecCloud.port.toString()) }
    var monPort by remember { mutableStateOf(vm.monitorPort.toString()) }
    var cloud by remember { mutableStateOf(vm.client.basicUser.isNotBlank()) }
    val numKb = androidx.compose.foundation.text.KeyboardOptions(keyboardType = KeyboardType.Number)
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("设置") },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("演示模式", fontSize = 15.sp, color = Tok.Text1)
                        Text("不连设备,查看界面效果", fontSize = 12.sp, color = Tok.Text3)
                    }
                    Switch(demoMode, { vm.toggleDemo() })
                }
                HorizontalDivider(color = Tok.Divider)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("云端中转", fontSize = 15.sp, color = Tok.Text1)
                        Text(if (cloud) "经 114 云服务器,任意网络可用" else "关闭则局域网直连板子",
                            fontSize = 12.sp, color = Tok.Text3)
                    }
                    Switch(cloud, {
                        cloud = it; vm.setCloudMode(it)
                        host = vm.client.host; port = vm.client.port.toString()
                    })
                }
                if (!cloud) {
                    OutlinedTextField(host, { host = it }, label = { Text("板子 IP") }, singleLine = true)
                    OutlinedTextField(port, { port = it }, label = { Text("端口(部署 8765)") },
                        keyboardOptions = numKb, singleLine = true)
                    OutlinedTextField(token, { token = it }, label = { Text("Token(同局域网可留空)") }, singleLine = true)
                }
                OutlinedTextField(monPort, { monPort = it }, label = { Text("监控视频端口(8093人脸/8090物体)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(lidarHost, { lidarHost = it }, label = { Text("LiDAR 云 IP") }, singleLine = true)
                OutlinedTextField(lidarPort, { lidarPort = it }, label = { Text("LiDAR 端口(默认 8095)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(ecHost, { ecHost = it }, label = { Text("EC200U 云 IP") }, singleLine = true)
                OutlinedTextField(ecPort, { ecPort = it }, label = { Text("EC200U 云端口(默认 5000)") },
                    keyboardOptions = numKb, singleLine = true)
            }
        },
        confirmButton = {
            TextButton(onClick = {
                // 云端中转由上面的开关即时应用;仅局域网直连时用手填的 IP/端口
                if (!cloud) vm.setServer(host, port.toIntOrNull() ?: 8765, token)
                vm.setLidarServer(lidarHost, lidarPort.toIntOrNull() ?: 8095)
                vm.setEcServer(ecHost, ecPort.toIntOrNull() ?: 5000)
                vm.changeMonitorPort(monPort.toIntOrNull() ?: 8090)
                onDismiss()
            }) { Text("保存") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } }
    )
}
