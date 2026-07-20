package com.yiyuan.smarthome.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PointMode
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.yiyuan.smarthome.AppViewModel
import com.yiyuan.smarthome.UiState
import com.yiyuan.smarthome.data.DeviceState
import com.yiyuan.smarthome.data.LampInfo
import com.yiyuan.smarthome.data.MmwaveTarget
import com.yiyuan.smarthome.data.XiaomiDevice
import kotlin.math.cos
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

private val Tile = RoundedCornerShape(20.dp)
private val Tnum = TextStyle(fontFeatureSettings = "tnum")   // 表格数字,实时数值防跳动

/* ═══════════════════ 设备(Apple Home 式瓷砖网格) ═══════════════════ */

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DevicesScreen(ui: UiState, vm: AppViewModel) {
    var sheetId by remember { mutableStateOf<String?>(null) }
    var lampSuffix by remember { mutableStateOf<String?>(null) }
    var xiaomiDid by remember { mutableStateOf<String?>(null) }

    LazyVerticalGrid(
        columns = GridCells.Fixed(2),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (ui.rooms.isEmpty() && !ui.connected) {
            item(span = { GridItemSpan(maxLineSpan) }) {
                Box(Modifier.fillMaxWidth().height(420.dp)) { Loading(ui.statusLine) }
            }
            return@LazyVerticalGrid
        }

        item(span = { GridItemSpan(maxLineSpan) }) { PowerHero(ui) }

        if (ui.scenes.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                SectionTitle("场景")
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(ui.scenes) { sc ->
                        val c = if (sc.color != 0L) Color(sc.color or 0xFF000000) else Tok.Blue
                        GlassSurface(onClick = { vm.activateScene(sc.id) },
                            shape = RoundedCornerShape(20.dp)) {
                            Row(Modifier.padding(start = 10.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                Box(Modifier.size(30.dp).background(c.copy(alpha = 0.15f), CircleShape),
                                    contentAlignment = Alignment.Center) {
                                    Icon(sceneIcon(sc.id, sc.name), null, Modifier.size(17.dp), tint = c)
                                }
                                Spacer(Modifier.width(8.dp))
                                Text(sc.name, fontSize = 15.sp, fontWeight = FontWeight.Medium, color = Tok.Text1)
                            }
                        }
                    }
                }
            }
        }

        item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                SectionTitle("安防")
                val modes = listOf("disarm" to "撤防", "home" to "在家", "away" to "离家", "sleep" to "睡眠")
                SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                    modes.forEachIndexed { i, (id, lab) ->
                        SegmentedButton(
                            selected = ui.securityMode == id,
                            onClick = { vm.setSecurityMode(id) },
                            shape = SegmentedButtonDefaults.itemShape(index = i, count = modes.size),
                            colors = SegmentedButtonDefaults.colors(
                                activeContainerColor = Tok.BlueTint,
                                activeContentColor = Color(0xFF0A5FCC),
                                inactiveContainerColor = Color.White.copy(alpha = 0.55f),
                                inactiveContentColor = Tok.Text2),
                            icon = {},
                            label = { Text(lab, fontSize = 13.sp) },
                        )
                    }
                }
            }
        }

        if (ui.family.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                SectionTitle("家人")
                LazyRow(horizontalArrangement = Arrangement.spacedBy(18.dp),
                    contentPadding = PaddingValues(horizontal = 2.dp)) {
                    items(ui.family) { m ->
                        val tint = if (m.avatarColor != 0L) Color(m.avatarColor or 0xFF000000) else Tok.Blue
                        Column(horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier
                                .then(pressScale(RoundedCornerShape(14.dp)) { vm.setPresence(m.id, !m.present) })
                                .padding(4.dp)) {
                            Box(contentAlignment = Alignment.BottomEnd) {
                                Box(Modifier.size(48.dp)
                                    .background(if (m.present) tint.copy(alpha = 0.28f) else Color.White.copy(alpha = 0.5f), CircleShape),
                                    contentAlignment = Alignment.Center) {
                                    Text(m.name.take(1), fontSize = 18.sp, fontWeight = FontWeight.SemiBold,
                                        color = if (m.present) tint else Tok.Text3)
                                }
                                if (m.present) Box(Modifier.size(13.dp)
                                    .background(Color.White, CircleShape).padding(2.dp)
                                    .background(Tok.Green, CircleShape))
                            }
                            Spacer(Modifier.height(5.dp))
                            Text(m.name, fontSize = 12.sp,
                                color = if (m.present) Tok.Text1 else Tok.Text2)
                        }
                    }
                }
            }
        }

        if (ui.lamps.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                SectionTitle("台灯")
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    ui.lamps.forEach { lamp -> LampCard(lamp, vm) { lampSuffix = lamp.suffix } }
                }
            }
        }

        if (ui.xiaomi.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                SectionTitle("米家")
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    ui.xiaomi.forEach { dev -> XiaomiCard(dev, vm) { xiaomiDid = dev.did } }
                }
            }
        }

        ui.rooms.forEach { room ->
            item(span = { GridItemSpan(maxLineSpan) }) {
                val t = ui.telemetry[room.id]
                Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.Bottom) {
                    Text(room.name, fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Tok.Text1)
                    Spacer(Modifier.weight(1f))
                    if (t != null) Text("${t.temperature.f1()}° · ${t.humidity.f0()}%",
                        fontSize = 13.sp, color = Tok.Text2, style = Tnum)
                }
            }
            gridItems(room.devices, key = { it.id }) { d ->
                DeviceTile(d, onToggle = { vm.toggleDevice(d.id) }, onDetail = { sheetId = d.id })
            }
        }
    }

    val sheetDev = sheetId?.let { id -> ui.rooms.flatMap { it.devices }.find { it.id == id } }
    if (sheetDev != null) {
        ModalBottomSheet(onDismissRequest = { sheetId = null }, containerColor = Tok.Card) {
            DeviceDetail(sheetDev, vm)
        }
    }
    val lamp = lampSuffix?.let { s -> ui.lamps.find { it.suffix == s } }
    if (lamp != null) {
        ModalBottomSheet(onDismissRequest = { lampSuffix = null }, containerColor = Tok.Card) {
            LampDetail(lamp, vm)
        }
    }
    val mi = xiaomiDid?.let { id -> ui.xiaomi.find { it.did == id } }
    if (mi != null) {
        ModalBottomSheet(onDismissRequest = { xiaomiDid = null }, containerColor = Tok.Card) {
            XiaomiDetail(mi, vm)
        }
    }
}

private fun effectName(e: String) = when (e) {
    "rainbow_cycle" -> "彩虹滚动"; "rainbow_chase" -> "彩虹流动"
    "breath" -> "呼吸"; "off" -> "熄灭"; else -> "纯色"
}

/** 设备页里的一盏台灯卡:图标(当前色)+ 名字/状态 + 开关;点击打开控制面板。 */
@Composable
private fun LampCard(lamp: LampInfo, vm: AppViewModel, onOpen: () -> Unit) {
    val c = Color(lamp.color.getOrElse(0){135}, lamp.color.getOrElse(1){206}, lamp.color.getOrElse(2){235})
    GlassSurface(onClick = onOpen, shape = Tile, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).background(
                if (lamp.power) c else Color.White.copy(alpha = 0.4f), CircleShape),
                contentAlignment = Alignment.Center) {
                Icon(Icons.Default.Lightbulb, null, Modifier.size(22.dp),
                    tint = if (lamp.power) Color.White else Tok.Text2)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(lamp.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                    color = Tok.Text1, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    when { !lamp.online -> "离线"; !lamp.power -> "已关闭"
                        else -> "${effectName(lamp.effect)} · 亮度 ${(lamp.brightness * 100).toInt()}%" },
                    fontSize = 12.sp, color = Tok.Text3)
            }
            Switch(checked = lamp.power, onCheckedChange = { vm.lampToggle(lamp.suffix) })
        }
    }
}

/** 台灯控制面板(ModalBottomSheet 内容):开关 + 颜色预设 + 亮度 + 特效。 */
@Composable
private fun LampDetail(lamp: LampInfo, vm: AppViewModel) {
    Column(Modifier.padding(24.dp, 0.dp, 24.dp, 32.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            val c = Color(lamp.color.getOrElse(0){135}, lamp.color.getOrElse(1){206}, lamp.color.getOrElse(2){235})
            Box(Modifier.size(44.dp).background(if (lamp.power) c else Tok.IconOffBg, CircleShape),
                contentAlignment = Alignment.Center) {
                Icon(Icons.Default.Lightbulb, null, Modifier.size(24.dp),
                    tint = if (lamp.power) Color.White else Tok.Text3)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(lamp.name, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                Text(if (lamp.online) "在线 · MQTT 中转" else "离线",
                    fontSize = 13.sp, color = if (lamp.online) Tok.GreenText else Tok.Text3)
            }
            Switch(lamp.power, { vm.lampToggle(lamp.suffix) })
        }
        Spacer(Modifier.height(20.dp))
        Text("颜色", fontSize = 13.sp, color = Tok.Text2)
        Spacer(Modifier.height(8.dp))
        val presets = listOf(
            Triple(135, 206, 235), Triple(255, 255, 255), Triple(255, 209, 102), Triple(255, 100, 100),
            Triple(100, 255, 150), Triple(167, 139, 250), Triple(251, 146, 60), Triple(30, 41, 59))
        Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            presets.forEach { (r, g, b) ->
                Box(Modifier.weight(1f).aspectRatio(1f)
                    .background(Color(r, g, b), RoundedCornerShape(10.dp))
                    .then(pressScale(RoundedCornerShape(10.dp)) { vm.lampColor(lamp.suffix, r, g, b) }))
            }
        }
        Spacer(Modifier.height(20.dp))
        var bv by remember(lamp.suffix, lamp.brightness) { mutableStateOf(lamp.brightness) }
        Text("亮度 ${(bv * 100).toInt()}%", fontSize = 13.sp, color = Tok.Text2)
        Slider(value = bv.coerceIn(0f, 1f), onValueChange = { bv = it },
            onValueChangeFinished = { vm.lampBrightness(lamp.suffix, bv) }, valueRange = 0f..1f)
        Spacer(Modifier.height(12.dp))
        Text("特效", fontSize = 13.sp, color = Tok.Text2)
        Spacer(Modifier.height(8.dp))
        val effects = listOf("static" to "纯色", "rainbow_cycle" to "彩虹滚动",
            "rainbow_chase" to "彩虹流动", "breath" to "呼吸", "off" to "熄灭")
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(effects) { (id, lab) ->
                val sel = lamp.effect == id
                GlassSurface(onClick = { vm.lampEffect(lamp.suffix, id) }, shape = RoundedCornerShape(50)) {
                    Text(lab, Modifier.padding(horizontal = 14.dp, vertical = 8.dp), fontSize = 13.sp,
                        color = if (sel) Tok.Blue else Tok.Text2,
                        fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Normal)
                }
            }
        }
    }
}

