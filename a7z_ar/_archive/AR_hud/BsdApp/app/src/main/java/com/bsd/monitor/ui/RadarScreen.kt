package com.bsd.monitor.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.bsd.monitor.ble.BleStatus
import com.bsd.monitor.model.BsdState
import com.bsd.monitor.model.BsdTarget
import com.bsd.monitor.model.Zone
import com.bsd.monitor.ui.components.RadarView
import com.bsd.monitor.ui.theme.*
import com.bsd.monitor.viewmodel.BsdViewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RadarScreen(
    viewModel: BsdViewModel,
    onDisconnect: () -> Unit
) {
    val bleStatus by viewModel.bleStatus.collectAsState()
    val bsdState  by viewModel.bsdState.collectAsState()

    val deviceName = (bleStatus as? BleStatus.Connected)?.deviceName ?: "BSD-Radar"

    var showDisconnectDialog by remember { mutableStateOf(false) }

    // Auto-navigate away if disconnected externally
    LaunchedEffect(bleStatus) {
        if (bleStatus is BleStatus.Idle || bleStatus is BleStatus.Error) {
            onDisconnect()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            deviceName,
                            fontWeight = FontWeight.Bold,
                            fontSize   = 17.sp
                        )
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(
                                modifier = Modifier
                                    .size(7.dp)
                                    .background(StatusSafe, shape = CircleShape)
                            )
                            Spacer(Modifier.width(4.dp))
                            Text(
                                "已连接  ·  ${bsdState.frameCount} 帧",
                                fontSize = 11.sp,
                                color    = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
                            )
                        }
                    }
                },
                actions = {
                    IconButton(onClick = { showDisconnectDialog = true }) {
                        Icon(
                            Icons.Default.Close,
                            contentDescription = "断开连接",
                            tint = ErrorRed
                        )
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor    = SurfaceDark,
                    titleContentColor = CyanPrimary
                )
            )
        },
        containerColor = BackgroundDark
    ) { paddingValues ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
        ) {
            // ── Radar canvas (~60% height) ──────────────────────────────────
            RadarView(
                targets  = bsdState.targets,
                modifier = Modifier
                    .fillMaxWidth()
                    .fillMaxHeight(0.58f)
                    .padding(horizontal = 8.dp, vertical = 4.dp)
            )

            // ── Zone status cards ──────────────────────────────────────────
            ZoneStatusRow(
                targets  = bsdState.targets,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp, vertical = 6.dp)
            )

            // ── Stats row ─────────────────────────────────────────────────
            StatsRow(
                bsdState = bsdState,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 4.dp)
            )

            // ── Target list ───────────────────────────────────────────────
            if (bsdState.targets.isEmpty()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        "无目标",
                        color    = CyanPrimary.copy(alpha = 0.3f),
                        fontSize = 14.sp
                    )
                }
            } else {
                LazyColumn(
                    modifier        = Modifier.weight(1f),
                    contentPadding  = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    items(bsdState.targets, key = { it.id }) { target ->
                        TargetListItem(target = target)
                    }
                }
            }
        }
    }

    // ── Disconnect confirmation dialog ────────────────────────────────────────
    if (showDisconnectDialog) {
        AlertDialog(
            onDismissRequest = { showDisconnectDialog = false },
            title   = { Text("断开连接") },
            text    = { Text("确认断开与 $deviceName 的蓝牙连接？") },
            confirmButton = {
                TextButton(onClick = {
                    showDisconnectDialog = false
                    viewModel.disconnect()
                    onDisconnect()
                }) {
                    Text("断开", color = ErrorRed)
                }
            },
            dismissButton = {
                TextButton(onClick = { showDisconnectDialog = false }) { Text("取消") }
            },
            containerColor = SurfaceVariant
        )
    }
}

// ── Zone status row ───────────────────────────────────────────────────────────
@Composable
private fun ZoneStatusRow(targets: List<BsdTarget>, modifier: Modifier = Modifier) {
    val leftTargets   = targets.filter { it.zone == Zone.LEFT }
    val centerTargets = targets.filter { it.zone == Zone.CENTER }
    val rightTargets  = targets.filter { it.zone == Zone.RIGHT }

    Row(
        modifier            = modifier,
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        ZoneCard(
            zoneName  = "左盲区",
            targets   = leftTargets,
            baseColor = ZoneLeftColor,
            modifier  = Modifier.weight(1f)
        )
        ZoneCard(
            zoneName  = "正后方",
            targets   = centerTargets,
            baseColor = ZoneCenterColor,
            modifier  = Modifier.weight(1f)
        )
        ZoneCard(
            zoneName  = "右盲区",
            targets   = rightTargets,
            baseColor = ZoneRightColor,
            modifier  = Modifier.weight(1f)
        )
    }
}

