package com.yiyuan.smarthome.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bluetooth
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yiyuan.smarthome.data.HumanThereBle

/**
 * 触屏蓝牙遥控(和 tools/touch_control.html 一模一样):
 * 全屏一块"远→近"渐变触摸台,手指按/拖(多指=多目标)生成发光点,
 * 25Hz 经 BLE 写给 humanthere2812,点亮实体 WS2812 光斑条对应位置。
 */
@Composable
fun HumanThereRemoteScreen(demo: Boolean, onClose: () -> Unit) {
    val ctx = LocalContext.current
    val ble = remember { HumanThereBle(ctx.applicationContext) }
    val bleState by ble.state.collectAsState()
    DisposableEffect(Unit) { onDispose { ble.disconnect() } }
    BackHandler(onBack = onClose)

    val needPerms = remember {
        if (Build.VERSION.SDK_INT >= 31)
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
    }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { res -> if (res.values.all { it }) ble.connect() }
    fun requestConnect() {
        val granted = needPerms.all {
            ctx.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
        }
        if (granted) ble.connect() else launcher.launch(needPerms)
    }

    // 触摸点:pointerId -> 台内像素坐标(便于直接绘制)
    val active = remember { mutableStateMapOf<Long, Offset>() }
    var stageSize by remember { mutableStateOf(IntSize.Zero) }
    // demo 假点(归一化 u, vTop),让预览/CI 截图里也有光斑
    val ghost = remember(demo) {
        if (demo) listOf(0.30f to 0.30f, 0.68f to 0.70f) else emptyList()
    }

    fun emit(force: Boolean) {
        val w = stageSize.width.toFloat().coerceAtLeast(1f)
        val h = stageSize.height.toFloat().coerceAtLeast(1f)
        val list = active.values.map { p ->
            val u = (p.x / w).coerceIn(0f, 1f)
            val v = (1f - p.y / h).coerceIn(0f, 1f)   // 台顶=远(v=1),台底=近(v=0)
            u to v
        }
        ble.sendTouches(list, force)
    }

    val phase = bleState.phase
    val statusColor = when (phase) {
        HumanThereBle.Phase.CONNECTED -> Color(0xFF56E39F)
        HumanThereBle.Phase.FAILED, HumanThereBle.Phase.UNSUPPORTED -> Color(0xFFFF7A6B)
        HumanThereBle.Phase.SCANNING, HumanThereBle.Phase.CONNECTING -> Color(0xFF6FB4FF)
        else -> Color(0x99FFFFFF)
    }
    val connected = phase == HumanThereBle.Phase.CONNECTED
    val busy = phase == HumanThereBle.Phase.SCANNING || phase == HumanThereBle.Phase.CONNECTING

    Surface(Modifier.fillMaxSize(), color = Color(0xFF0B0F14)) {
        Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
            // 顶栏:关闭 + 状态 + 连接/断开
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = onClose) {
                    Icon(Icons.Filled.Close, "关闭", tint = Color.White)
                }
                Column(Modifier.weight(1f)) {
                    Text("光斑遥控 · HUMANTHERE", color = Color.White,
                        fontWeight = FontWeight.Bold, fontSize = 16.sp)
                    Text(bleState.msg, color = statusColor, fontSize = 12.sp)
                }
                if (connected) {
                    OutlinedButton(onClick = { ble.disconnect() }) { Text("断开") }
                } else {
                    Button(
                        onClick = { requestConnect() },
                        enabled = !busy,
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2FA36B))
                    ) {
                        Icon(Icons.Filled.Bluetooth, null, Modifier.size(16.dp))
                        Text(if (busy) "连接中…" else "连接蓝牙", Modifier.padding(start = 4.dp))
                    }
                }
                Box(Modifier.width(4.dp))
            }

            // 触摸台
            Box(
                Modifier.fillMaxWidth().weight(1f)
                    .padding(horizontal = 14.dp, vertical = 4.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .background(
                        Brush.verticalGradient(
                            0f to Color(0xFF17263F),   // 顶=远/泛光(冷)
                            0.55f to Color(0xFF3A2418),
                            1f to Color(0xFFA8481E)     // 底=近/聚焦(暖)
                        )
                    )
                    .onSizeChanged { stageSize = it }
                    .pointerInput(Unit) {
                        awaitPointerEventScope {
                            while (true) {
                                val ev = awaitPointerEvent()
                                var anyUp = false
                                for (c in ev.changes) {
                                    if (c.pressed) active[c.id.value] = c.position
                                    else { active.remove(c.id.value); anyUp = true }
                                    c.consume()
                                }
                                emit(force = anyUp)
                            }
                        }
                    }
            ) {
                Text("远 / 泛光 FAR", color = Color(0x8CFFFFFF), fontSize = 13.sp,
                    modifier = Modifier.align(Alignment.TopCenter).padding(top = 10.dp))
                Text("近 / 聚焦 NEAR", color = Color(0x8CFFFFFF), fontSize = 13.sp,
                    modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 10.dp))
                if (active.isEmpty() && ghost.isEmpty()) {
                    Text("触摸 / 拖动这片区域模拟人的位置\n多指 = 多个目标",
                        color = Color(0x66FFFFFF), fontSize = 14.sp,
                        modifier = Modifier.align(Alignment.Center))
                }
                Canvas(Modifier.fillMaxSize()) {
                    ghost.forEach { (u, vt) -> glowDot(Offset(u * size.width, vt * size.height)) }
                    active.values.forEach { p -> glowDot(p) }
                }
            }

            Text(
                "需设备刷 BLE 模式固件(ble_main.py),广播名 humanthere2812 · 与网页遥控同协议",
                color = Color(0x77FFFFFF), fontSize = 11.sp,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp)
            )
        }
    }
}

/** 发光点:白核 → 青蓝 → 透明,外加柔光晕,和 HTML 的 .dot 一致。 */
private fun DrawScope.glowDot(center: Offset) {
    val r = 22.dp.toPx()
    drawCircle(
        Brush.radialGradient(
            0f to Color(0x66A6E4FF),
            1f to Color(0x00A6E4FF),
            center = center, radius = r * 2.4f
        ),
        radius = r * 2.4f, center = center
    )
    drawCircle(
        Brush.radialGradient(
            0f to Color.White,
            0.6f to Color(0xFF7CCBFF),
            1f to Color(0x007CCBFF),
            center = center, radius = r
        ),
        radius = r, center = center
    )
}