private fun xiaomiIcon(type: String): ImageVector = when (type) {
    "plug" -> Icons.Default.Power
    "tv" -> Icons.Default.Tv
    "speaker" -> Icons.Default.Speaker
    "ac" -> Icons.Default.AcUnit
    "router" -> Icons.Default.Router
    "phone" -> Icons.Default.Smartphone
    "band" -> Icons.Default.Watch
    "light" -> Icons.Default.Lightbulb
    "fan" -> Icons.Default.Air
    else -> Icons.Default.DeviceHub
}

private fun xiaomiTypeName(t: String) = when (t) {
    "plug" -> "插座"; "tv" -> "电视/显示器"; "speaker" -> "音箱"; "ac" -> "空调"
    "router" -> "路由器"; "phone" -> "手机"; "band" -> "手环"; "light" -> "灯"; "fan" -> "风扇"; else -> "设备"
}

/** 设备页里的一台米家设备卡:插座直接开关,电视点开遥控,其余只读状态。 */
@Composable
private fun XiaomiCard(dev: XiaomiDevice, vm: AppViewModel, onOpen: () -> Unit) {
    val tint = if (dev.on) Tok.Blue else Tok.Text3
    GlassSurface(onClick = if (dev.controllable) onOpen else null, shape = Tile,
        modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).background(
                if (dev.on) tint.copy(alpha = 0.16f) else Tok.IconOffBg, CircleShape),
                contentAlignment = Alignment.Center) {
                Icon(xiaomiIcon(dev.type), null, Modifier.size(22.dp), tint = tint)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(dev.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                    color = Tok.Text1, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    buildString {
                        append(xiaomiTypeName(dev.type))
                        append(if (dev.controllable) (if (dev.on) " · 开" else " · 关") else " · 只读")
                        if (dev.valueLabel.isNotBlank()) append(" · ${dev.valueLabel}")
                    },
                    fontSize = 12.sp, color = Tok.Text3)
            }
            when {
                dev.type == "plug" && dev.controllable ->
                    Switch(checked = dev.on, onCheckedChange = { vm.xiaomiToggle(dev.did) })
                dev.type == "tv" && dev.controllable ->
                    Icon(Icons.Default.SettingsRemote, null, Modifier.size(22.dp), tint = Tok.Text2)
                else -> {}
            }
        }
    }
}

/** 米家控制面板:电源开关(插座 MIoT / 电视 6095+WoL)+ 电视遥控键盘。 */
@Composable
private fun XiaomiDetail(dev: XiaomiDevice, vm: AppViewModel) {
    Column(Modifier.padding(24.dp, 0.dp, 24.dp, 32.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(44.dp).background(if (dev.on) Tok.BlueTint else Tok.IconOffBg, CircleShape),
                contentAlignment = Alignment.Center) {
                Icon(xiaomiIcon(dev.type), null, Modifier.size(24.dp), tint = if (dev.on) Tok.Blue else Tok.Text3)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(dev.name, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                Text(xiaomiTypeName(dev.type) + (if (dev.on) " · 开机" else " · 关机"),
                    fontSize = 13.sp, color = if (dev.on) Tok.GreenText else Tok.Text3)
            }
            Switch(dev.on, { vm.xiaomiToggle(dev.did) })
        }
        if (dev.type == "tv" && dev.remote) {
            Spacer(Modifier.height(20.dp))
            Text("遥控", fontSize = 13.sp, color = Tok.Text2)
            Spacer(Modifier.height(10.dp))
            TvRemote(dev.did, vm)
        }
    }
}

/** 电视/显示器方向遥控键盘(经后端 6095 下发)。 */
@Composable
private fun TvRemote(did: String, vm: AppViewModel) {
    @Composable
    fun keyBox(icon: ImageVector, key: String, tint: Color = Tok.Text1, bg: Color = Color.White.copy(alpha = 0.55f)) {
        Box(Modifier.size(56.dp)
            .then(pressScale(CircleShape) { vm.xiaomiKey(did, key) })
            .background(bg, CircleShape),
            contentAlignment = Alignment.Center) {
            Icon(icon, null, Modifier.size(24.dp), tint = tint)
        }
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        // 方向 + OK 十字
        keyBox(Icons.Default.KeyboardArrowUp, "key_up")
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
            keyBox(Icons.Default.KeyboardArrowLeft, "key_left")
            Box(Modifier.size(56.dp)
                .then(pressScale(CircleShape) { vm.xiaomiKey(did, "key_ok") })
                .background(Tok.BlueTint, CircleShape), contentAlignment = Alignment.Center) {
                Text("OK", fontSize = 15.sp, fontWeight = FontWeight.Bold, color = Color(0xFF0A5FCC))
            }
            keyBox(Icons.Default.KeyboardArrowRight, "key_right")
        }
        keyBox(Icons.Default.KeyboardArrowDown, "key_down")
        Spacer(Modifier.height(4.dp))
        // 返回 / 主页 / 菜单
        Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            keyBox(Icons.AutoMirrored.Filled.ArrowBack, "key_back")
            keyBox(Icons.Default.Home, "key_home")
            keyBox(Icons.Default.Menu, "key_menu")
        }
        // 音量- / 电源 / 音量+
        Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
            keyBox(Icons.AutoMirrored.Filled.VolumeDown, "key_vol_down")
            keyBox(Icons.Default.PowerSettingsNew, "key_power",
                tint = Color.White, bg = Color(0xFFE5484D))
            keyBox(Icons.AutoMirrored.Filled.VolumeUp, "key_vol_up")
        }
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

// 每类设备一个语义强调色(Apple Home 风格),开启态图标/状态文字着色
private fun deviceAccent(type: String): Color = when (type) {
    "light" -> Color(0xFFFF9F0A)
    "ac" -> Tok.Cyan
    "tv", "speaker" -> Tok.Purple
    "fan" -> Color(0xFF30B0C7)
    "curtain" -> Color(0xFFAF52DE)
    "humi", "water" -> Tok.Blue
    "robot" -> Tok.Green
    else -> Tok.Blue
}

private fun sceneIcon(id: String, name: String): ImageVector {
    val k = id + name
    return when {
        k.contains("home") || k.contains("回家") -> Icons.Default.Home
        k.contains("away") || k.contains("离家") -> Icons.AutoMirrored.Filled.Logout
        k.contains("sleep") || k.contains("睡") -> Icons.Default.Bedtime
        k.contains("movie") || k.contains("影") -> Icons.Default.Movie
        else -> Icons.Default.AutoAwesome
    }
}

