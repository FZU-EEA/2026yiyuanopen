package com.yiyuan.smarthome.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.yiyuan.smarthome.AppViewModel
import com.yiyuan.smarthome.UiState
import com.yiyuan.smarthome.data.DeviceState
import com.yiyuan.smarthome.data.Ec200uMetrics
import com.yiyuan.smarthome.data.RadarTarget
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

/* ============================ 设备控制 ============================ */

@Composable
fun DevicesScreen(ui: UiState, vm: AppViewModel) {
    LazyColumn(
        Modifier.fillMaxSize().padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item { Text(ui.statusLine, style = MaterialTheme.typography.bodySmall, color = Color.Gray) }

        if (ui.scenes.isNotEmpty()) item {
            SectionTitle("场景")
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(ui.scenes) { sc ->
                    AssistChip(onClick = { vm.activateScene(sc.id) }, label = { Text(sc.name) })
                }
            }
        }

        item {
            SectionTitle("安防模式")
            val modes = listOf("disarm" to "撤防", "home" to "在家", "away" to "离家", "sleep" to "睡眠")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                modes.forEach { (id, label) ->
                    FilterChip(selected = ui.securityMode == id,
                        onClick = { vm.setSecurityMode(id) }, label = { Text(label) })
                }
            }
        }

        if (ui.family.isNotEmpty()) item {
            SectionTitle("家人在场")
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(ui.family) { m ->
                    FilterChip(selected = m.present,
                        onClick = { vm.setPresence(m.id, !m.present) },
                        label = { Text(m.name + if (m.present) " ✓" else "") })
                }
            }
        }

        ui.rooms.forEach { room ->
            item {
                val t = ui.telemetry[room.id]
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(room.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.weight(1f))
                    if (t != null) Text("${t.temperature.fmt1()}°C · ${t.humidity.fmt0()}% · ${t.powerW.fmt0()}W",
                        style = MaterialTheme.typography.bodySmall, color = Color.Gray)
                }
            }
            items(room.devices) { dev -> DeviceCard(dev, vm) }
        }
    }
}

@Composable
private fun DeviceCard(dev: DeviceState, vm: AppViewModel) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(dev.name, fontWeight = FontWeight.Medium)
                    if (dev.valueLabel.isNotBlank())
                        Text(dev.valueLabel, style = MaterialTheme.typography.bodySmall, color = Color.Gray)
                }
                Switch(checked = dev.on, onCheckedChange = { vm.toggleDevice(dev.id) })
            }
            if (dev.max > dev.min) {
                var v by remember(dev.id, dev.value) { mutableStateOf(dev.value.toFloat()) }
                Slider(
                    value = v.coerceIn(dev.min.toFloat(), dev.max.toFloat()),
                    onValueChange = { v = it },
                    onValueChangeFinished = { vm.setDeviceValue(dev.id, v.toDouble()) },
                    valueRange = dev.min.toFloat()..dev.max.toFloat(),
                    enabled = dev.on
                )
            }
        }
    }
}

/* ============================ EC200U 传感器 ============================ */

@Composable
fun SensorScreen(ui: UiState) {
    val m = ui.ec200u
    LazyColumn(Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text(if (ui.ec200uHasData) "EC200U 在线" else "暂无 EC200U 数据",
                color = if (ui.ec200uHasData) Color(0xFF4CAF50) else Color.Gray)
        }
        if (ui.asr.isNotBlank()) item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text("语音识别 (ASR)", style = MaterialTheme.typography.labelMedium, color = Color.Gray)
                    Text(ui.asr, style = MaterialTheme.typography.titleMedium)
                }
            }
        }
        if (m != null) {
            item { MetricRow("温度", m.temp?.let { "${it.fmt1()} °C" }, "湿度", m.humi?.let { "${it.fmt0()} %" }) }
            item { MetricRow("心率", m.heartBpm?.let { "$it bpm" }, "光照", m.ldr?.let { "$it" }) }
            item { MetricRow("GPS 纬度", m.lat?.let { "%.5f".format(it) }, "GPS 经度", m.lon?.let { "%.5f".format(it) }) }
            item { MetricRow("海拔", m.alt?.let { "${it.fmt1()} m" }, "速度", m.spd?.let { "${it.fmt1()} km/h" }) }
            item { MetricRow("卫星数", m.sats?.toString(), "定位", m.fix) }
            item { MetricRow("加速度", m.aMs2?.let { "${it.fmt2()} m/s²" }, "UTC", m.utc) }
            item { MetricRow("ax", m.ax?.fmt2(), "ay / az", "${m.ay?.fmt2() ?: "-"} / ${m.az?.fmt2() ?: "-"}") }
        }
    }
}