@Composable
private fun ZoneCard(
    zoneName: String,
    targets: List<BsdTarget>,
    baseColor: Color,
    modifier: Modifier = Modifier
) {
    val maxThreat = targets.maxOfOrNull { it.threat } ?: -1
    val (statusText, bgColor, borderColor) = when (maxThreat) {
        2    -> Triple("警告", StatusWarningBg, StatusWarning)
        1    -> Triple("注意", StatusCautionBg, StatusCaution)
        0    -> Triple("安全", StatusSafeBg,    StatusSafe)
        else -> Triple("安全", SurfaceDark,     Color.Transparent)
    }

    // Glow pulse for warning
    val glowAnim = rememberInfiniteTransition(label = "glow")
    val glowAlpha by glowAnim.animateFloat(
        initialValue  = 0.4f,
        targetValue   = 1f,
        animationSpec = infiniteRepeatable(
            animation  = tween(500),
            repeatMode = RepeatMode.Reverse
        ),
        label = "glowAlpha"
    )
    val animatedBorder by animateColorAsState(
        targetValue     = if (maxThreat == 2) borderColor.copy(alpha = glowAlpha) else borderColor,
        animationSpec   = tween(200),
        label           = "borderColor"
    )

    val closestRange = targets.minOfOrNull { it.range }

    Card(
        modifier = modifier
            .border(
                width = if (maxThreat >= 0) 1.5.dp else 0.dp,
                color = animatedBorder,
                shape = RoundedCornerShape(10.dp)
            ),
        shape  = RoundedCornerShape(10.dp),
        colors = CardDefaults.cardColors(containerColor = bgColor)
    ) {
        Column(
            modifier            = Modifier
                .fillMaxWidth()
                .padding(vertical = 10.dp, horizontal = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text       = zoneName,
                fontSize   = 11.sp,
                fontWeight = FontWeight.Bold,
                color      = baseColor
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text       = statusText,
                fontSize   = 14.sp,
                fontWeight = FontWeight.ExtraBold,
                color      = when (maxThreat) {
                    2    -> StatusWarning
                    1    -> StatusCaution
                    0    -> StatusSafe
                    else -> OnSurface.copy(alpha = 0.4f)
                }
            )
            if (closestRange != null) {
                Spacer(Modifier.height(2.dp))
                Text(
                    text     = "${closestRange}m",
                    fontSize = 11.sp,
                    color    = OnSurface.copy(alpha = 0.7f)
                )
            }
        }
    }
}

// ── Stats row ────────────────────────────────────────────────────────────────
@Composable
private fun StatsRow(bsdState: BsdState, modifier: Modifier = Modifier) {
    Row(
        modifier            = modifier,
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment   = Alignment.CenterVertically
    ) {
        StatChip(
            label = "目标数",
            value = "${bsdState.targets.size}",
            icon  = Icons.Default.Notifications
        )
        StatChip(
            label = "帧序号",
            value = "${bsdState.frameCount}",
            icon  = Icons.Default.List
        )
        StatChip(
            label = "最大威胁",
            value = when (bsdState.targets.maxOfOrNull { it.threat } ?: -1) {
                2    -> "警告"
                1    -> "注意"
                0    -> "安全"
                else -> "--"
            },
            icon = Icons.Default.Warning
        )
    }
}

@Composable
private fun StatChip(label: String, value: String, icon: ImageVector) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier
            .clip(RoundedCornerShape(8.dp))
            .background(SurfaceDark)
            .padding(horizontal = 10.dp, vertical = 6.dp)
    ) {
        Icon(icon, contentDescription = null, tint = CyanPrimary, modifier = Modifier.size(14.dp))
        Spacer(Modifier.width(5.dp))
        Column {
            Text(label, fontSize = 9.sp, color = OnSurface.copy(alpha = 0.5f))
            Text(value, fontSize = 13.sp, fontWeight = FontWeight.Bold, color = CyanPrimary)
        }
    }
}

// ── Target list item ──────────────────────────────────────────────────────────
@Composable
private fun TargetListItem(target: BsdTarget) {
    val dotColor = when (target.threat) {
        2    -> TargetClose
        1    -> TargetMid
        else -> TargetFar
    }

    Card(
        shape  = RoundedCornerShape(8.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceVariant)
    ) {
        Row(
            modifier          = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(10.dp)
                        .background(dotColor, shape = CircleShape)
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    "ID ${target.id}",
                    fontSize   = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    color      = OnSurface
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                InfoChip(label = "${target.range}m",         icon = Icons.Default.ArrowForward)
                InfoChip(label = "${target.angle}°",         icon = Icons.Default.Refresh)
                InfoChip(label = "${"%.0f".format(target.speedKmh)}km/h", icon = Icons.Default.KeyboardArrowUp)
            }
        }
    }
}

@Composable
private fun InfoChip(label: String, icon: ImageVector) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier
            .clip(RoundedCornerShape(4.dp))
            .background(SurfaceDark)
            .padding(horizontal = 6.dp, vertical = 3.dp)
    ) {
        Icon(icon, contentDescription = null, tint = CyanPrimary.copy(alpha = 0.7f), modifier = Modifier.size(11.dp))
        Spacer(Modifier.width(3.dp))
        Text(label, fontSize = 11.sp, color = OnSurface)
    }
}
