package com.yiyuan.smarthome.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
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
import androidx.compose.ui.graphics.PointMode
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.yiyuan.smarthome.AppViewModel
import com.yiyuan.smarthome.UiState
import com.yiyuan.smarthome.data.DeviceState
import com.yiyuan.smarthome.data.RadarTarget
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

private val Accent = Color(0xFF0A84FF)        // iOS 系统蓝
private val CardBg = Color(0xFFFFFFFF)        // 白卡
private val SubText = Color(0xFF8A8D94)        // 次要文字灰
private val CardShape = RoundedCornerShape(20.dp)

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
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(40.dp).background(
                    if (d.on) Accent.copy(alpha = 0.15f) else Color(0xFFEFF1F4), CircleShape),
                    contentAlignment = Alignment.Center) {
                    Icon(deviceIcon(d.type), null, tint = if (d.on) Accent else SubText)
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
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = Modifier.fillMaxWidth()) {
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
                Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = Modifier.fillMaxWidth()) {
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
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = Modifier.fillMaxWidth()) {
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
    Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = modifier) {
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

/* ============================ 雷达 / LiDAR 点云(拉原始数据本地渲染) ============================ */

private val CLASS_COLOR = mapOf(
    "car" to Color(0xFF3CA0FF), "ebike" to Color(0xFFFFD246),
    "ped" to Color(0xFFFF4646), "truck" to Color(0xFFFF963C),
)
private const val LIDAR_R = 35f   // BEV 半径(米),与云端 render 一致

@Composable
fun RadarScreen(ui: UiState) {
    val f = ui.lidar
    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dot(f?.live == true)
            Spacer(Modifier.width(8.dp))
            val st = when { f == null -> "等待数据" ; f.live -> "LIVE" ; else -> "STALE(无实时上传)" }
            Text("LiDAR 点云 · $st", fontWeight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            if (f != null) Text("帧${f.fid} · ${f.npts}点 · ${f.srcfps.f1()}fps",
                style = MaterialTheme.typography.bodySmall, color = Color.Gray)
        }
        Spacer(Modifier.height(8.dp))
        Box(Modifier.fillMaxWidth().weight(1f).background(Color(0xFF06100A), RoundedCornerShape(16.dp))) {
            Canvas(Modifier.fillMaxSize().padding(10.dp)) {
                val s = min(size.width, size.height); val half = s / 2f
                val cx = size.width / 2f; val cy = size.height / 2f
                fun sx(x: Float) = cx + x / LIDAR_R * half
                fun sy(y: Float) = cy - y / LIDAR_R * half
                for (m in intArrayOf(10, 20, 30))
                    drawCircle(Color(0xFF1E3A24), m / LIDAR_R * half, Offset(cx, cy), style = Stroke(1.2f))
                drawLine(Color(0xFF14241A), Offset(cx, cy - half), Offset(cx, cy + half), 1f)
                drawLine(Color(0xFF14241A), Offset(cx - half, cy), Offset(cx + half, cy), 1f)
                // 点云:按高度分 8 段批量上色(本地渲染)
                val pts = f?.pts ?: emptyList()
                if (pts.isNotEmpty()) {
                    val bands = Array(8) { ArrayList<Offset>() }
                    pts.forEach { p ->
                        if (p.size >= 3 && (p[0] * p[0] + p[1] * p[1]) < LIDAR_R * LIDAR_R) {
                            val t = (((p[2] + 2f) / 6f).coerceIn(0f, 1f) * 7).toInt().coerceIn(0, 7)
                            bands[t].add(Offset(sx(p[0]), sy(p[1])))
                        }
                    }
                    bands.forEachIndexed { i, list ->
                        if (list.isNotEmpty()) drawPoints(list, PointMode.Points, heightColor(i / 7f), 3f)
                    }
                }
                // 传感器(中心红三角)
                drawPath(Path().apply { moveTo(cx, cy - 8); lineTo(cx - 7, cy + 6); lineTo(cx + 7, cy + 6); close() },
                    Color(0xFFFF4040))
                // 检测框
                f?.obj?.forEach { o ->
                    val col = CLASS_COLOR[o.c] ?: Color.LightGray
                    val w = if (o.c == "car" || o.c == "truck") 0.045f * s else 0.028f * s
                    val h = if (o.c == "car" || o.c == "truck") 0.065f * s else 0.044f * s
                    drawRect(col, topLeft = Offset(sx(o.x) - w / 2, sy(o.y) - h / 2),
                        size = androidx.compose.ui.geometry.Size(w, h), style = Stroke(2.5f))
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        val counts = (f?.obj ?: emptyList()).groupingBy { it.c }.eachCount()
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Legend(CLASS_COLOR["car"]!!, "车 ${counts["car"] ?: 0}")
            Legend(CLASS_COLOR["ebike"]!!, "电动车 ${counts["ebike"] ?: 0}")
            Legend(CLASS_COLOR["ped"]!!, "行人 ${counts["ped"] ?: 0}")
            Legend(CLASS_COLOR["truck"]!!, "卡车 ${counts["truck"] ?: 0}")
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            items(f?.obj ?: emptyList()) { o ->
                Card(colors = CardDefaults.cardColors(containerColor = CardBg), elevation = CardDefaults.cardElevation(defaultElevation = 1.5.dp), shape = CardShape, modifier = Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                        Box(Modifier.size(10.dp).background(CLASS_COLOR[o.c] ?: Color.Gray, CircleShape))
                        Text(o.c, fontWeight = FontWeight.Bold, color = CLASS_COLOR[o.c] ?: Color.White)
                        Text("x ${o.x.f1()}m"); Text("y ${o.y.f1()}m")
                        Text("距 ${kotlin.math.sqrt(o.x * o.x + o.y * o.y).f1()}m")
                    }
                }
            }
        }
    }
}

// 高度→颜色(复刻云端 hcol 的 jet 风格)
private fun heightColor(t: Float): Color {
    val r = (1.5f - kotlin.math.abs(4 * t - 3)).coerceIn(0f, 1f)
    val g = (1.5f - kotlin.math.abs(4 * t - 2)).coerceIn(0f, 1f)
    val b = (1.5f - kotlin.math.abs(4 * t - 1)).coerceIn(0f, 1f)
    return Color(r, g, b)
}

@Composable private fun Legend(c: Color, t: String) = Row(verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(10.dp).background(c, CircleShape)); Spacer(Modifier.width(4.dp))
    Text(t, style = MaterialTheme.typography.labelSmall, color = Color.Gray)
}

/* ============================ 监控(板子 MJPEG 视频流) ============================ */

@Composable
fun MonitorScreen(ui: UiState) {
    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dot(ui.monitor != null)
            Spacer(Modifier.width(8.dp))
            Text("RK3568 视频流 · ${ui.monitorStatus}", fontWeight = FontWeight.Medium)
        }
        Spacer(Modifier.height(8.dp))
        Box(Modifier.fillMaxWidth().weight(1f).background(Color.Black, CardShape),
            contentAlignment = Alignment.Center) {
            val bmp = ui.monitor
            if (bmp != null) {
                Image(bmp, contentDescription = "视频流", modifier = Modifier.fillMaxWidth(),
                    contentScale = ContentScale.Fit)
            } else {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    CircularProgressIndicator(color = Accent)
                    Spacer(Modifier.height(12.dp))
                    Text(ui.monitorStatus, color = Color.White)
                    Spacer(Modifier.height(4.dp))
                    Text("设置里可改监控端口(8090 物体检测 / 8093 人脸)",
                        style = MaterialTheme.typography.bodySmall, color = Color(0xFFAAAAAA))
                }
            }
        }
    }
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
