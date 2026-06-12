package com.bsd.monitor.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.bsd.monitor.ble.BleStatus
import com.bsd.monitor.ble.ScannedDevice
import com.bsd.monitor.ui.theme.*
import com.bsd.monitor.viewmodel.BsdViewModel
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ScanScreen(
    viewModel: BsdViewModel,
    onConnected: () -> Unit
) {
    val bleStatus    by viewModel.bleStatus.collectAsState()
    val devices      by viewModel.scannedDevices.collectAsState()
    val snackbarHost = remember { SnackbarHostState() }
    val scope        = rememberCoroutineScope()

    var showPermissionDialog by remember { mutableStateOf(false) }

    // Navigate when connected
    LaunchedEffect(bleStatus) {
        if (bleStatus is BleStatus.Connected) onConnected()
        if (bleStatus is BleStatus.Error) {
            val msg = (bleStatus as BleStatus.Error).msg
            scope.launch { snackbarHost.showSnackbar(msg) }
        }
    }

    // ── Permission launcher ───────────────────────────────────────────────────
    val permissions = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        arrayOf(
            Manifest.permission.BLUETOOTH_SCAN,
            Manifest.permission.BLUETOOTH_CONNECT
        )
    } else {
        arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { granted ->
        if (granted.values.all { it }) {
            viewModel.startScan()
        } else {
            scope.launch { snackbarHost.showSnackbar("需要蓝牙权限才能扫描设备") }
        }
    }

    fun onScanClick() {
        if (viewModel.needsPermissions) {
            showPermissionDialog = true
        } else {
            viewModel.startScan()
        }
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHost) },
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            "BSD 盲区雷达",
                            fontWeight = FontWeight.Bold,
                            fontSize   = 20.sp
                        )
                        Text(
                            "选择蓝牙设备连接",
                            fontSize  = 12.sp,
                            color     = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.6f)
                        )
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor    = SurfaceDark,
                    titleContentColor = CyanPrimary
                )
            )
        },
        floatingActionButton = {
            ScanFab(
                isScanning = bleStatus is BleStatus.Scanning,
                onClick    = ::onScanClick
            )
        },
        containerColor = BackgroundDark
    ) { paddingValues ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
        ) {
            when {
                bleStatus is BleStatus.Connecting -> {
                    ConnectingOverlay()
                }
                devices.isEmpty() && bleStatus !is BleStatus.Scanning -> {
                    EmptyState(modifier = Modifier.align(Alignment.Center))
                }
                else -> {
                    DeviceList(
                        devices    = devices,
                        isScanning = bleStatus is BleStatus.Scanning,
                        onConnect  = { viewModel.connect(it) }
                    )
                }
            }
        }
    }

    // ── Permission rationale dialog ───────────────────────────────────────────
    if (showPermissionDialog) {
        AlertDialog(
            onDismissRequest = { showPermissionDialog = false },
            title   = { Text("需要蓝牙权限") },
            text    = { Text("BSD雷达监控需要蓝牙扫描和连接权限，用于发现并连接雷达传感器。") },
            confirmButton = {
                TextButton(onClick = {
                    showPermissionDialog = false
                    permissionLauncher.launch(permissions)
                }) { Text("授权") }
            },
            dismissButton = {
                TextButton(onClick = { showPermissionDialog = false }) { Text("取消") }
            },
            containerColor = SurfaceVariant
        )
    }
}

