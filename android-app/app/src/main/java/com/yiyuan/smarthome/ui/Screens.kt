package com.yiyuan.smarthome.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yiyuan.smarthome.AppViewModel
import com.yiyuan.smarthome.UiState
import com.yiyuan.smarthome.data.DeviceState
import com.yiyuan.smarthome.data.RadarTarget
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

private val Accent = Color(0xFF7C9CFF)
private val CardBg = Color(0xFF1B1D22)

/* ============================ 设备控制 ============================ */

@Composable
fun DevicesScreen(ui: UiState, vm: AppViewModel) {
    if (ui.rooms.isEmpty() && !ui.connected) { Loading(ui.statusLine); return }
    LazyColumn(
        Modifier.fillMaxSize().padding(horizontal = 12.dp),
        contentPadding = PaddingValues(vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item { PowerCard(ui) }

        if (ui.scenes.isNotEmpty()) item {
            SectionTitle("场景")
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(ui.scenes) { sc ->
                    val c = if (sc.color != 0L) Color(sc.color or 0xFF000000) else Accent
                    SuggestionChip(onClick = { vm.activateScene(sc.id) },
                        label = { Text(sc.name) },
                        icon = { Icon(Icons.Default.AutoAwesome, null, tint = c, modifier = Modifier.size(18.dp)) })
                }
            }
        }

        item {
            SectionTitle("安防模式")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("disarm" to "撤防", "home" to "在家", "away" to "离家", "sleep" to "睡眠").forEach { (id, lab) ->
                    FilterChip(ui.securityMode == id, { vm.setSecurityMode(id) }, { Text(lab) })
                }
            }
        }

        if (ui.family.isNotEmpty()) item {
            SectionTitle("家人在场")
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(ui.family) { m ->
                    FilterChip(m.present, { vm.setPresence(m.id, !m.present) },
                        { Text(m.name) },
                        leadingIcon = { Icon(if (m.present) Icons.Default.Person else Icons.Outlined.PersonOff, null, Modifier.size(18.dp)) })
                }
            }
        }

        ui.rooms.forEach { room ->
            val t = ui.telemetry[room.id]
            item {
                Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(room.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.weight(1f))
                    if (t != null) Text("${t.temperature.f1()}°C · ${t.humidity.f0()}% · ${t.powerW.f0()}W",
                        style = MaterialTheme.typography.bodySmall, color = Color.Gray)
                }
            }
            items(room.devices) { d -> DeviceCard(d, vm) }
        }
        item { Spacer(Modifier.height(8.dp)) }
    }
}

private fun deviceIcon(type: String): ImageVector = when (type) {
    "light" -> Icons.Default.Lightbulb
    "ac" -> Icons.Default.AcUnit
    "tv" -> Icons.Default.Tv
    "fan" -> Icons.Default.Air
    "curtain" -> Icons.Default.Curtains
    "speaker" -> Icons.Default.Speaker
    "humi", "water" -> Icons.Default.WaterDrop
    "robot" -> Icons.Default.SmartToy
    else -> Icons.Default.Power
}

@Composable
private fun DeviceCard(d: DeviceState, vm: AppViewModel) {
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(40.dp).background(
                    if (d.on) Accent.copy(alpha = 0.18f) else Color.White.copy(alpha = 0.05f), CircleShape),
                    contentAlignment = Alignment.Center) {
                    Icon(deviceIcon(d.type), null, tint = if (d.on) Accent else Color.Gray)
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(d.name, fontWeight = FontWeight.Medium)
                    Text(if (d.valueLabel.isNotBlank()) d.valueLabel else if (d.on) "已开启" else "已关闭",
                        style = MaterialTheme.typography.bodySmall, color = Color.Gray)
                }
                Switch(d.on, { vm.toggleDevice(d.id) })
            }
            if (d.max > d.min) {
                var v by remember(d.id, d.value) { mutableStateOf(d.value.toFloat()) }
                Slider(v.coerceIn(d.min.toFloat(), d.max.toFloat()), { v = it },
                    onValueChangeFinished = { vm.setDeviceValue(d.id, v.toDouble()) },
                    valueRange = d.min.toFloat()..d.max.toFloat(), enabled = d.on)
            }
        }
    }
}