@Composable
private fun DeviceTile(d: DeviceState, onToggle: () -> Unit, onDetail: () -> Unit) {
    val accent = deviceAccent(d.type)
    // 开关状态全部走渐变动画,避免瞬间跳色
    val bubble by animateColorAsState(if (d.on) accent else Color.White.copy(alpha = 0.45f), tween(260), label = "bub")
    val iconTint by animateColorAsState(if (d.on) Color.White else Tok.Text2, tween(260), label = "ict")
    val nameColor by animateColorAsState(if (d.on) Tok.Text1 else Tok.Text2, tween(260), label = "nmc")
    val statusColor by animateColorAsState(if (d.on) accent else Tok.Text3, tween(260), label = "stc")
    val dim by animateFloatAsState(if (d.on) 0f else 0.30f, tween(260), label = "dim")
    // 开/关时图标气泡弹性缩放:开→过冲回弹,关→缩小,点击有"活"的反馈
    val bubbleScale by animateFloatAsState(
        if (d.on) 1f else 0.86f, spring(dampingRatio = 0.42f, stiffness = 620f), label = "bubScale")
    GlassSurface(
        onClick = onToggle,
        shape = Tile,
        level = GlassLevel.Bright,
        modifier = Modifier.height(104.dp),
    ) {
        Box(Modifier.fillMaxSize().background(Color.White.copy(alpha = dim)))   // 关闭态整体提亮变"雾"
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Box(Modifier.size(34.dp)
                    .graphicsLayer { scaleX = bubbleScale; scaleY = bubbleScale }
                    .background(bubble, CircleShape),
                    contentAlignment = Alignment.Center) {
                    Icon(deviceIcon(d.type), null, Modifier.size(18.dp), tint = iconTint)
                }
                Spacer(Modifier.weight(1f))
                if (d.max > d.min) {
                    Icon(Icons.Default.Tune, "调节", Modifier.size(28.dp)
                        .background(Color.White.copy(alpha = 0.5f), CircleShape)
                        .clickable(onClick = onDetail).padding(6.dp),
                        tint = Tok.Text2)
                }
            }
            Spacer(Modifier.weight(1f))
            Text(d.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                color = nameColor,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                if (d.on) (d.valueLabel.ifBlank { "开启" }) else "关闭",
                fontSize = 12.sp, fontWeight = FontWeight.Medium,
                color = statusColor,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun DeviceDetail(d: DeviceState, vm: AppViewModel) {
    val accent = deviceAccent(d.type)
    Column(Modifier.padding(24.dp, 0.dp, 24.dp, 36.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(44.dp)
                .background(if (d.on) accent.copy(alpha = 0.15f) else Tok.IconOffBg, CircleShape),
                contentAlignment = Alignment.Center) {
                Icon(deviceIcon(d.type), null, Modifier.size(22.dp),
                    tint = if (d.on) accent else Tok.Text3)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(d.name, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                Text(if (d.on) (d.valueLabel.ifBlank { "开启" }) else "关闭",
                    fontSize = 13.sp, color = Tok.Text2)
            }
            Switch(d.on, { vm.toggleDevice(d.id) })
        }
        if (d.max > d.min) {
            Spacer(Modifier.height(18.dp))
            var v by remember(d.id, d.value) { mutableStateOf(d.value.toFloat()) }
            Text("${v.toInt()}${d.unit}", fontSize = 32.sp, fontWeight = FontWeight.Bold,
                color = Tok.Text1, style = Tnum,
                modifier = Modifier.align(Alignment.CenterHorizontally))
            Slider(
                value = v.coerceIn(d.min.toFloat(), d.max.toFloat()),
                onValueChange = { v = it },
                onValueChangeFinished = { vm.setDeviceValue(d.id, v.toDouble()) },
                valueRange = d.min.toFloat()..d.max.toFloat(),
                enabled = d.on,
            )
            Row(Modifier.fillMaxWidth()) {
                Text("${d.min.f0()}${d.unit}", fontSize = 12.sp, color = Tok.Text3)
                Spacer(Modifier.weight(1f))
                Text("${d.max.f0()}${d.unit}", fontSize = 12.sp, color = Tok.Text3)
            }
        }
    }
}

@Composable
private fun PowerHero(ui: UiState) {
    val total = ui.telemetry.values.sumOf { it.powerW }
    GlassSurface(shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(20.dp)) {
            Text("总功率", fontSize = 13.sp, color = Tok.Text2)
            Row(verticalAlignment = Alignment.Bottom) {
                Text(total.f0(), fontSize = 36.sp, fontWeight = FontWeight.Bold,
                    color = Tok.Text1, style = Tnum)
                Text(" W", fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text2,
                    modifier = Modifier.padding(bottom = 4.dp))
                Spacer(Modifier.weight(1f))
                val temps = ui.telemetry.values
                if (temps.isNotEmpty()) Text(
                    "室内 ${(temps.sumOf { it.temperature } / temps.size).f1()}°C · " +
                        "湿度 ${(temps.sumOf { it.humidity } / temps.size).f0()}%",
                    fontSize = 12.sp, color = Tok.Text2, style = Tnum,
                    modifier = Modifier.padding(bottom = 6.dp))
            }
            if (ui.powerHistory.size > 1) {
                Spacer(Modifier.height(10.dp))
                Sparkline(ui.powerHistory, Tok.Blue, Modifier.fillMaxWidth().height(44.dp))
            }
        }
    }
}

/* ═══════════════════ 传感器 EC200U ═══════════════════ */

@Composable
fun SensorScreen(ui: UiState, vm: AppViewModel) {
    val m = ui.ec200u
    if (m == null && !ui.connected) { Loading(ui.statusLine); return }
    // 内嵌 WebView 在部分国产手机上渲染不出 Leaflet(系统 WebView 组件老旧),
    // 而系统浏览器能正常打开同一个 /map,所以地图改用系统浏览器 Intent 打开。
    val mapCtx = androidx.compose.ui.platform.LocalContext.current
    val openMap = {
        runCatching {
            mapCtx.startActivity(
                android.content.Intent(
                    android.content.Intent.ACTION_VIEW,
                    android.net.Uri.parse(vm.ecCloud.mapUrl())
                ).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
        Unit
    }
    LazyVerticalGrid(
        columns = GridCells.Fixed(2),
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (ui.ecCrashPending) item(span = { GridItemSpan(maxLineSpan) }) {
            CrashCancelBanner(ui.ecCrashRemain) { vm.ecCancelCrash() }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Row { StatusChip(ui.ec200uHasData, "EC200U · 在线", "EC200U · 暂无数据") }
        }
        item(span = { GridItemSpan(maxLineSpan) }) { MapEntryCard(m?.lat, m?.lon, m?.fix) { openMap() } }
        item(span = { GridItemSpan(maxLineSpan) }) { TtsCard(vm) }
        item(span = { GridItemSpan(maxLineSpan) }) { AlarmCard(ui, vm) }
        item(span = { GridItemSpan(maxLineSpan) }) { CrashSmsCard(ui, vm) }
        if (ui.asr.isNotBlank()) item(span = { GridItemSpan(maxLineSpan) }) {
            GlassSurface(shape = Tile) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(40.dp).background(Tok.BlueTint, CircleShape),
                        contentAlignment = Alignment.Center) {
                        Icon(Icons.Default.Mic, null, Modifier.size(20.dp), tint = Tok.Blue)
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("语音识别", fontSize = 12.sp, color = Tok.Text2)
                            Spacer(Modifier.width(6.dp))
                            Box(Modifier.size(6.dp).background(Tok.Green, CircleShape))
                        }
                        Spacer(Modifier.height(2.dp))
                        Text("“${ui.asr}”", fontSize = 16.sp, fontWeight = FontWeight.Medium,
                            color = Tok.Text1, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
        if (m != null) {
            item(span = { GridItemSpan(maxLineSpan) }) {
                GlassSurface(shape = Tile) {
                    Column(Modifier.padding(16.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(32.dp)
                                .background(Color(0xFFFFE9E7), RoundedCornerShape(10.dp)),
                                contentAlignment = Alignment.Center) {
                                Icon(Icons.Default.Favorite, null, Modifier.size(17.dp), tint = Tok.Red)
                            }
                            Spacer(Modifier.width(10.dp))
                            Text("心率", fontSize = 15.sp, fontWeight = FontWeight.Medium, color = Tok.Text1)
                            Spacer(Modifier.weight(1f))
                            Text("过去 60 秒", fontSize = 11.sp, color = Tok.Text3)
                        }
                        Spacer(Modifier.height(6.dp))
                        Row(verticalAlignment = Alignment.Bottom) {
                            Text("${m.heartBpm ?: "—"}", fontSize = 36.sp,
                                fontWeight = FontWeight.Bold, color = Tok.Text1, style = Tnum)
                            Text(" bpm", fontSize = 14.sp, color = Tok.Text2,
                                modifier = Modifier.padding(bottom = 5.dp))
                        }
                        if (ui.heartHistory.size > 1) {
                            Spacer(Modifier.height(6.dp))
                            Sparkline(ui.heartHistory, Tok.Red, Modifier.fillMaxWidth().height(40.dp))
                        }
                    }
                }
            }
            item(span = { GridItemSpan(maxLineSpan) }) {
                GpsCard(m.lat, m.lon, m.alt, m.sats, m.fix, m.spd, m.utc) { openMap() }
            }
            item(span = { GridItemSpan(maxLineSpan) }) { SectionTitle("环境数据") }
            item { MetricTile(Icons.Default.Thermostat, Tok.Orange, "温度", m.temp?.f1(), "°C") }
            item { MetricTile(Icons.Default.WaterDrop, Tok.Blue, "湿度", m.humi?.f0(), "%") }
            item { MetricTile(Icons.Default.LightMode, Tok.Yellow, "光照", m.ldr?.toString(), "") }
            item { MetricTile(Icons.Default.Vibration, Tok.Green, "加速度", m.aMs2?.f2(), "m/s²") }
        }
    }
}

@Composable
private fun GpsCard(lat: Double?, lon: Double?, alt: Double?, sats: Int?, fix: String?,
                    spd: Double?, utc: String?, onMap: () -> Unit) {
    GlassSurface(shape = Tile, onClick = onMap) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(32.dp).background(Tok.BlueTint, RoundedCornerShape(10.dp)),
                    contentAlignment = Alignment.Center) {
                    Icon(Icons.Default.LocationOn, null, Modifier.size(17.dp), tint = Tok.Blue)
                }
                Spacer(Modifier.width(10.dp))
                Text("GPS 定位", fontSize = 15.sp, fontWeight = FontWeight.Medium, color = Tok.Text1)
                Spacer(Modifier.weight(1f))
                val ok = fix == "3D" || fix == "2D"
                Surface(shape = RoundedCornerShape(50),
                    color = if (ok) Tok.GreenBg else Tok.IconOffBg) {
                    Text(fix ?: "无信号", fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                        color = if (ok) Tok.GreenText else Tok.Text2,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp))
                }
            }
            Spacer(Modifier.height(14.dp))
            Row {
                GpsField("纬度", lat?.let { "%.5f".format(it) }, Modifier.weight(1f))
                GpsField("经度", lon?.let { "%.5f".format(it) }, Modifier.weight(1f))
                GpsField("海拔 / 卫星", "${alt?.f0() ?: "—"} m · ${sats ?: 0}", Modifier.weight(1f))
            }
            Spacer(Modifier.height(10.dp))
            Text("速度 ${spd?.f1() ?: "—"} km/h · UTC ${utc ?: "—"}",
                fontSize = 12.sp, color = Tok.Text3, style = Tnum)
        }
    }
}

@Composable
private fun GpsField(label: String, value: String?, modifier: Modifier = Modifier) {
    Column(modifier) {
        Text(label, fontSize = 11.sp, color = Tok.Text3)
        Spacer(Modifier.height(2.dp))
        Text(value ?: "—", fontSize = 15.sp, fontWeight = FontWeight.Medium,
            color = Tok.Text1, style = Tnum)
    }
}

/* ── EC200U 地图入口 + 全屏地图(嵌云端 /map:高德中文瓦片 + 实时位置 + 轨迹) ── */
@Composable
private fun MapEntryCard(lat: Double?, lon: Double?, fix: String?, onOpen: () -> Unit) {
    val located = lat != null && lon != null && (fix == "3D" || fix == "2D")
    GlassSurface(shape = Tile, onClick = onOpen, modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(44.dp).background(Tok.Blue, RoundedCornerShape(13.dp)),
                contentAlignment = Alignment.Center) {
                Icon(Icons.Default.Map, null, Modifier.size(24.dp), tint = Color.White)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("位置地图", fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                Text(
                    if (located) "实时位置 %.5f, %.5f · 点击查看轨迹".format(lat, lon)
                    else "点击打开地图 · 查看历史轨迹",
                    fontSize = 12.sp, color = Tok.Text3, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Icon(Icons.Default.ChevronRight, null, Modifier.size(22.dp), tint = Tok.Text3)
        }
    }
}

@Composable
private fun MapDialog(url: String, onDismiss: () -> Unit) {
    Dialog(onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = Color.Black) {
            Box(Modifier.fillMaxSize()) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { ctx ->
                        WebView(ctx).apply {
                            webViewClient = WebViewClient()
                            // 主动清掉 WebView 旧缓存(即使覆盖安装也清),避免拿到之前那个坏的空白地图页。
                            clearCache(true)
                            settings.javaScriptEnabled = true
                            settings.domStorageEnabled = true
                            settings.loadWithOverviewMode = true
                            settings.useWideViewPort = true
                            // 地图页(/map)不带 cache 头,WebView 会缓存旧页导致改了服务器也不刷新。
                            // 关掉缓存 + URL 带时间戳,保证每次打开都拉最新的地图页。
                            settings.cacheMode = android.webkit.WebSettings.LOAD_NO_CACHE
                            val bust = (if (url.contains("?")) "&" else "?") + "t=" + System.currentTimeMillis()
                            loadUrl(url + bust)
                        }
                    },
                    onRelease = { it.destroy() })
                FilledIconButton(onClick = onDismiss,
                    modifier = Modifier.align(Alignment.TopEnd)
                        .statusBarsPadding().padding(12.dp),
                    colors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = Color.Black.copy(alpha = 0.55f))) {
                    Icon(Icons.Default.Close, "关闭", tint = Color.White)
                }
            }
        }
    }
}

