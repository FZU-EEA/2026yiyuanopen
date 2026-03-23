package com.bsd.monitor.ble

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.*
import android.bluetooth.le.*
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelUuid
import android.util.Log
import androidx.core.content.ContextCompat
import com.bsd.monitor.model.BsdState
import com.bsd.monitor.model.BsdTarget
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.UUID

// ── NUS UUIDs ────────────────────────────────────────────────────────────────
private val NUS_SERVICE_UUID  = UUID.fromString("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
private val NUS_TX_UUID       = UUID.fromString("6E400003-B5A3-F393-E0A9-E50E24DCCA9E")
private val CCCD_UUID         = UUID.fromString("00002902-0000-1000-8000-00805F9B34FB")

private const val TAG = "BleManager"
private const val DEVICE_NAME = "BSD-Radar"
private const val BSD_MAGIC   = 0xBD.toByte()

// ── BLE status sealed class ──────────────────────────────────────────────────
sealed class BleStatus {
    data object Idle       : BleStatus()
    data object Scanning   : BleStatus()
    data object Connecting : BleStatus()
    data class  Connected(val deviceName: String) : BleStatus()
    data class  Error(val msg: String)            : BleStatus()
}

// ── Discovered device holder ─────────────────────────────────────────────────
data class ScannedDevice(
    val device: BluetoothDevice,
    val name: String,
    val rssi: Int,
    val address: String
)

@SuppressLint("MissingPermission")
class BleManager(private val context: Context) {

    private val bluetoothManager =
        context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
    private val adapter: BluetoothAdapter? get() = bluetoothManager.adapter
    private val scanner: BluetoothLeScanner? get() = adapter?.bluetoothLeScanner

    // ── State flows ──────────────────────────────────────────────────────────
    private val _bleStatus  = MutableStateFlow<BleStatus>(BleStatus.Idle)
    val bleStatus: StateFlow<BleStatus> = _bleStatus.asStateFlow()

    private val _bsdState   = MutableStateFlow(BsdState())
    val bsdState: StateFlow<BsdState> = _bsdState.asStateFlow()

    private val _scannedDevices = MutableStateFlow<List<ScannedDevice>>(emptyList())
    val scannedDevices: StateFlow<List<ScannedDevice>> = _scannedDevices.asStateFlow()

    // ── Internal state ────────────────────────────────────────────────────────
    private var gatt: BluetoothGatt? = null
    private var scanning = false
    private var frameCount = 0
    private var lastConnectedDevice: BluetoothDevice? = null
    @Volatile private var lastNotifyMs = 0L

    // ── Notification watchdog ─────────────────────────────────────────────────
    private val watchdogHandler = Handler(Looper.getMainLooper())
    private val watchdogRunnable = object : Runnable {
        override fun run() {
            if (_bleStatus.value is BleStatus.Connected) {
                val age = System.currentTimeMillis() - lastNotifyMs
                if (lastNotifyMs > 0 && age > 5000) {
                    Log.w(TAG, "Notify timeout ${age}ms — reconnecting")
                    val device = lastConnectedDevice
                    gatt?.disconnect()
                    gatt?.close()
                    gatt = null
                    _bleStatus.value = BleStatus.Connecting
                    _bsdState.value  = BsdState()
                    if (device != null) {
                        watchdogHandler.postDelayed({ connect(device) }, 600)
                    } else {
                        _bleStatus.value = BleStatus.Idle
                    }
                    return   // don't reschedule; connect() restarts the watchdog
                }
                watchdogHandler.postDelayed(this, 3000)
            }
        }
    }

    // ── Permission check ──────────────────────────────────────────────────────
    fun hasRequiredPermissions(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            hasPermission(Manifest.permission.BLUETOOTH_SCAN) &&
            hasPermission(Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            hasPermission(Manifest.permission.ACCESS_FINE_LOCATION)
        }
    }

    private fun hasPermission(perm: String) =
        ContextCompat.checkSelfPermission(context, perm) == PackageManager.PERMISSION_GRANTED

    // ── Scan ──────────────────────────────────────────────────────────────────
    fun startScan() {
        if (!hasRequiredPermissions()) {
            _bleStatus.value = BleStatus.Error("缺少蓝牙权限")
            return
        }
        if (adapter?.isEnabled != true) {
            _bleStatus.value = BleStatus.Error("蓝牙未开启")
            return
        }
        if (scanning) return

        _scannedDevices.value = emptyList()
        scanning = true
        _bleStatus.value = BleStatus.Scanning

        val filters = listOf(
            ScanFilter.Builder()
                .setServiceUuid(ParcelUuid(NUS_SERVICE_UUID))
                .build(),
            ScanFilter.Builder()
                .setDeviceName(DEVICE_NAME)
                .build()
        )
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()

        scanner?.startScan(filters, settings, scanCallback)
        Log.i(TAG, "BLE scan started")
    }

    fun stopScan() {
        if (!scanning) return
        scanning = false
        scanner?.stopScan(scanCallback)
        Log.i(TAG, "BLE scan stopped")
        if (_bleStatus.value is BleStatus.Scanning) {
            _bleStatus.value = BleStatus.Idle
        }
    }

    private val scanCallback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val name = result.device.name ?: result.scanRecord?.deviceName ?: return
            val address = result.device.address
            val rssi = result.rssi
            val current = _scannedDevices.value.toMutableList()
            val idx = current.indexOfFirst { it.address == address }
            val scanned = ScannedDevice(result.device, name, rssi, address)
            if (idx >= 0) current[idx] = scanned else current.add(scanned)
            _scannedDevices.value = current
        }

        override fun onScanFailed(errorCode: Int) {
            scanning = false
            _bleStatus.value = BleStatus.Error("扫描失败 code=$errorCode")
            Log.e(TAG, "Scan failed: $errorCode")
        }
    }

    // ── Connect ───────────────────────────────────────────────────────────────
    fun connect(device: BluetoothDevice) {
        stopScan()
        _bleStatus.value = BleStatus.Connecting
        gatt?.let {
            // Clear cached GATT profile so Android re-discovers services fresh
            try {
                val refresh = it.javaClass.getMethod("refresh")
                refresh.invoke(it)
            } catch (_: Exception) {}
            it.close()
        }
        gatt = device.connectGatt(context, false, gattCallback, BluetoothDevice.TRANSPORT_LE)
        Log.i(TAG, "Connecting to ${device.address}")
    }

    // ── Disconnect ────────────────────────────────────────────────────────────
    fun disconnect() {
        watchdogHandler.removeCallbacks(watchdogRunnable)
        lastNotifyMs = 0L
        gatt?.disconnect()
        gatt?.close()
        gatt = null
        _bleStatus.value = BleStatus.Idle
        _bsdState.value  = BsdState()
        Log.i(TAG, "Disconnected")
    }

    // ── GATT callback ────────────────────────────────────────────────────────
    private val gattCallback = object : BluetoothGattCallback() {

        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            when (newState) {
                BluetoothProfile.STATE_CONNECTED -> {
                    Log.i(TAG, "GATT connected, requesting MTU")
                    g.requestMtu(64)
                }
                BluetoothProfile.STATE_DISCONNECTED -> {
                    Log.i(TAG, "GATT disconnected status=$status")
                    gatt?.close()
                    gatt = null
                    _bleStatus.value = if (status == BluetoothGatt.GATT_SUCCESS)
                        BleStatus.Idle
                    else
                        BleStatus.Error("连接断开 status=$status")
                    _bsdState.value = BsdState()
                }
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            Log.i(TAG, "MTU changed to $mtu, discovering services")
            g.discoverServices()
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            if (status != BluetoothGatt.GATT_SUCCESS) {
                _bleStatus.value = BleStatus.Error("服务发现失败 status=$status")
                return
            }
            val service = g.getService(NUS_SERVICE_UUID)
            if (service == null) {
                _bleStatus.value = BleStatus.Error("未找到NUS服务")
                return
            }
            val txChar = service.getCharacteristic(NUS_TX_UUID)
            if (txChar == null) {
                _bleStatus.value = BleStatus.Error("未找到TX特征")
                return
            }
            enableNotify(g, txChar)
        }

        private fun enableNotify(g: BluetoothGatt, char: BluetoothGattCharacteristic) {
            val notifyOk = g.setCharacteristicNotification(char, true)
            Log.i(TAG, "setCharacteristicNotification=$notifyOk  char=${char.uuid}")
            val descriptor = char.getDescriptor(CCCD_UUID)
            if (descriptor == null) {
                Log.e(TAG, "CCCD descriptor NOT FOUND — notifications will not work!")
                _bleStatus.value = BleStatus.Error("CCCD未找到，无法订阅通知")
                return
            }
            Log.i(TAG, "CCCD descriptor found, writing ENABLE_NOTIFICATION_VALUE")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                g.writeDescriptor(descriptor, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
            } else {
                @Suppress("DEPRECATION")
                descriptor.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                @Suppress("DEPRECATION")
                g.writeDescriptor(descriptor)
            }
            Log.i(TAG, "Writing CCCD to enable notifications")
            // 等 onDescriptorWrite 确认后再标记 Connected
        }

        override fun onDescriptorWrite(
            g: BluetoothGatt,
            descriptor: BluetoothGattDescriptor,
            status: Int
        ) {
            if (descriptor.uuid == CCCD_UUID) {
                if (status == BluetoothGatt.GATT_SUCCESS) {
                    Log.i(TAG, "CCCD write success — notifications enabled")
                    val deviceName = g.device.name ?: g.device.address
                    lastConnectedDevice = g.device
                    lastNotifyMs = System.currentTimeMillis()
                    watchdogHandler.removeCallbacks(watchdogRunnable)
                    watchdogHandler.postDelayed(watchdogRunnable, 8000)
                    frameCount = 0
                    _bleStatus.value = BleStatus.Connected(deviceName)
                } else {
                    Log.e(TAG, "CCCD write failed status=$status")
                    _bleStatus.value = BleStatus.Error("通知订阅失败 status=$status")
                }
            }
        }

        @Deprecated("Used for API < 33")
        override fun onCharacteristicChanged(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic
        ) {
            if (characteristic.uuid == NUS_TX_UUID) {
                @Suppress("DEPRECATION")
                val v = characteristic.value
                Log.d(TAG, "notify(legacy) ${v?.size}B: ${v?.take(4)}")
                if (v != null) parseBsdPacket(v)
            }
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            value: ByteArray
        ) {
            if (characteristic.uuid == NUS_TX_UUID) {
                Log.d(TAG, "notify(API33) ${value.size}B: ${value.take(4)}")
                parseBsdPacket(value)
            }
        }
    }

    // ── BSD packet parser ────────────────────────────────────────────────────
    private fun parseBsdPacket(data: ByteArray) {
        // Packet: [0xBD][count:u8][r:s8, a:s8, v:s8, id:u8] × count
        Log.d(TAG, "parseBsdPacket ${data.size}B  [0]=0x${(data.getOrNull(0)?.toInt()?.and(0xFF))?.toString(16)}")
        if (data.size < 2) return
        if (data[0] != BSD_MAGIC) {
            Log.w(TAG, "Invalid magic: 0x${(data[0].toInt() and 0xFF).toString(16)} (expected 0xbd)")
            return
        }
        val count = data[1].toInt() and 0xFF
        val expectedLen = 2 + count * 4
        if (data.size < expectedLen) {
            Log.w(TAG, "Packet too short: ${data.size} < $expectedLen")
            return
        }
        val targets = mutableListOf<BsdTarget>()
        var offset = 2
        repeat(count) {
            val range    = data[offset].toInt()
            val angle    = data[offset + 1].toInt()
            val velocity = data[offset + 2].toInt()
            val id       = data[offset + 3].toInt() and 0xFF
            targets.add(BsdTarget(range, angle, velocity, id))
            offset += 4
        }
        lastNotifyMs = System.currentTimeMillis()
        frameCount++
        _bsdState.value = BsdState(targets = targets, frameCount = frameCount)
        Log.v(TAG, "Frame #$frameCount: ${targets.size} target(s)")
    }
}