@Composable
private fun PowerCard(ui: UiState) {
    val total = ui.telemetry.values.sumOf { it.powerW }
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Bolt, null, tint = Accent)
                Spacer(Modifier.width(8.dp))
                Text("总功率", color = Color.Gray)
                Spacer(Modifier.weight(1f))
                Text("${total.f0()} W", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
            if (ui.powerHistory.size > 1) {
                Spacer(Modifier.height(8.dp))
                Sparkline(ui.powerHistory, Accent, Modifier.fillMaxWidth().height(56.dp))
            }
        }
    }
}

/* ============================ EC200U 传感器 ============================ */

@Composable
fun SensorScreen(ui: UiState) {
    val m = ui.ec200u
    if (m == null && !ui.connected) { Loading(ui.statusLine); return }
    LazyColumn(Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Dot(ui.ec200uHasData)
                Spacer(Modifier.width(6.dp))
                Text(if (ui.ec200uHasData) "EC200U 在线" else "暂无 EC200U 数据", color = Color.Gray)
            }
        }
        if (ui.asr.isNotBlank()) item {
            Card(colors = CardDefaults.cardColors(containerColor = Accent.copy(alpha = 0.14f)), modifier = Modifier.fillMaxWidth()) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Mic, null, tint = Accent)
                    Spacer(Modifier.width(10.dp))
                    Column { Text("语音识别", style = MaterialTheme.typography.labelMedium, color = Color.Gray)
                        Text(ui.asr, style = MaterialTheme.typography.titleMedium) }
                }
            }
        }
        if (m != null) {
            if (ui.heartHistory.size > 1) item {
                Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Favorite, null, tint = Color(0xFFEF5350))
                            Spacer(Modifier.width(8.dp)); Text("心率", color = Color.Gray)
                            Spacer(Modifier.weight(1f))
                            Text("${m.heartBpm ?: "—"} bpm", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                        }
                        Spacer(Modifier.height(8.dp))
                        Sparkline(ui.heartHistory, Color(0xFFEF5350), Modifier.fillMaxWidth().height(48.dp))
                    }
                }
            }
            item { GpsCard(m.lat, m.lon, m.alt, m.sats, m.fix) }
            item { Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Metric(Icons.Default.Thermostat, "温度", m.temp?.let { "${it.f1()}°C" }, Modifier.weight(1f))
                Metric(Icons.Default.WaterDrop, "湿度", m.humi?.let { "${it.f0()}%" }, Modifier.weight(1f)) } }
            item { Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Metric(Icons.Default.LightMode, "光照", m.ldr?.toString(), Modifier.weight(1f))
                Metric(Icons.Default.Speed, "速度", m.spd?.let { "${it.f1()}km/h" }, Modifier.weight(1f)) } }
            item { Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Metric(Icons.Default.Vibration, "加速度", m.aMs2?.let { "${it.f2()}m/s²" }, Modifier.weight(1f))
                Metric(Icons.Default.Schedule, "UTC", m.utc, Modifier.weight(1f)) } }
        }
    }
}

@Composable
private fun GpsCard(lat: Double?, lon: Double?, alt: Double?, sats: Int?, fix: String?) {
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.LocationOn, null, tint = Accent)
                Spacer(Modifier.width(8.dp)); Text("GPS 定位", fontWeight = FontWeight.Medium)
                Spacer(Modifier.weight(1f))
                Text(fix ?: "无信号", color = if (fix == "3D" || fix == "2D") Color(0xFF4CAF50) else Color.Gray)
            }
            Spacer(Modifier.height(8.dp))
            Row {
                Column(Modifier.weight(1f)) {
                    Text("纬度", style = MaterialTheme.typography.labelSmall, color = Color.Gray)
                    Text(lat?.let { "%.5f".format(it) } ?: "—") }
                Column(Modifier.weight(1f)) {
                    Text("经度", style = MaterialTheme.typography.labelSmall, color = Color.Gray)
                    Text(lon?.let { "%.5f".format(it) } ?: "—") }
                Column(Modifier.weight(1f)) {
                    Text("海拔/卫星", style = MaterialTheme.typography.labelSmall, color = Color.Gray)
                    Text("${alt?.f0() ?: "—"}m · ${sats ?: 0}") }
            }
        }
    }
}

@Composable
private fun Metric(icon: ImageVector, label: String, value: String?, modifier: Modifier = Modifier) {
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = modifier) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(icon, null, tint = Accent, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text(label, style = MaterialTheme.typography.labelMedium, color = Color.Gray)
            }
            Spacer(Modifier.height(4.dp))
            Text(value ?: "—", style = MaterialTheme.typography.titleLarge)
        }
    }
}

/* ============================ 雷达 PPI ============================ */

private const val MAX_RANGE_M = 12f