/* ── EC200U 语音播报(TTS 下发到设备喇叭) ── */
@Composable
private fun TtsCard(vm: AppViewModel) {
    var text by remember { mutableStateOf("") }
    val quick = listOf("我回来了", "该吃饭了", "有人在家吗", "注意安全", "我在这里")
    GlassSurface(shape = Tile, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(42.dp).background(
                    Brush.linearGradient(listOf(Color(0xFFA78BFA), Color(0xFF7E57C2))),
                    RoundedCornerShape(13.dp)), contentAlignment = Alignment.Center) {
                    Icon(Icons.Default.Campaign, null, Modifier.size(23.dp), tint = Color.White)
                }
                Spacer(Modifier.width(12.dp))
                Column {
                    Text("语音播报", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                    Text("让设备开口说话 · 打字或点短语", fontSize = 12.sp, color = Tok.Text3)
                }
            }
            Spacer(Modifier.height(14.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(quick) { q ->
                    Surface(shape = RoundedCornerShape(50), color = Color(0xFFF1ECFB),
                        onClick = { vm.ecTts(q) }) {
                        Text(q, Modifier.padding(horizontal = 15.dp, vertical = 9.dp),
                            fontSize = 13.sp, color = Color(0xFF6D4CB0), fontWeight = FontWeight.Medium)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = text, onValueChange = { if (it.length <= 200) text = it },
                    modifier = Modifier.weight(1f),
                    placeholder = { Text("自定义播报内容…") },
                    singleLine = true, shape = RoundedCornerShape(14.dp),
                )
                Spacer(Modifier.width(10.dp))
                FilledIconButton(
                    onClick = { vm.ecTts(text); text = "" },
                    enabled = text.isNotBlank(),
                    colors = IconButtonDefaults.filledIconButtonColors(containerColor = Color(0xFF7E57C2))) {
                    Icon(Icons.Default.Send, "发送", tint = Color.White)
                }
            }
        }
    }
}

/* ── EC200U 碰撞报警(超过阈值自动拨打紧急电话:开关 + 灵敏度 + 紧急联系人) ── */
@Composable
private fun AlarmCard(ui: UiState, vm: AppViewModel) {
    val alert = ui.ecAlert
    val cfg = ui.ecConfig
    val on = alert?.enabled ?: false
    val thr = alert?.threshold ?: cfg?.threshold ?: 25.0
    GlassSurface(shape = Tile, modifier = Modifier.fillMaxWidth()) {
        Column {
            // 彩色头条:开启=暖红渐变,关闭=灰
            Row(Modifier.fillMaxWidth().background(
                if (on) Brush.linearGradient(listOf(Color(0xFFFF7043), Color(0xFFFF5277)))
                else Brush.linearGradient(listOf(Color(0xFFB0B6BF), Color(0xFF949AA3))))
                .padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(42.dp).background(Color.White.copy(alpha = 0.22f), RoundedCornerShape(13.dp)),
                    contentAlignment = Alignment.Center) {
                    Icon(Icons.Default.Shield, null, Modifier.size(23.dp), tint = Color.White)
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("碰撞报警", fontSize = 16.sp, fontWeight = FontWeight.Bold, color = Color.White)
                    Text(if (on) "撞击超过 ${"%.0f".format(thr)}g 自动拨打紧急电话" else "已关闭 · 打开后自动守护",
                        fontSize = 12.sp, color = Color.White.copy(alpha = 0.92f))
                }
                Switch(checked = on, onCheckedChange = { vm.ecSetAlertEnabled(it) },
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = Color.White,
                        checkedTrackColor = Color.White.copy(alpha = 0.45f),
                        uncheckedThumbColor = Color.White,
                        uncheckedTrackColor = Color.White.copy(alpha = 0.30f)))
            }
            Column(Modifier.padding(16.dp)) {
                var thrLocal by remember(thr) { mutableStateOf(thr.toFloat()) }
                Row(verticalAlignment = Alignment.Bottom) {
                    Text("触发灵敏度", fontSize = 13.sp, color = Tok.Text2)
                    Spacer(Modifier.weight(1f))
                    Text("${"%.0f".format(thrLocal)}", fontSize = 22.sp, fontWeight = FontWeight.Bold,
                        color = Tok.Red, style = Tnum)
                    Text(" g", fontSize = 13.sp, color = Tok.Text2, modifier = Modifier.padding(bottom = 3.dp))
                }
                Slider(value = thrLocal.coerceIn(5f, 60f), onValueChange = { thrLocal = it },
                    onValueChangeFinished = { vm.ecSetThreshold(thrLocal.toDouble()) },
                    valueRange = 5f..60f,
                    colors = SliderDefaults.colors(thumbColor = Tok.Red, activeTrackColor = Tok.Red))
                Row {
                    Text("灵敏（轻碰即报）", fontSize = 11.sp, color = Tok.Text3)
                    Spacer(Modifier.weight(1f))
                    Text("迟钝（剧烈才报）", fontSize = 11.sp, color = Tok.Text3)
                }
                Spacer(Modifier.height(14.dp))
                PhoneRow("紧急联系人", cfg?.emergencyPhone ?: alert?.number ?: "", Icons.Default.LocalHospital,
                    onSave = { vm.ecSetEmergency(it) }, onCall = { vm.ecCall(it) })
                Spacer(Modifier.height(10.dp))
                PhoneRow("常用电话", cfg?.phoneNumber ?: "", Icons.Default.Person,
                    onSave = { vm.ecSetPhone(it) }, onCall = { vm.ecCall(it) })
                Spacer(Modifier.height(14.dp))
                // 碰撞判定在设备本地运行:改完开关/阈值/号码/短信后,必须点「保存到设备」
                // 才会下发 CFG:CRASH 到设备并持久化(和 web 一致)。
                Text("碰撞判定在设备本地运行 · 改完点「保存到设备」才生效",
                    fontSize = 11.sp, color = Tok.Text3)
                Spacer(Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Button(onClick = { vm.ecSaveCrash() }, modifier = Modifier.weight(1f),
                        colors = ButtonDefaults.buttonColors(containerColor = Tok.Blue),
                        shape = RoundedCornerShape(12.dp)) {
                        Icon(Icons.Default.Save, null, Modifier.size(18.dp), tint = Color.White)
                        Spacer(Modifier.width(6.dp))
                        Text("保存到设备", color = Color.White, fontWeight = FontWeight.SemiBold)
                    }
                    Spacer(Modifier.width(8.dp))
                    OutlinedButton(onClick = { vm.ecTestAlert() }, shape = RoundedCornerShape(12.dp)) {
                        Text("测试", color = Tok.Orange, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
    }
}

/* ── EC200U 碰撞短信(独立开关 + 号码 + 内容:达阈值时随拨号一起发,和 web 一致) ── */
@Composable
private fun CrashSmsCard(ui: UiState, vm: AppViewModel) {
    val sms = ui.ecSms
    val on = sms?.enabled ?: false
    GlassSurface(shape = Tile, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(40.dp).background(Tok.BlueTint, RoundedCornerShape(12.dp)),
                    contentAlignment = Alignment.Center) {
                    Icon(Icons.Default.Sms, null, Modifier.size(21.dp), tint = Tok.Blue)
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("碰撞短信", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                    Text(if (on) "碰撞时发送求救短信" else "已关闭", fontSize = 12.sp, color = Tok.Text3)
                }
                Switch(checked = on, onCheckedChange = { vm.ecSetSmsEnabled(it) })
            }
            Spacer(Modifier.height(12.dp))
            var num by remember(sms != null) { mutableStateOf(sms?.number ?: "") }
            OutlinedTextField(
                value = num,
                onValueChange = { num = it.filter { c -> c.isDigit() || c == '+' }; vm.ecSetSmsNumber(num) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("短信号码(空=用报警号码)", fontSize = 12.sp) },
                leadingIcon = { Icon(Icons.Default.Phone, null, Modifier.size(18.dp), tint = Tok.Text3) },
                singleLine = true, shape = RoundedCornerShape(14.dp),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
            )
            Spacer(Modifier.height(10.dp))
            var txt by remember(sms != null) { mutableStateOf(sms?.text ?: "检测到碰撞，请求救援！") }
            OutlinedTextField(
                value = txt,
                onValueChange = { if (it.length <= 100) { txt = it; vm.ecSetSmsText(it) } },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("短信内容(纯文本，不含GPS)", fontSize = 12.sp) },
                shape = RoundedCornerShape(14.dp), maxLines = 3,
            )
            Spacer(Modifier.height(10.dp))
            Row {
                OutlinedButton(onClick = { vm.ecSendSmsTest() }, shape = RoundedCornerShape(12.dp)) {
                    Icon(Icons.Default.Send, null, Modifier.size(16.dp), tint = Tok.Blue)
                    Spacer(Modifier.width(6.dp))
                    Text("发测试短信", color = Tok.Blue)
                }
                Spacer(Modifier.width(8.dp))
                Text("开关/号码/内容改完,回上面点「保存到设备」生效",
                    fontSize = 11.sp, color = Tok.Text3,
                    modifier = Modifier.align(Alignment.CenterVertically))
            }
        }
    }
}