// ── Scan FAB with pulse animation ────────────────────────────────────────────
@Composable
private fun ScanFab(isScanning: Boolean, onClick: () -> Unit) {
    val pulseAnim = rememberInfiniteTransition(label = "pulse")
    val scale by pulseAnim.animateFloat(
        initialValue   = 1f,
        targetValue    = 1.15f,
        animationSpec  = infiniteRepeatable(
            animation = tween(700, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "fabScale"
    )

    FloatingActionButton(
        onClick          = onClick,
        modifier         = Modifier.scale(if (isScanning) scale else 1f),
        containerColor   = if (isScanning) CyanPrimary else MaterialTheme.colorScheme.primary,
        contentColor     = OnPrimary
    ) {
        Icon(
            imageVector  = if (isScanning) Icons.Default.Refresh else Icons.Default.Search,
            contentDescription = if (isScanning) "扫描中" else "开始扫描"
        )
    }
}

// ── Device list ───────────────────────────────────────────────────────────────
@Composable
private fun DeviceList(
    devices: List<ScannedDevice>,
    isScanning: Boolean,
    onConnect: (ScannedDevice) -> Unit
) {
    LazyColumn(
        contentPadding    = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        if (isScanning) {
            item {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(bottom = 4.dp)
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        strokeWidth = 2.dp,
                        color = CyanPrimary
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        "正在扫描附近设备...",
                        fontSize = 13.sp,
                        color    = CyanPrimary
                    )
                }
            }
        }
        items(devices, key = { it.address }) { device ->
            DeviceCard(device = device, onClick = { onConnect(device) })
        }
    }
}

// ── Device card ───────────────────────────────────────────────────────────────
@Composable
private fun DeviceCard(device: ScannedDevice, onClick: () -> Unit) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
        shape  = RoundedCornerShape(12.dp),
        colors = CardDefaults.cardColors(containerColor = SurfaceDark),
        elevation = CardDefaults.cardElevation(defaultElevation = 4.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // Bluetooth icon
            Box(
                modifier = Modifier
                    .size(44.dp)
                    .background(CyanPrimary.copy(alpha = 0.15f), CircleShape),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    Icons.Default.Search,
                    contentDescription = null,
                    tint   = CyanPrimary,
                    modifier = Modifier.size(24.dp)
                )
            }

            Spacer(Modifier.width(14.dp))

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text       = device.name,
                    fontWeight = FontWeight.SemiBold,
                    fontSize   = 15.sp,
                    color      = OnSurface
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text     = device.address,
                    fontSize = 11.sp,
                    color    = OnSurface.copy(alpha = 0.5f)
                )
            }

            // RSSI signal strength
            RssiIcon(rssi = device.rssi)
        }
    }
}

// ── RSSI icon ────────────────────────────────────────────────────────────────
@Composable
private fun RssiIcon(rssi: Int) {
    val icon = when {
        rssi >= -60 -> Icons.Default.Check
        rssi >= -75 -> Icons.Default.ArrowForward
        else        -> Icons.Default.Warning
    }
    val color = when {
        rssi >= -60 -> StatusSafe
        rssi >= -75 -> StatusCaution
        else        -> StatusWarning
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(icon, contentDescription = null, tint = color, modifier = Modifier.size(20.dp))
        Text(
            text     = "${rssi}dBm",
            fontSize = 9.sp,
            color    = color
        )
    }
}

// ── Connecting overlay ────────────────────────────────────────────────────────
@Composable
private fun ConnectingOverlay() {
    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CircularProgressIndicator(color = CyanPrimary, modifier = Modifier.size(48.dp))
            Spacer(Modifier.height(16.dp))
            Text("正在连接设备...", color = CyanPrimary, fontSize = 16.sp)
        }
    }
}

// ── Empty state ───────────────────────────────────────────────────────────────
@Composable
private fun EmptyState(modifier: Modifier = Modifier) {
    Column(
        modifier            = modifier,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Icon(
            Icons.Default.Warning,
            contentDescription = null,
            tint   = CyanPrimary.copy(alpha = 0.4f),
            modifier = Modifier.size(72.dp)
        )
        Spacer(Modifier.height(16.dp))
        Text(
            "点击右下角按钮开始扫描",
            color    = OnSurface.copy(alpha = 0.5f),
            fontSize = 15.sp
        )
        Spacer(Modifier.height(4.dp))
        Text(
            "确保 BSD 雷达已开机并处于配对模式",
            color    = OnSurface.copy(alpha = 0.35f),
            fontSize = 12.sp
        )
    }
}