@Composable
fun RadarScreen(ui: UiState) {
    val r = ui.radar
    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dot(r.connected)
            Spacer(Modifier.width(8.dp))
            Text("雷达:${r.status} · ${r.targets.size} 个目标", fontWeight = FontWeight.Medium)
        }
        Spacer(Modifier.height(8.dp))
        Box(Modifier.fillMaxWidth().weight(1f).background(Color(0xFF0C140C), RoundedCornerShape(16.dp))) {
            Canvas(Modifier.fillMaxSize().padding(12.dp)) {
                val cx = size.width / 2f; val cy = size.height * 0.94f
                val radius = min(size.width / 2f, size.height * 0.9f)
                for (i in 1..3) drawCircle(Color(0xFF244024), radius * i / 3f, Offset(cx, cy),
                    style = Stroke(1.5f))
                listOf(-40f, -20f, 0f, 20f, 40f).forEach { deg ->
                    val a = Math.toRadians(deg.toDouble())
                    drawLine(Color(0xFF1C301C), Offset(cx, cy),
                        Offset(cx + (radius * sin(a)).toFloat(), cy - (radius * cos(a)).toFloat()), 1f)
                }
                r.targets.forEach { t ->
                    val rr = (t.rangeM / MAX_RANGE_M).coerceIn(0f, 1f) * radius
                    val a = Math.toRadians(t.angleDeg.toDouble())
                    val x = cx + (rr * sin(a)).toFloat(); val y = cy - (rr * cos(a)).toFloat()
                    val col = when {
                        t.velocity > 0.3f -> Color(0xFFEF5350)
                        t.velocity < -0.3f -> Color(0xFF66BB6A)
                        else -> Color(0xFFFFCA28)
                    }
                    drawCircle(col.copy(alpha = 0.25f), 18f, Offset(x, y))
                    drawCircle(col, 9f, Offset(x, y))
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Legend(Color(0xFFEF5350), "靠近"); Legend(Color(0xFF66BB6A), "远离"); Legend(Color(0xFFFFCA28), "静止")
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            items(r.targets) { t ->
                Card(colors = CardDefaults.cardColors(containerColor = CardBg), modifier = Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                        Text("#${t.id}", fontWeight = FontWeight.Bold, color = Accent)
                        Text("${t.rangeM.f1()}m"); Text("${t.angleDeg.f0()}°"); Text("${t.velocity.f1()}m/s")
                    }
                }
            }
        }
    }
}

@Composable private fun Legend(c: Color, t: String) = Row(verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(10.dp).background(c, CircleShape)); Spacer(Modifier.width(4.dp))
    Text(t, style = MaterialTheme.typography.labelSmall, color = Color.Gray)
}

/* ============================ 通用组件 ============================ */

@Composable
fun Sparkline(data: List<Double>, color: Color, modifier: Modifier) {
    val mn = data.min(); val mx = data.max(); val span = (mx - mn).takeIf { it > 1e-6 } ?: 1.0
    Canvas(modifier) {
        val n = data.size
        val dx = size.width / (n - 1).coerceAtLeast(1)
        val path = Path()
        data.forEachIndexed { i, v ->
            val x = i * dx
            val y = size.height - ((v - mn) / span).toFloat() * size.height
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        // 渐变填充
        val fill = Path().apply {
            addPath(path); lineTo(size.width, size.height); lineTo(0f, size.height); close()
        }
        drawPath(fill, Brush.verticalGradient(listOf(color.copy(alpha = 0.30f), color.copy(alpha = 0f))))
        drawPath(path, color, style = Stroke(3f))
    }
}

@Composable private fun Loading(status: String) =
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator(color = Accent)
            Spacer(Modifier.height(12.dp)); Text(status, color = Color.Gray)
            Spacer(Modifier.height(4.dp))
            Text("右上角设置里填板子 IP / 端口", style = MaterialTheme.typography.bodySmall, color = Color.Gray)
        }
    }

@Composable private fun Dot(ok: Boolean) =
    Box(Modifier.size(10.dp).background(if (ok) Color(0xFF4CAF50) else Color(0xFFFF7043), CircleShape))

@Composable private fun SectionTitle(t: String) =
    Text(t, style = MaterialTheme.typography.titleSmall, color = Color.Gray)

private fun Double.f0() = "%.0f".format(this)
private fun Double.f1() = "%.1f".format(this)
private fun Double.f2() = "%.2f".format(this)
private fun Float.f0() = "%.0f".format(this)
private fun Float.f1() = "%.1f".format(this)