/* ── EC200U 碰撞预警取消横幅(设备触发后 15s 内可取消:停红灯/不拨号/不发短信) ── */
@Composable
private fun CrashCancelBanner(remain: Int, onCancel: () -> Unit) {
    Surface(color = Color(0xFFC62828), shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Warning, null, Modifier.size(22.dp), tint = Color.White)
                Spacer(Modifier.width(8.dp))
                Text("碰撞报警触发！$remain 秒后自动拨号+短信",
                    fontSize = 16.sp, fontWeight = FontWeight.Bold, color = Color.White)
            }
            Spacer(Modifier.height(10.dp))
            Button(onClick = onCancel,
                colors = ButtonDefaults.buttonColors(containerColor = Color.White),
                shape = RoundedCornerShape(10.dp)) {
                Text("取消报警", color = Color(0xFFC62828), fontWeight = FontWeight.Bold, fontSize = 15.sp)
            }
        }
    }
}

@Composable
private fun PhoneRow(label: String, value: String, icon: ImageVector,
                     onSave: (String) -> Unit, onCall: (String) -> Unit) {
    var num by remember(value) { mutableStateOf(value) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = num, onValueChange = { num = it.filter { c -> c.isDigit() || c == '+' } },
            modifier = Modifier.weight(1f),
            label = { Text(label, fontSize = 12.sp) },
            leadingIcon = { Icon(icon, null, Modifier.size(18.dp), tint = Tok.Text3) },
            singleLine = true, shape = RoundedCornerShape(14.dp),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
        )
        Spacer(Modifier.width(8.dp))
        TextButton(onClick = { onSave(num) }, enabled = num != value) { Text("保存") }
        FilledIconButton(onClick = { onCall(num) }, enabled = num.isNotBlank(),
            modifier = Modifier.size(40.dp),
            colors = IconButtonDefaults.filledIconButtonColors(containerColor = Tok.Green)) {
            Icon(Icons.Default.Call, "拨打", Modifier.size(18.dp), tint = Color.White)
        }
    }
}

@Composable
private fun MetricTile(icon: ImageVector, tint: Color, label: String, num: String?, unit: String) {
    GlassSurface(shape = Tile) {
        Column(Modifier.padding(14.dp).fillMaxWidth()) {
            Box(Modifier.size(32.dp).background(tint.copy(alpha = 0.13f), RoundedCornerShape(10.dp)),
                contentAlignment = Alignment.Center) {
                Icon(icon, null, Modifier.size(17.dp), tint = tint)
            }
            Spacer(Modifier.height(12.dp))
            Text(label, fontSize = 12.sp, color = Tok.Text2)
            Spacer(Modifier.height(2.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(num ?: "—", fontSize = 21.sp, fontWeight = FontWeight.SemiBold,
                    color = Tok.Text1, style = Tnum, maxLines = 1)
                if (unit.isNotBlank()) Text(" $unit", fontSize = 12.sp, color = Tok.Text2,
                    modifier = Modifier.padding(bottom = 2.dp))
            }
        }
    }
}

/* ═══════════════════ 雷达 LiDAR(本地渲染) ═══════════════════ */

private data class Cls(val cname: String, val color: Color, val icon: ImageVector)
private val CLASSES = linkedMapOf(
    "car" to Cls("汽车", Color(0xFF0A84FF), Icons.Default.DirectionsCar),
    "ebike" to Cls("电动车", Color(0xFFFFB300), Icons.Default.ElectricBike),
    "ped" to Cls("行人", Color(0xFFFF3B30), Icons.Default.DirectionsWalk),
    "truck" to Cls("卡车", Color(0xFFFF9500), Icons.Default.LocalShipping),
)
private const val LIDAR_R = 35f

@Composable
fun RadarScreen(ui: UiState) {
    val f = ui.lidar
    val tm = rememberTextMeasurer()
    // ── 3D 视角:拖动旋转(yaw/pitch) + 双指缩放(zoom),空闲时缓慢自转 ──
    var yaw by remember { mutableFloatStateOf(-0.6f) }
    var pitch by remember { mutableFloatStateOf(0.98f) }   // 0≈正视, ~1.5≈俯视
    var zoom by remember { mutableFloatStateOf(1f) }
    var idle by remember { mutableIntStateOf(999) }
    LaunchedEffect(Unit) {
        while (true) {
            withFrameNanos { }
            idle++
            if (idle > 80) yaw += 0.0045f          // 松手 ~1.3s 后自动巡航
        }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Spacer(Modifier.height(4.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusChip(f?.live == true, "LIVE", if (f == null) "等待数据" else "离线")
            Spacer(Modifier.weight(1f))
            if (f != null) Text("帧 ${f.fid} · ${f.npts} 点 · ${f.srcfps.f1()} fps",
                fontSize = 12.sp, color = Tok.Text2, style = Tnum)
        }
        Spacer(Modifier.height(12.dp))
        GlassSurface(shape = RoundedCornerShape(24.dp), level = GlassLevel.Dark,
            modifier = Modifier.fillMaxWidth()) {
            Column {
                Box(Modifier.fillMaxWidth().aspectRatio(1f)
                    .pointerInput(Unit) {
                        detectTransformGestures { _, pan, gz, _ ->
                            idle = 0
                            yaw -= pan.x * 0.007f
                            pitch = (pitch - pan.y * 0.007f).coerceIn(0.12f, 1.5f)
                            zoom = (zoom * gz).coerceIn(0.5f, 3.2f)
                        }
                    }) {
                    Canvas(Modifier.fillMaxSize().padding(10.dp)) {
                        val cx = size.width / 2f
                        val cy = size.height * 0.58f
                        val ppm = (min(size.width, size.height) / 2f / LIDAR_R) * 0.78f * zoom
                        val cosY = cos(yaw); val sinY = sin(yaw)
                        val cosP = cos(pitch); val sinP = sin(pitch)
                        // 绕竖直轴 yaw + 绕水平轴 pitch → 屏幕(x1 横向, z2 纵向)
                        fun proj(x: Float, y: Float, z: Float): Offset {
                            val x1 = x * cosY - y * sinY
                            val y1 = x * sinY + y * cosY
                            val z2 = y1 * sinP + z * cosP
                            return Offset(cx + x1 * ppm, cy - z2 * ppm)
                        }
                        val zg = -1.7f     // 地面高度(传感器架高)
                        // 地面径向辐条 + 同心测距环(在地面平面上,随视角一起转)
                        for (deg in 0 until 360 step 30) {
                            val a = deg * 0.017453f
                            drawLine(Color(0xFF18212F), proj(0f, 0f, zg),
                                proj(30f * sin(a), 30f * cos(a), zg), 0.8.dp.toPx())
                        }
                        for (mtr in intArrayOf(10, 20, 30)) {
                            val path = Path(); val steps = 64
                            for (i in 0..steps) {
                                val a = i / steps.toFloat() * 6.2832f
                                val o = proj(mtr * sin(a), mtr * cos(a), zg)
                                if (i == 0) path.moveTo(o.x, o.y) else path.lineTo(o.x, o.y)
                            }
                            drawPath(path, Color(0xFF2A3547), style = Stroke(1.dp.toPx()))
                            val lbl = proj(0f, mtr.toFloat(), zg)
                            drawText(tm, "${mtr}m",
                                topLeft = Offset(lbl.x + 3.dp.toPx(), lbl.y - 12.dp.toPx()),
                                style = TextStyle(color = Color(0x4DFFFFFF), fontSize = 9.sp))
                        }
                        // 点云:客户端解出的 xyz,按高度分 8 层上色(必要时降采样保帧率)
                        val cloud = f?.cloud
                        if (cloud != null && cloud.size >= 3) {
                            val np = cloud.size / 3
                            val step = if (np > 6500) np / 6500 else 1
                            val bands = Array(8) { ArrayList<Offset>() }
                            var i = 0
                            while (i < np) {
                                val j = i * 3
                                val z = cloud[j + 2]
                                val ti = (((z + 2f) / 7f).coerceIn(0f, 1f) * 7).toInt().coerceIn(0, 7)
                                bands[ti].add(proj(cloud[j], cloud[j + 1], z))
                                i += step
                            }
                            bands.forEachIndexed { b, list ->
                                if (list.isNotEmpty())
                                    drawPoints(list, PointMode.Points, heightColor(b / 7f), 2.4.dp.toPx())
                            }
                        }
                        // 3D 检测框:线框长方体(底面在地面,高度按类别)
                        f?.obj?.forEach { o ->
                            val col = CLASSES[o.c]?.color ?: Color.LightGray
                            val (hw, hl, ht) = boxDims(o.c)
                            val z1 = zg + ht
                            val cn = arrayOf(
                                proj(o.x - hw, o.y - hl, zg), proj(o.x + hw, o.y - hl, zg),
                                proj(o.x + hw, o.y + hl, zg), proj(o.x - hw, o.y + hl, zg),
                                proj(o.x - hw, o.y - hl, z1), proj(o.x + hw, o.y - hl, z1),
                                proj(o.x + hw, o.y + hl, z1), proj(o.x - hw, o.y + hl, z1),
                            )
                            val edges = intArrayOf(0,1, 1,2, 2,3, 3,0, 4,5, 5,6, 6,7, 7,4, 0,4, 1,5, 2,6, 3,7)
                            var e = 0
                            while (e < edges.size) {
                                drawLine(col, cn[edges[e]], cn[edges[e + 1]], 1.6.dp.toPx())
                                e += 2
                            }
                        }
                        // 传感器:地面→架高立杆 + 顶部定位标
                        val gp = proj(0f, 0f, zg); val hp = proj(0f, 0f, 0f)
                        drawLine(Color(0x552A6FDF), gp, hp, 1.5.dp.toPx())
                        drawCircle(Color(0x330A84FF), 9.dp.toPx(), hp)
                        drawCircle(Color.White, 4.5.dp.toPx(), hp)
                        drawCircle(Tok.Blue, 3.dp.toPx(), hp)
                    }
                    Surface(shape = RoundedCornerShape(6.dp), color = Color(0x66000000),
                        modifier = Modifier.align(Alignment.TopStart).padding(10.dp)) {
                        Text("拖动旋转 · 双指缩放", fontSize = 10.sp, color = Color(0x99FFFFFF),
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 3.dp))
                    }
                    Surface(shape = RoundedCornerShape(6.dp), color = Color(0x660A84FF),
                        modifier = Modifier.align(Alignment.TopEnd).padding(10.dp)) {
                        Text("客户端解码", fontSize = 10.sp, color = Color.White,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 3.dp))
                    }
                    if ((f?.cloud?.size ?: 0) < 3)
                        Text("等待雷达原始数据…", color = Color(0x80FFFFFF), fontSize = 13.sp,
                            modifier = Modifier.align(Alignment.Center))
                }
                HorizontalDivider(color = Color(0x14FFFFFF), thickness = 1.dp)
                val counts = (f?.obj ?: emptyList()).groupingBy { it.c }.eachCount()
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    CLASSES.forEach { (k, c) ->
                        val n = counts[k] ?: 0
                        Row(verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.alpha(if (n == 0) 0.35f else 1f)) {
                            Box(Modifier.size(8.dp).background(c.color, CircleShape))
                            Spacer(Modifier.width(6.dp))
                            Text(c.cname, fontSize = 12.sp, color = Color(0xB3FFFFFF))
                            Spacer(Modifier.width(4.dp))
                            Text("$n", fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                                color = Color.White, style = Tnum)
                        }
                    }
                }
            }
        }
        Spacer(Modifier.height(14.dp))
        val objs = f?.obj ?: emptyList()
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("检测目标", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
            Spacer(Modifier.weight(1f))
            Text("${objs.size} 个", fontSize = 12.sp, color = Tok.Text2, style = Tnum)
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp),
            contentPadding = PaddingValues(bottom = 12.dp)) {
            items(objs) { o ->
                val c = CLASSES[o.c] ?: Cls(o.c, Tok.Text3, Icons.Default.Radar)
                GlassSurface(shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(36.dp)
                            .background(c.color.copy(alpha = 0.15f), RoundedCornerShape(10.dp)),
                            contentAlignment = Alignment.Center) {
                            Icon(c.icon, null, Modifier.size(20.dp), tint = c.color)
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text(c.cname, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                            Text("x ${o.x.f1()} m · y ${o.y.f1()} m",
                                fontSize = 11.sp, color = Tok.Text3, style = Tnum)
                        }
                        Text("${kotlin.math.sqrt(o.x * o.x + o.y * o.y).f1()} m",
                            fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                            color = Tok.Text1, style = Tnum)
                    }
                }
            }
        }
    }
}

