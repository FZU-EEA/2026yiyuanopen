package com.yiyuan.smarthome

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Radar
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Videocam
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Radar
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.yiyuan.smarthome.ui.AppTheme
import com.yiyuan.smarthome.ui.DevicesScreen
import com.yiyuan.smarthome.ui.MonitorScreen
import com.yiyuan.smarthome.ui.RadarScreen
import com.yiyuan.smarthome.ui.SensorScreen
import com.yiyuan.smarthome.ui.Tok

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startDemo = intent.getBooleanExtra("demo", false)  // CI 预览:--ez demo true
        setContent { AppTheme { AppRoot(startDemo = startDemo) } }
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
fun AppRoot(startDemo: Boolean = false, vm: AppViewModel = viewModel()) {
    val ui by vm.ui.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { if (startDemo && !ui.demoMode) vm.toggleDemo() }
    var tab by remember { mutableStateOf(0) }
    var showSettings by remember { mutableStateOf(false) }
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(Unit) { vm.events.collect { snackbar.showSnackbar(it) } }
    LaunchedEffect(tab, ui.demoMode) {        // 只在监控页拉视频流,离开即停省流量
        if (tab == 3 && !ui.demoMode) vm.startMonitor() else vm.stopMonitor()
    }

    val tabs = listOf(
        TabSpec("我的家", Icons.Filled.Lightbulb, Icons.Outlined.Lightbulb, "设备"),
        TabSpec("传感器", Icons.Filled.Sensors, Icons.Outlined.Sensors, "传感器"),
        TabSpec("雷达", Icons.Filled.Radar, Icons.Outlined.Radar, "雷达"),
        TabSpec("监控", Icons.Filled.Videocam, Icons.Outlined.Videocam, "监控"),
    )
    val scroll = TopAppBarDefaults.exitUntilCollapsedScrollBehavior()

    Scaffold(
        modifier = Modifier.nestedScroll(scroll.nestedScrollConnection),
        containerColor = Tok.Bg,
        snackbarHost = { SnackbarHost(snackbar) },
        topBar = {
            LargeTopAppBar(
                title = { Text(tabs[tab].title, fontWeight = FontWeight.Bold, color = Tok.Text1) },
                colors = TopAppBarDefaults.largeTopAppBarColors(
                    containerColor = Tok.Bg,
                    scrolledContainerColor = Color(0xFFF7F8FA),
                    titleContentColor = Tok.Text1),
                actions = {
                    TopStatusPill(ui.demoMode, ui.connected)
                    Spacer(Modifier.width(8.dp))
                    IconButton(onClick = { showSettings = true }) {
                        Icon(Icons.Filled.Settings, "设置", tint = Tok.Text2)
                    }
                },
                scrollBehavior = scroll,
            )
        },
        bottomBar = {
            Column {
                HorizontalDivider(thickness = 0.5.dp, color = Tok.Divider)
                NavigationBar(containerColor = Color.White, tonalElevation = 0.dp) {
                    tabs.forEachIndexed { i, t ->
                        NavigationBarItem(
                            selected = tab == i,
                            onClick = { tab = i },
                            icon = { Icon(if (tab == i) t.filled else t.outlined, null) },
                            label = { Text(t.label) },
                            colors = NavigationBarItemDefaults.colors(
                                indicatorColor = Tok.BlueTint,
                                selectedIconColor = Tok.Blue,
                                selectedTextColor = Tok.Blue,
                                unselectedIconColor = Tok.Text2,
                                unselectedTextColor = Tok.Text2),
                        )
                    }
                }
            }
        },
    ) { pad ->
        Box(Modifier.padding(pad).background(Tok.Bg)) {
            when (tab) {
                0 -> DevicesScreen(ui, vm)
                1 -> SensorScreen(ui)
                2 -> RadarScreen(ui)
                3 -> MonitorScreen(ui, vm)
            }
        }
    }

    if (showSettings) ServerSettingsDialog(vm, ui.demoMode, onDismiss = { showSettings = false })
}

/** 顶栏状态胶囊:演示(橙) / 在线(绿) / 离线(红)。 */
@Composable
private fun TopStatusPill(demo: Boolean, connected: Boolean) {
    val (bg, fg, label) = when {
        demo -> Triple(Tok.OrangeBg, Tok.OrangeText, "演示")
        connected -> Triple(Tok.GreenBg, Tok.GreenText, "在线")
        else -> Triple(Tok.RedBg, Color(0xFFD93025), "离线")
    }
    Surface(shape = RoundedCornerShape(50), color = bg) {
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
    var monPort by remember { mutableStateOf(vm.monitorPort.toString()) }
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
                OutlinedTextField(host, { host = it }, label = { Text("板子 IP") }, singleLine = true)
                OutlinedTextField(port, { port = it }, label = { Text("端口(部署 8765)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(token, { token = it }, label = { Text("Token(同局域网可留空)") }, singleLine = true)
                OutlinedTextField(monPort, { monPort = it }, label = { Text("监控视频端口(8093人脸/8090物体)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(lidarHost, { lidarHost = it }, label = { Text("LiDAR 云 IP") }, singleLine = true)
                OutlinedTextField(lidarPort, { lidarPort = it }, label = { Text("LiDAR 端口(默认 8095)") },
                    keyboardOptions = numKb, singleLine = true)
            }
        },
        confirmButton = {
            TextButton(onClick = {
                vm.setServer(host, port.toIntOrNull() ?: 8765, token)
                vm.setLidarServer(lidarHost, lidarPort.toIntOrNull() ?: 8095)
                vm.changeMonitorPort(monPort.toIntOrNull() ?: 8093)
                onDismiss()
            }) { Text("保存") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } }
    )
}
