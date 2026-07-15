package com.yiyuan.smarthome.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bluetooth
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yiyuan.smarthome.data.EspProvBle

/**
 * ESP32 直连蓝牙配网页(免板子):扫描附近设备 → 选中 → 填 Wi-Fi → 写进设备,
 * 设备连上 Wi-Fi 后会自动连 114 云端 MQTT(固件 netprov.py 负责)。
 */
@Composable
fun EspProvisionScreen(demo: Boolean, onClose: () -> Unit) {
    val ctx = LocalContext.current
    val ble = remember { EspProvBle(ctx.applicationContext) }
    val st by ble.state.collectAsState()
    DisposableEffect(Unit) { onDispose { ble.reset() } }
    BackHandler(onBack = onClose)

    var ssid by remember { mutableStateOf("") }
    var pass by remember { mutableStateOf("") }
    var selAddr by remember { mutableStateOf("") }

    val perms = remember {
        if (Build.VERSION.SDK_INT >= 31)
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
    }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { r -> if (r.values.all { it }) ble.startScan() }
    fun scan() {
        val ok = perms.all { ctx.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
        if (ok) ble.startScan() else launcher.launch(perms)
    }

    val done = st.phase == EspProvBle.Phase.DONE
    val busy = st.phase == EspProvBle.Phase.CONNECTING || st.phase == EspProvBle.Phase.WRITING ||
        st.phase == EspProvBle.Phase.WAITING
    val statusColor = when (st.phase) {
        EspProvBle.Phase.DONE -> Color(0xFF56E39F)
        EspProvBle.Phase.FAILED, EspProvBle.Phase.UNSUPPORTED -> Color(0xFFFF7A6B)
        else -> Color(0xFF6FB4FF)
    }

    Surface(Modifier.fillMaxSize(), color = Color(0xFF0B0F14)) {
        Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()
            .padding(horizontal = 16.dp)) {
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onClose) { Icon(Icons.Filled.Close, "关闭", tint = Color.White) }
                Column(Modifier.weight(1f)) {
                    Text("设备直连配网 · ESP32", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    Text(st.msg, color = statusColor, fontSize = 12.sp)
                }
            }

            if (done) {
                Column(Modifier.fillMaxWidth().padding(top = 40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Filled.CheckCircle, null, Modifier.size(64.dp), tint = Color(0xFF56E39F))
                    Spacer(Modifier.height(16.dp))
                    Text("配网成功", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 20.sp)
                    if (st.ip.isNotBlank())
                        Text("设备 IP ${st.ip} · 已自动连 114 云端", color = Color(0x99FFFFFF),
                            fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp))
                    Spacer(Modifier.height(24.dp))
                    Button(onClick = onClose, colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2FA36B))) {
                        Text("完成")
                    }
                }
                return@Column
            }

            Button(onClick = { scan() }, enabled = st.phase != EspProvBle.Phase.SCANNING && !busy,
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2F6DF6))) {
                if (st.phase == EspProvBle.Phase.SCANNING) {
                    CircularProgressIndicator(Modifier.size(16.dp), color = Color.White, strokeWidth = 2.dp)
                    Spacer(Modifier.width(8.dp)); Text("扫描中…")
                } else { Icon(Icons.Filled.Bluetooth, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("扫描附近设备") }
            }
            Spacer(Modifier.height(6.dp))
            Text("选中你的 ESP32(名字如 Radar-XXXX / 你固件里设的广播名)", color = Color(0x77FFFFFF), fontSize = 11.sp)
            Spacer(Modifier.height(8.dp))

            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(st.devices, key = { it.addr }) { d ->
                    val sel = d.addr == selAddr
                    Surface(color = if (sel) Color(0xFF15304A) else Color(0xFF11202B),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth().then(pressScale(RoundedCornerShape(12.dp)) { selAddr = d.addr })) {
                        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Filled.Bluetooth, null, Modifier.size(20.dp),
                                tint = if (sel) Color(0xFF6FB4FF) else Color(0x88FFFFFF))
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)) {
                                Text(d.name, color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                                Text(d.addr, color = Color(0x66FFFFFF), fontSize = 11.sp)
                            }
                            Text("${d.rssi} dBm", color = Color(0x88FFFFFF), fontSize = 11.sp)
                            if (sel) { Spacer(Modifier.width(8.dp)); Icon(Icons.Filled.CheckCircle, null, Modifier.size(18.dp), tint = Color(0xFF6FB4FF)) }
                        }
                    }
                }
            }

            OutlinedTextField(ssid, { ssid = it }, singleLine = true,
                label = { Text("Wi-Fi 名称(SSID)") }, leadingIcon = { Icon(Icons.Filled.Wifi, null) },
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            OutlinedTextField(pass, { pass = it }, singleLine = true,
                label = { Text("Wi-Fi 密码") }, visualTransformation = PasswordVisualTransformation(),
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            Button(
                onClick = { ble.provision(selAddr, ssid.trim(), pass) },
                enabled = selAddr.isNotBlank() && ssid.isNotBlank() && !busy,
                modifier = Modifier.fillMaxWidth().padding(top = 10.dp, bottom = 10.dp),
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2FA36B)),
            ) {
                if (busy) { CircularProgressIndicator(Modifier.size(16.dp), color = Color.White, strokeWidth = 2.dp); Spacer(Modifier.width(8.dp)) }
                Text(if (busy) "配网中…" else "写入并配网")
            }
        }
    }
}
