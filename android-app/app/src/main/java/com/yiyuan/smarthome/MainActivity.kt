package com.yiyuan.smarthome

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.yiyuan.smarthome.ui.DevicesScreen
import com.yiyuan.smarthome.ui.MonitorScreen
import com.yiyuan.smarthome.ui.RadarScreen
import com.yiyuan.smarthome.ui.SensorScreen

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startDemo = intent.getBooleanExtra("demo", false)  // CI 预览:--ez demo true
        setContent { com.yiyuan.smarthome.ui.AppTheme { AppRoot(startDemo = startDemo) } }
    }
}

private fun blePerms(): Array<String> =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
        arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
    else
        arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)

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

    Scaffold(
        snackbarHost = { SnackbarHost(snackbar) },
        topBar = {
            TopAppBar(
                title = { Text(listOf("设备控制", "传感器 EC200U", "雷达", "监控")[tab]) },
                actions = {
                    StatusDot(ui.connected || ui.demoMode)
                    TextButton(onClick = { vm.toggleDemo() }) {
                        Text(if (ui.demoMode) "实时" else "演示")
                    }
                    IconButton(onClick = { showSettings = true }) {
                        Icon(Icons.Default.Settings, "设置")
                    }
                }
            )
        },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(tab == 0, { tab = 0 },
                    icon = { Icon(Icons.Default.Lightbulb, null) }, label = { Text("设备") })
                NavigationBarItem(tab == 1, { tab = 1 },
                    icon = { Icon(Icons.Default.Sensors, null) }, label = { Text("传感器") })
                NavigationBarItem(tab == 2, {
                    tab = 2
                    if (!ui.demoMode) vm.startLidar()        // LiDAR 走 HTTP,无需蓝牙
                }, icon = { Icon(Icons.Default.Radar, null) }, label = { Text("雷达") })
                NavigationBarItem(tab == 3, { tab = 3 },
                    icon = { Icon(Icons.Default.Videocam, null) }, label = { Text("监控") })
            }
        }
    ) { pad ->
        Box(Modifier.padding(pad)) {
            when (tab) {
                0 -> DevicesScreen(ui, vm)
                1 -> SensorScreen(ui)
                2 -> RadarScreen(ui)
                3 -> MonitorScreen(ui)
            }
        }
    }

    if (showSettings) ServerSettingsDialog(vm, onDismiss = { showSettings = false })
}

@Composable
private fun StatusDot(connected: Boolean) {
    Box(Modifier.padding(end = 4.dp), contentAlignment = Alignment.Center) {
        Text(
            if (connected) "● 在线" else "● 离线",
            color = if (connected) Color(0xFF4CAF50) else Color(0xFFFF7043),
            style = MaterialTheme.typography.labelMedium
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ServerSettingsDialog(vm: AppViewModel, onDismiss: () -> Unit) {
    var host by remember { mutableStateOf(vm.client.host) }
    var port by remember { mutableStateOf(vm.client.port.toString()) }
    var token by remember { mutableStateOf(vm.client.token) }
    var lidarHost by remember { mutableStateOf(vm.lidarClient.host) }
    var lidarPort by remember { mutableStateOf(vm.lidarClient.port.toString()) }
    var monPort by remember { mutableStateOf(vm.monitorPort.toString()) }
    val numKb = androidx.compose.foundation.text.KeyboardOptions(keyboardType = KeyboardType.Number)
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("服务器设置") },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                OutlinedTextField(host, { host = it }, label = { Text("板子 IP") }, singleLine = true)
                OutlinedTextField(port, { port = it }, label = { Text("端口(部署 8765)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(token, { token = it }, label = { Text("Token(同局域网可留空)") }, singleLine = true)
                OutlinedTextField(monPort, { monPort = it }, label = { Text("监控视频端口(8090物体/8093人脸)") },
                    keyboardOptions = numKb, singleLine = true)
                OutlinedTextField(lidarHost, { lidarHost = it }, label = { Text("LiDAR 云 IP(默认 114.66.31.212)") }, singleLine = true)
                OutlinedTextField(lidarPort, { lidarPort = it }, label = { Text("LiDAR 端口(默认 8095)") },
                    keyboardOptions = numKb, singleLine = true)
            }
        },
        confirmButton = {
            TextButton(onClick = {
                vm.setServer(host, port.toIntOrNull() ?: 8765, token)
                vm.setLidarServer(lidarHost, lidarPort.toIntOrNull() ?: 8095)
                vm.changeMonitorPort(monPort.toIntOrNull() ?: 8090)
                onDismiss()
            }) { Text("连接") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } }
    )
}
