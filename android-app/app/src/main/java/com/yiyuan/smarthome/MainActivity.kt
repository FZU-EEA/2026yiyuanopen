package com.yiyuan.smarthome

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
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
import com.yiyuan.smarthome.ui.RadarScreen
import com.yiyuan.smarthome.ui.SensorScreen

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val startDemo = intent.getBooleanExtra("demo", false)  // CI 预览:--ez demo true
        setContent { MaterialTheme(colorScheme = darkColorScheme()) { AppRoot(startDemo = startDemo) } }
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
    var radarPermGranted by remember { mutableStateOf(false) }

    val permLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        radarPermGranted = result.values.all { it }
        if (radarPermGranted) vm.startRadar()
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(listOf("设备控制", "传感器 EC200U", "雷达")[tab]) },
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
                    if (!ui.demoMode) {                       // 演示用假数据,不必申请蓝牙/定位
                        if (!radarPermGranted) permLauncher.launch(blePerms()) else vm.startRadar()
                    }
                }, icon = { Icon(Icons.Default.Radar, null) }, label = { Text("雷达") })
            }
        }
    ) { pad ->
        Box(Modifier.padding(pad)) {
            when (tab) {
                0 -> DevicesScreen(ui, vm)
                1 -> SensorScreen(ui)
                2 -> RadarScreen(ui)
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
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("后端服务器") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(host, { host = it }, label = { Text("板子 IP") }, singleLine = true)
                OutlinedTextField(port, { port = it }, label = { Text("端口(部署 8765)") },
                    keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = KeyboardType.Number),
                    singleLine = true)
                OutlinedTextField(token, { token = it }, label = { Text("Token(同局域网可留空)") }, singleLine = true)
            }
        },
        confirmButton = {
            TextButton(onClick = {
                vm.setServer(host, port.toIntOrNull() ?: 8765, token); onDismiss()
            }) { Text("连接") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } }
    )
}