/** 各类别检测框半尺寸(半宽 hw, 半长 hl, 高 ht),单位米。 */
private fun boxDims(c: String): Triple<Float, Float, Float> = when (c) {
    "truck" -> Triple(1.3f, 3.6f, 2.9f)
    "car" -> Triple(1.0f, 2.3f, 1.5f)
    "ebike" -> Triple(0.45f, 0.9f, 1.6f)
    "ped" -> Triple(0.4f, 0.4f, 1.75f)
    else -> Triple(0.7f, 0.7f, 1.5f)
}

private fun heightColor(t: Float): Color {
    val r = (1.5f - kotlin.math.abs(4 * t - 3)).coerceIn(0f, 1f)
    val g = (1.5f - kotlin.math.abs(4 * t - 2)).coerceIn(0f, 1f)
    val b = (1.5f - kotlin.math.abs(4 * t - 1)).coerceIn(0f, 1f)
    return Color(r, g, b)
}

/* ═══════════════════ 蓝牙配网(DSLamp) ═══════════════════ */

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProvisioningSheet(ui: UiState, vm: AppViewModel, onOpenEspProv: () -> Unit = {}, onDismiss: () -> Unit) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    LaunchedEffect(Unit) { if (ui.bleDevices.isEmpty() && !ui.bleScanning) vm.bleScan() }
    ModalBottomSheet(
        onDismissRequest = { vm.bleReset(); onDismiss() },
        sheetState = sheetState,
        containerColor = Tok.Card,
    ) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).padding(bottom = 28.dp)) {
            Text("蓝牙配网", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = Tok.Text1)
            Spacer(Modifier.height(14.dp))

            // 直连设备配网(手机 BLE 直连 ESP32,免板子)——给毫米波/传感器等新设备配网
            GlassSurface(onClick = onOpenEspProv, shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().padding(bottom = 14.dp)) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(38.dp).background(Tok.Green.copy(alpha = 0.16f), RoundedCornerShape(11.dp)),
                        contentAlignment = Alignment.Center) {
                        Icon(Icons.Default.Wifi, null, Modifier.size(20.dp), tint = Tok.Green)
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("设备直连配网 · ESP32", fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                        Text("手机蓝牙直连设备写 Wi-Fi,连上后自动接 114 云端", fontSize = 11.sp, color = Tok.Text3)
                    }
                    Icon(Icons.Default.KeyboardArrowRight, null, tint = Tok.Text3)
                }
            }
            Text("下面:板子蓝牙给台灯(DSLamp)配网", fontSize = 12.sp, color = Tok.Text3)
            Spacer(Modifier.height(12.dp))

            Button(
                onClick = { vm.bleScan() },
                enabled = !ui.bleScanning,
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = Tok.Blue),
            ) {
                if (ui.bleScanning) {
                    CircularProgressIndicator(Modifier.size(16.dp), color = Color.White, strokeWidth = 2.dp)
                    Spacer(Modifier.width(8.dp)); Text("扫描中…")
                } else {
                    Icon(Icons.Default.Bluetooth, null, Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp)); Text("扫描附近的灯")
                }
            }
            Spacer(Modifier.height(12.dp))

            ui.bleDevices.forEach { d ->
                val selected = d.addr == ui.bleSelected
                GlassSurface(
                    onClick = { vm.bleSelect(d.addr) },
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                ) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(38.dp).background(
                            (if (selected) Tok.Blue else Tok.Text3).copy(alpha = 0.14f),
                            RoundedCornerShape(11.dp)), contentAlignment = Alignment.Center) {
                            Icon(Icons.Default.Lightbulb, null, Modifier.size(20.dp),
                                tint = if (selected) Tok.Blue else Tok.Text2)
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text(d.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                            Text(d.addr, fontSize = 11.sp, color = Tok.Text3, style = Tnum)
                        }
                        Text("${d.rssi} dBm", fontSize = 11.sp, color = Tok.Text2, style = Tnum)
                        if (selected) {
                            Spacer(Modifier.width(8.dp))
                            Icon(Icons.Default.CheckCircle, null, Modifier.size(18.dp), tint = Tok.Blue)
                        }
                    }
                }
            }
            if (ui.bleDevices.isEmpty() && !ui.bleScanning) {
                Text("点上方按钮扫描。确保台灯已通电、在板子蓝牙范围内。",
                    fontSize = 12.sp, color = Tok.Text3, modifier = Modifier.padding(vertical = 8.dp))
            }

            if (ui.bleSelected != null) {
                Spacer(Modifier.height(8.dp))
                HorizontalDivider(color = Tok.Divider)
                Spacer(Modifier.height(12.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    BleBadge("Wi-Fi", ui.bleLampWifi)
                    Spacer(Modifier.width(8.dp))
                    BleBadge("MQTT", ui.bleLampMqtt)
                }
                Spacer(Modifier.height(12.dp))
                var ssid by remember(ui.bleSelected) { mutableStateOf("") }
                var pass by remember(ui.bleSelected) { mutableStateOf("") }
                OutlinedTextField(ssid, { ssid = it },
                    label = { Text("Wi-Fi 名称(SSID,需 2.4G)") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(pass, { pass = it },
                    label = { Text("Wi-Fi 密码(开放网络留空)") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(12.dp))
                Button(
                    onClick = { vm.bleProvision(ssid.trim(), pass) },
                    enabled = ssid.isNotBlank() && !ui.bleProvisioning,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = Tok.Green),
                ) {
                    if (ui.bleProvisioning) {
                        CircularProgressIndicator(Modifier.size(16.dp), color = Color.White, strokeWidth = 2.dp)
                        Spacer(Modifier.width(8.dp))
                    }
                    Text("保存并连接")
                }
                if (ui.bleProvisionMsg.isNotBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text(ui.bleProvisionMsg, fontSize = 13.sp,
                        color = if (ui.bleLampWifi) Tok.GreenText else Tok.Text2)
                }
            }
        }
    }
}

@Composable
private fun BleBadge(label: String, on: Boolean) {
    val bg = if (on) Tok.GreenBg else Tok.IconOffBg
    val fg = if (on) Tok.GreenText else Tok.Text3
    Row(Modifier.background(bg, RoundedCornerShape(50)).padding(horizontal = 10.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(6.dp).background(fg, CircleShape))
        Spacer(Modifier.width(5.dp))
        Text("$label ${if (on) "已连" else "未连"}", fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold, color = fg)
    }
}

/* ═══════════════════ 毫米波雷达(走廊人员定位) ═══════════════════ */

private const val MMW_MAXR = 8f
private const val MMW_FOV = 60f
// 手册图6-3 有效探测范围(角度°->最大距离m),与后端/radar_view 一致
private val MMW_COVERAGE = listOf(
    -60f to 3.3f, -45f to 4.7f, -30f to 5.8f, -15f to 7.0f, 0f to 7.6f,
    15f to 7.0f, 30f to 5.8f, 45f to 4.7f, 60f to 3.3f)
private val MMW_COLORS = listOf(
    Color(0xFFE74C3C), Color(0xFF2ECC71), Color(0xFF3498DB),
    Color(0xFFF39C12), Color(0xFF9B59B6), Color(0xFF1ABC9C))

private fun mmwColor(id: Int, inside: Boolean) =
    if (inside) MMW_COLORS[(id - 1).mod(MMW_COLORS.size)] else Color(0xFF888888)

/* ═══════════════════ 人体存在(E54-24LD12B) ═══════════════════ */