@Composable
private fun MetricRow(l1: String, v1: String?, l2: String, v2: String?) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        MetricCard(l1, v1, Modifier.weight(1f))
        MetricCard(l2, v2, Modifier.weight(1f))
    }
}

@Composable
private fun MetricCard(label: String, value: String?, modifier: Modifier = Modifier) {
    Card(modifier) {
        Column(Modifier.padding(12.dp)) {
            Text(label, style = MaterialTheme.typography.labelMedium, color = Color.Gray)
            Text(value ?: "—", style = MaterialTheme.typography.titleLarge)
        }
    }
}

/* ============================ 雷达 PPI ============================ */

private const val MAX_RANGE_M = 15f

@Composable
fun RadarScreen(ui: UiState) {
    val r = ui.radar
    Column(Modifier.fillMaxSize().padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp), contentAlignment = Alignment.Center) {
                Surface(shape = CircleShape, color = if (r.connected) Color(0xFF4CAF50) else Color(0xFFFF7043)) {
                    Spacer(Modifier.size(10.dp))
                }
            }
            Spacer(Modifier.width(8.dp))
            Text("雷达:${r.status} · ${r.targets.size} 个目标")
        }
        Spacer(Modifier.height(8.dp))
        Canvas(Modifier.fillMaxWidth().weight(1f)) {
            val cx = size.width / 2f
            val cy = size.height * 0.92f
            val radius = min(size.width / 2f, size.height * 0.85f)
            // 距离环
            for (i in 1..3) {
                val rr = radius * i / 3f
                drawCircle(Color(0xFF2A3A2A), rr, Offset(cx, cy), style = androidx.compose.ui.graphics.drawscope.Stroke(1.5f))
            }
            // ±40° 扇形边界
            listOf(-40f, -20f, 0f, 20f, 40f).forEach { deg ->
                val a = Math.toRadians(deg.toDouble())
                drawLine(Color(0xFF223322),
                    Offset(cx, cy),
                    Offset(cx + (radius * sin(a)).toFloat(), cy - (radius * cos(a)).toFloat()),
                    1f)
            }
            // 目标
            r.targets.forEach { t ->
                val rr = (t.rangeM / MAX_RANGE_M).coerceIn(0f, 1f) * radius
                val a = Math.toRadians(t.angleDeg.toDouble())
                val x = cx + (rr * sin(a)).toFloat()
                val y = cy - (rr * cos(a)).toFloat()
                val col = when {
                    t.velocity > 0.3f -> Color(0xFFEF5350)   // 靠近=红
                    t.velocity < -0.3f -> Color(0xFF66BB6A)  // 远离=绿
                    else -> Color(0xFFFFCA28)                // 静止=黄
                }
                drawCircle(col, 10f, Offset(x, y))
            }
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            items(ui.radar.targets) { t -> TargetRow(t) }
        }
    }
}

@Composable
private fun TargetRow(t: RadarTarget) {
    Card(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("#${t.id}", fontWeight = FontWeight.Bold)
            Text("距离 ${t.rangeM.fmt1()}m")
            Text("角度 ${t.angleDeg.fmt0()}°")
            Text("速度 ${t.velocity.fmt1()}m/s")
        }
    }
}

/* ============================ 工具 ============================ */

@Composable
private fun SectionTitle(t: String) =
    Text(t, style = MaterialTheme.typography.titleSmall, color = Color.Gray, modifier = Modifier.padding(bottom = 4.dp))

private fun Double.fmt0() = "%.0f".format(this)
private fun Double.fmt1() = "%.1f".format(this)
private fun Double.fmt2() = "%.2f".format(this)
private fun Float.fmt0() = "%.0f".format(this)
private fun Float.fmt1() = "%.1f".format(this)