@Composable
fun PresenceScreen(ui: UiState) {
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Spacer(Modifier.height(4.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusChip(ui.presenceOnline, "在线", "离线")
            Spacer(Modifier.weight(1f))
            Text("人体存在感应 · ${ui.presence.size} 个传感器", fontSize = 12.sp, color = Tok.Text2, style = Tnum)
        }
        Spacer(Modifier.height(12.dp))
        if (ui.presence.isEmpty()) {
            GlassSurface(shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
                Box(Modifier.fillMaxWidth().height(160.dp), contentAlignment = Alignment.Center) {
                    Text(
                        if (ui.presenceOnline) "云端在线,但没有传感器上报\n检查 XIAO 是否连上 WiFi(天线!)"
                        else "等待传感器数据…",
                        fontSize = 13.sp, color = Tok.Text3, lineHeight = 20.sp)
                }
            }
        }
        ui.presence.forEach { s ->
            val stateLabel = when (s.state) {
                1 -> "运动"; 2 -> "静止"; 3 -> "运动 + 静止"; else -> "无人"
            }
            GlassSurface(shape = RoundedCornerShape(24.dp), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(18.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(52.dp).background(
                            if (s.present) Tok.Green.copy(alpha = 0.9f) else Tok.IconOffBg, CircleShape),
                            contentAlignment = Alignment.Center) {
                            Text(if (s.present) "有" else "无", fontSize = 20.sp,
                                fontWeight = FontWeight.Bold,
                                color = if (s.present) Color.White else Tok.Text3)
                        }
                        Spacer(Modifier.width(14.dp))
                        Column {
                            Text(if (s.present) "有人 · $stateLabel" else "无人",
                                fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                            Text("传感器 ${s.id} · 0.2~4.5m", fontSize = 12.sp, color = Tok.Text3)
                        }
                    }
                    Spacer(Modifier.height(16.dp))
                    PresenceBar("运动距离", s.mvCm, s.mvE, Color(0xFFF0883E))
                    Spacer(Modifier.height(12.dp))
                    PresenceBar("静止距离", s.stCm, s.stE, Tok.Blue)
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

@Composable
private fun PresenceBar(label: String, cm: Int, energy: Int, color: Color) {
    Column {
        Row {
            Text("$label $cm cm", fontSize = 13.sp, color = Tok.Text2, style = Tnum)
            Spacer(Modifier.weight(1f))
            Text("能量 $energy", fontSize = 12.sp, color = Tok.Text3, style = Tnum)
        }
        Spacer(Modifier.height(5.dp))
        Box(Modifier.fillMaxWidth().height(8.dp)
            .background(Tok.IconOffBg, RoundedCornerShape(4.dp))) {
            Box(Modifier.fillMaxWidth((cm / 450f).coerceIn(0f, 1f)).height(8.dp)
                .background(color, RoundedCornerShape(4.dp)))
        }
    }
}

/* 光斑灯条:毫米波目标 → 虚拟 WS2812 灯条上的高斯光斑(移植 humanthere_2812 渲染)。
   y=左右偏→灯条位置;|x|=深度→近窄亮暖(红)、远宽暗冷(蓝);多目标亮度叠加。 */
@Composable
private fun MmwaveLightStrip(targets: List<MmwaveTarget>) {
    GlassSurface(shape = RoundedCornerShape(20.dp), level = GlassLevel.Dark, modifier = Modifier.fillMaxWidth()) {
        Canvas(Modifier.fillMaxWidth().height(70.dp).padding(horizontal = 14.dp, vertical = 12.dp)) {
            val n = 120
            val buf = Array(n) { floatArrayOf(0f, 0f, 0f) }
            targets.forEach { t ->
                val pos = (t.y / 4f).coerceIn(0f, 1f)                 // Y_SPAN=4
                val close = 1f - (abs(t.x) / 5f).coerceIn(0f, 1f)     // PY_MAX=5
                val c = pos * (n - 1)
                val sigma = 2.5f + (20f - 2.5f) * (1f - close)        // 近窄远宽(灯)
                val amp = 0.45f + (1f - 0.45f) * close
                val hue = (((240f + (0f - 240f) * close) % 360f) + 360f) % 360f
                val hc = Color.hsv(hue, 1f, 1f)
                val cr = hc.red * 255f; val cg = hc.green * 255f; val cb = hc.blue * 255f
                val inv = 1f / (2f * sigma * sigma)
                val lo = max(0, (c - 3f * sigma).toInt()); val hi = min(n, (c + 3f * sigma).toInt() + 1)
                for (i in lo until hi) {
                    val d = i - c; val g = exp(-d * d * inv) * amp
                    buf[i][0] += cr * g; buf[i][1] += cg * g; buf[i][2] += cb * g
                }
            }
            val gap = 1.5.dp.toPx(); val cw = (size.width - (n - 1) * gap) / n
            val ch = size.height * 0.72f; val cyc = size.height / 2f; val rad = CornerRadius(1.5.dp.toPx())
            for (i in 0 until n) {
                val r = min(255f, buf[i][0]); val g = min(255f, buf[i][1]); val b = min(255f, buf[i][2])
                val color = if (r + g + b > 8f) Color(r / 255f, g / 255f, b / 255f) else Color(0xFF141C24)
                drawRoundRect(color, topLeft = Offset(i * (cw + gap), cyc - ch / 2f),
                    size = Size(cw, ch), cornerRadius = rad)
            }
        }
    }
}

@Composable
fun MmwaveScreen(ui: UiState, vm: AppViewModel, onOpenRemote: () -> Unit = {}) {
    val tm = rememberTextMeasurer()
    val targets = ui.mmwave
    val trails = ui.mmwaveTrails
    val simColor = Color(0xFFE84AC4)
    val simMode = ui.simActive && ui.simTarget != null
    val shown = if (simMode) listOf(ui.simTarget!!) else targets
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Spacer(Modifier.height(4.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusChip(ui.mmwaveOnline || ui.simActive, "在线", "离线")
            Spacer(Modifier.weight(1f))
            Text("走廊人员定位 · ${shown.size} 人",
                fontSize = 12.sp, color = Tok.Text2, style = Tnum)
            Spacer(Modifier.width(10.dp))
            val simBg = if (ui.simActive) simColor.copy(alpha = 0.16f) else Color.White.copy(alpha = 0.5f)
            Surface(shape = RoundedCornerShape(50), color = simBg,
                modifier = Modifier.then(pressScale(RoundedCornerShape(50)) { vm.setMmwaveSim(!ui.simActive) })) {
                Row(Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.TouchApp, null, Modifier.size(15.dp),
                        tint = if (ui.simActive) simColor else Tok.Text2)
                    Spacer(Modifier.width(5.dp))
                    Text("1", fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold, color = if (ui.simActive) simColor else Tok.Text2)
                }
            }
        }
        Spacer(Modifier.height(12.dp))
        GlassSurface(shape = RoundedCornerShape(24.dp), level = GlassLevel.Dark,
            modifier = Modifier.fillMaxWidth()) {
            Box(Modifier.fillMaxWidth().aspectRatio(1.12f)) {
                Canvas(Modifier.fillMaxSize().padding(12.dp)
                    .pointerInput(ui.simActive) {                      // 拖拽放点(米)
                        if (!ui.simActive) return@pointerInput
                        val pd = 16.dp.toPx()
                        val cx = size.width / 2f
                        val pm = min((size.height - pd * 2) / MMW_MAXR,
                            (size.width / 2f - pd) / (MMW_MAXR * sin(MMW_FOV * 0.017453f)))
                        fun place(p: Offset) = vm.updateMmwaveSim(
                            ((p.x - cx) / pm).coerceIn(-MMW_MAXR, MMW_MAXR),
                            ((p.y - pd) / pm).coerceIn(0.05f, MMW_MAXR))
                        detectDragGestures(
                            onDragStart = { place(it) },
                            onDrag = { c, _ -> place(c.position); c.consume() },
                            onDragEnd = { vm.commitMmwaveSim() })
                    }
                    .pointerInput(ui.simActive) {                      // 点按放点
                        if (!ui.simActive) return@pointerInput
                        val pd = 16.dp.toPx()
                        val cx = size.width / 2f
                        val pm = min((size.height - pd * 2) / MMW_MAXR,
                            (size.width / 2f - pd) / (MMW_MAXR * sin(MMW_FOV * 0.017453f)))
                        detectTapGestures { p ->
                            vm.updateMmwaveSim(
                                ((p.x - cx) / pm).coerceIn(-MMW_MAXR, MMW_MAXR),
                                ((p.y - pd) / pm).coerceIn(0.05f, MMW_MAXR))
                            vm.commitMmwaveSim()
                        }
                    }
                ) {
                    val pad = 16.dp.toPx()
                    val ox = size.width / 2f
                    val oy = pad                       // 传感器原点=顶部中央(墙在顶)
                    val ppm = min(
                        (size.height - pad * 2) / MMW_MAXR,
                        (size.width / 2f - pad) / (MMW_MAXR * sin(MMW_FOV * 0.017453f)))
                    fun proj(x: Float, y: Float) = Offset(ox + x * ppm, oy + y * ppm)
                    val o0 = proj(0f, 0f)
                    // 距离环(±60° 半扇弧)+ 标签
                    for (r in 1..MMW_MAXR.toInt()) {
                        val p = Path(); var first = true; var deg = -MMW_FOV
                        while (deg <= MMW_FOV + 0.1f) {
                            val a = deg * 0.017453f
                            val o = proj(r * sin(a), r * cos(a))
                            if (first) { p.moveTo(o.x, o.y); first = false } else p.lineTo(o.x, o.y)
                            deg += 5f
                        }
                        drawPath(p, Color(0xFF274060), style = Stroke(0.8.dp.toPx()))
                        val lbl = proj(0f, r.toFloat())
                        drawText(tm, "${r}m", topLeft = Offset(lbl.x + 2.dp.toPx(), lbl.y - 7.dp.toPx()),
                            style = TextStyle(color = Color(0x805B7AA8), fontSize = 8.sp))
                    }
                    // 角度线 ±60° 每 20°
                    var deg = -MMW_FOV
                    while (deg <= MMW_FOV + 0.1f) {
                        val a = deg * 0.017453f
                        drawLine(Color(0xFF223550), o0, proj(MMW_MAXR * sin(a), MMW_MAXR * cos(a)), 0.8.dp.toPx())
                        deg += 20f
                    }
                    // 有效探测范围多边形(手册图6-3):填充 + 描边
                    val cov = Path(); cov.moveTo(o0.x, o0.y)
                    MMW_COVERAGE.forEach { (ang, r) ->
                        val a = ang * 0.017453f; val o = proj(r * sin(a), r * cos(a)); cov.lineTo(o.x, o.y)
                    }
                    cov.close()
                    drawPath(cov, Color(0xFF2F81F7).copy(alpha = 0.10f))
                    drawPath(cov, Color(0xFF2F81F7).copy(alpha = 0.6f), style = Stroke(1.4.dp.toPx()))
                    // 墙面线(顶部,传感器所在) + 原点三角
                    drawLine(Color(0xFF8899AA), Offset(0f, oy), Offset(size.width, oy), 2.5.dp.toPx())
                    val tri = Path()
                    tri.moveTo(o0.x, o0.y - 6.dp.toPx())
                    tri.lineTo(o0.x - 5.dp.toPx(), o0.y + 4.dp.toPx())
                    tri.lineTo(o0.x + 5.dp.toPx(), o0.y + 4.dp.toPx()); tri.close()
                    drawPath(tri, Color(0xFFF1C40F))
                    // 轨迹拖尾(模拟时隐藏)
                    if (!simMode) trails.forEach { (id, hist) ->
                        if (hist.size >= 2) {
                            val p = Path(); var first = true
                            hist.forEach { h ->
                                val o = proj(h.x, h.y)
                                if (first) { p.moveTo(o.x, o.y); first = false } else p.lineTo(o.x, o.y)
                            }
                            drawPath(p, MMW_COLORS[(id - 1).mod(MMW_COLORS.size)].copy(alpha = 0.6f),
                                style = Stroke(1.6.dp.toPx()))
                        }
                    }
                    // 目标点 + 编号(模拟目标用洋红 + 外环 + "手动")
                    shown.forEach { t ->
                        val o = proj(t.x, t.y); val col = if (simMode) simColor else mmwColor(t.id, t.inside)
                        drawCircle(col.copy(alpha = 0.22f), 16.dp.toPx(), o)
                        drawCircle(col, 8.dp.toPx(), o)
                        drawCircle(Color.White, 8.dp.toPx(), o, style = Stroke(1.5.dp.toPx()))
                        if (simMode) drawCircle(col, 20.dp.toPx(), o, style = Stroke(2.dp.toPx()))
                        drawText(tm, if (simMode) "1" else "#${t.id}",
                            topLeft = Offset(o.x + 12.dp.toPx(), o.y - 20.dp.toPx()),
                            style = TextStyle(
                                color = if (simMode) col else if (t.inside) Color.White else Color(0xFFAAAAAA),
                                fontSize = 14.sp, fontWeight = FontWeight.Bold))
                    }
                }
                Surface(shape = RoundedCornerShape(6.dp), color = Color(0x66000000),
                    modifier = Modifier.align(Alignment.TopEnd).padding(10.dp)) {
                    Text("走廊 · ±60° / 8m", fontSize = 10.sp, color = Color(0x99FFFFFF),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 3.dp))
                }
                if (ui.simActive && ui.simTarget == null)
                    Text("点按雷达图放置一个人 · 可拖动",
                        color = Color(0xE6E84AC4), fontSize = 13.sp, modifier = Modifier.align(Alignment.Center))
                else if (shown.isEmpty())
                    Text(if (ui.mmwaveOnline) "走廊无人" else "等待雷达数据…",
                        color = Color(0x80FFFFFF), fontSize = 13.sp, modifier = Modifier.align(Alignment.Center))
            }
        }
        Spacer(Modifier.height(12.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("光斑灯条 · HUMANTHERE", fontSize = 12.sp, color = Tok.Text2)
            Spacer(Modifier.weight(1f))
            Text("近暖窄 · 远冷宽", fontSize = 10.sp, color = Tok.Text3)
        }
        Spacer(Modifier.height(8.dp))
        MmwaveLightStrip(shown)
        Spacer(Modifier.height(10.dp))
        GlassSurface(shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth().then(pressScale(RoundedCornerShape(16.dp)) { onOpenRemote() })) {
            Row(Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(34.dp).background(Tok.Blue.copy(alpha = 0.14f), CircleShape),
                    contentAlignment = Alignment.Center) {
                    Icon(Icons.Filled.Bluetooth, null, Modifier.size(18.dp), tint = Tok.Blue)
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("手动遥控光斑条", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                    Text("触屏拖动模拟人的位置 · 蓝牙直连实体灯条", fontSize = 11.sp, color = Tok.Text3)
                }
                Icon(Icons.Filled.KeyboardArrowRight, null, tint = Tok.Text3)
            }
        }
        Spacer(Modifier.height(14.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("检测到的人", fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold, color = Tok.Text1)
            Spacer(Modifier.weight(1f))
            Text("${shown.size} 个", fontSize = 12.sp, color = Tok.Text2, style = Tnum)
        }
        Spacer(Modifier.height(8.dp))
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp),
            contentPadding = PaddingValues(bottom = 12.dp)) {
            items(shown, key = { it.id }) { t ->
                val col = if (simMode) simColor else mmwColor(t.id, t.inside)
                GlassSurface(shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(34.dp).background(col.copy(alpha = 0.18f), CircleShape),
                            contentAlignment = Alignment.Center) {
                            Text("${t.id}", color = col, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text("#${t.id}" + if (!t.inside) " (界外)" else "",
                                fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text1)
                            Text("沿走廊 ${t.x.f1()} m · 离墙 ${t.y.f1()} m",
                                fontSize = 11.sp, color = Tok.Text3, style = Tnum)
                        }
                        Text("${t.v.f1()} m/s", fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
                            color = if (t.v < 0) Tok.Green else Tok.Text2, style = Tnum)
                    }
                }
            }
        }
    }
}

/* ═══════════════════ 监控(板子 MJPEG) ═══════════════════ */

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MonitorScreen(ui: UiState, vm: AppViewModel) {
    var port by remember { mutableStateOf(vm.monitorPort) }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Spacer(Modifier.height(4.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusChip(ui.monitor != null, "直播中", "连接中")
            Spacer(Modifier.weight(1f))
            Text(ui.monitorStatus, fontSize = 12.sp, color = Tok.Text2)
        }
        Spacer(Modifier.height(12.dp))
        val srcs = listOf(8093 to "人脸门禁", 8090 to "物体检测")
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            srcs.forEachIndexed { i, (p, lab) ->
                SegmentedButton(
                    selected = port == p,
                    onClick = { port = p; vm.changeMonitorPort(p) },
                    shape = SegmentedButtonDefaults.itemShape(index = i, count = srcs.size),
                    colors = SegmentedButtonDefaults.colors(
                        activeContainerColor = Tok.BlueTint,
                        activeContentColor = Color(0xFF0A5FCC),
                        inactiveContainerColor = Color.White.copy(alpha = 0.55f),
                        inactiveContentColor = Tok.Text2),
                    icon = {},
                    label = { Text(lab, fontSize = 13.sp) },
                )
            }
        }
        Spacer(Modifier.height(12.dp))
        GlassSurface(shape = RoundedCornerShape(24.dp), level = GlassLevel.Dark,
            modifier = Modifier.fillMaxWidth().aspectRatio(4f / 3f)) {
            Box(contentAlignment = Alignment.Center) {
                val bmp = ui.monitor
                if (bmp != null) {
                    Image(bmp, "视频流", Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
                    Surface(shape = RoundedCornerShape(50), color = Color.Black.copy(alpha = 0.55f),
                        modifier = Modifier.align(Alignment.TopStart).padding(12.dp)) {
                        Row(Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            PulseDot(Tok.Red)
                            Spacer(Modifier.width(5.dp))
                            Text("LIVE", fontSize = 11.sp, fontWeight = FontWeight.Bold, color = Color.White)
                        }
                    }
                } else {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        CircularProgressIndicator(color = Tok.Blue)
                        Spacer(Modifier.height(12.dp))
                        Text(ui.monitorStatus, fontSize = 14.sp, color = Color(0xB3FFFFFF))
                    }
                }
            }
        }
        Spacer(Modifier.height(12.dp))
        GlassSurface(shape = Tile, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                InfoRow("视频源", "http://${vm.client.host}:$port/stream")
                Spacer(Modifier.height(8.dp))
                InfoRow("说明", if (port == 8093) "人脸门禁流:带识别框与绊线" else "物体检测流:需板子端服务开启")
            }
        }
    }
}

@Composable
private fun InfoRow(label: String, value: String) = Row {
    Text(label, fontSize = 12.sp, color = Tok.Text3, modifier = Modifier.width(52.dp))
    Text(value, fontSize = 12.sp, color = Tok.Text2)
}

/* ═══════════════════ 通用组件 ═══════════════════ */

@Composable
fun StatusChip(live: Boolean, liveText: String, staleText: String) {
    Surface(shape = RoundedCornerShape(50), color = if (live) Tok.GreenBg else Tok.OrangeBg) {
        Row(Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically) {
            PulseDot(if (live) Tok.Green else Tok.Orange)
            Spacer(Modifier.width(6.dp))
            Text(if (live) liveText else staleText, fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
                color = if (live) Tok.GreenText else Tok.OrangeText)
        }
    }
}

@Composable
fun PulseDot(color: Color) {
    val pulse by rememberInfiniteTransition(label = "pulse").animateFloat(
        0.45f, 1f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "alpha")
    Box(Modifier.size(7.dp).graphicsLayer { alpha = pulse }.background(color, CircleShape))
}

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
        val fill = Path().apply { addPath(path); lineTo(size.width, size.height); lineTo(0f, size.height); close() }
        drawPath(fill, Brush.verticalGradient(listOf(color.copy(alpha = 0.20f), color.copy(alpha = 0f))))
        drawPath(path, color, style = Stroke(2.dp.toPx()))
    }
}

@Composable
fun Loading(status: String) =
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator(color = Tok.Blue)
            Spacer(Modifier.height(12.dp))
            Text(status, fontSize = 14.sp, color = Tok.Text2)
            Spacer(Modifier.height(4.dp))
            Text("右上角设置里填板子 IP / 端口", fontSize = 12.sp, color = Tok.Text3)
        }
    }

@Composable
private fun SectionTitle(t: String) =
    Text(t, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Tok.Text2,
        modifier = Modifier.padding(top = 4.dp, bottom = 8.dp))

private fun Double.f0() = "%.0f".format(this)
private fun Double.f1() = "%.1f".format(this)
private fun Double.f2() = "%.2f".format(this)
private fun Float.f1() = "%.1f".format(this)
