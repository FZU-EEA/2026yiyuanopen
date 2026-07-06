package com.yiyuan.smarthome.data

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.SystemClock
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.util.UUID
import kotlin.math.roundToInt

/**
 * 和 tools/touch_control.html 完全同协议的 App 端遥控:
 * 连蓝牙设备名 humanthere2812(Nordic UART 服务),把触摸点写进控制特征,
 * 驱动实体 WS2812 光斑条(设备端跑 ble_main.py,不碰 WiFi/MQTT)。
 *
 * 写入协议(App -> 设备):
 *   byte0 = 触摸点数量 n(0..3)
 *   之后每点 4 字节:u_hi,u_lo,v_hi,v_lo(大端 uint16,各自 0..65535 代表 0.0..1.0)
 *   u = 左右(0=灯条最左,1=最右);v = 远近(0=最近/聚焦,1=最远/泛光)
 */
class HumanThereBle(private val appContext: Context) {

    enum class Phase { UNSUPPORTED, IDLE, SCANNING, CONNECTING, CONNECTED, FAILED }
    data class State(val phase: Phase, val msg: String)

    private val _state = MutableStateFlow(State(Phase.IDLE, "未连接"))
    val state: StateFlow<State> = _state

    private val adapter: BluetoothAdapter? =
        (appContext.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    private var gatt: BluetoothGatt? = null
    private var writeChar: BluetoothGattCharacteristic? = null
    private var scanning = false
    private var lastSend = 0L

    companion object {
        const val DEVICE_NAME = "humanthere2812"
        val SERVICE_UUID: UUID = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        val CHAR_UUID: UUID = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
        const val MAX_TOUCHES = 3
        private const val SEND_INTERVAL_MS = 40L   // ~25Hz,和网页遥控一致
    }

    private fun set(p: Phase, m: String) { _state.value = State(p, m) }

    val supported: Boolean get() = adapter != null

    @SuppressLint("MissingPermission")
    fun connect() {
        val ad = adapter
        if (ad == null) { set(Phase.UNSUPPORTED, "此设备不支持蓝牙"); return }
        if (!ad.isEnabled) { set(Phase.FAILED, "请先打开手机蓝牙"); return }
        val scanner = ad.bluetoothLeScanner
        if (scanner == null) { set(Phase.FAILED, "蓝牙扫描不可用"); return }
        disconnect()
        set(Phase.SCANNING, "搜索 $DEVICE_NAME …")
        val filters = listOf(ScanFilter.Builder().setDeviceName(DEVICE_NAME).build())
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        scanning = true
        try {
            scanner.startScan(filters, settings, scanCallback)
        } catch (e: SecurityException) {
            scanning = false; set(Phase.FAILED, "缺少蓝牙权限")
        }
    }

    @SuppressLint("MissingPermission")
    private fun stopScan() {
        if (!scanning) return
        scanning = false
        try { adapter?.bluetoothLeScanner?.stopScan(scanCallback) } catch (_: Exception) {}
    }

    private val scanCallback = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val dev = result.device ?: return
            stopScan()
            set(Phase.CONNECTING, "连接中 …")
            try {
                gatt = dev.connectGatt(appContext, false, gattCallback, BluetoothDevice.TRANSPORT_LE)
            } catch (e: SecurityException) {
                set(Phase.FAILED, "缺少蓝牙权限")
            }
        }
        override fun onScanFailed(errorCode: Int) {
            scanning = false; set(Phase.FAILED, "扫描失败($errorCode)")
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        @SuppressLint("MissingPermission")
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                set(Phase.CONNECTING, "发现服务 …")
                try { g.discoverServices() } catch (_: SecurityException) {}
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                writeChar = null
                try { g.close() } catch (_: Exception) {}
                if (gatt === g) gatt = null
                when (_state.value.phase) {
                    Phase.CONNECTED -> set(Phase.IDLE, "蓝牙已断开")
                    Phase.CONNECTING -> set(Phase.FAILED, "连接失败")
                    else -> {}
                }
            }
        }
        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val ch = g.getService(SERVICE_UUID)?.getCharacteristic(CHAR_UUID)
            if (ch == null) { set(Phase.FAILED, "未找到控制特征"); return }
            ch.writeType = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
            writeChar = ch
            set(Phase.CONNECTED, "已连接 $DEVICE_NAME")
        }
    }

    /** touches: 归一化 (u, v);force=true 立即发(用于抬手后马上告诉设备"没人了")。 */
    @SuppressLint("MissingPermission")
    fun sendTouches(touches: List<Pair<Float, Float>>, force: Boolean = false) {
        val g = gatt ?: return
        val ch = writeChar ?: return
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastSend < SEND_INTERVAL_MS) return
        lastSend = now
        val data = encode(touches)
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeCharacteristic(ch, data, BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE)
            } else {
                @Suppress("DEPRECATION") ch.value = data
                @Suppress("DEPRECATION") g.writeCharacteristic(ch)
            }
        } catch (_: Exception) { /* 偶发失败,下一帧重试 */ }
    }

    private fun encode(list: List<Pair<Float, Float>>): ByteArray {
        val n = minOf(list.size, MAX_TOUCHES)
        val buf = ByteArray(1 + n * 4)
        buf[0] = n.toByte()
        for (i in 0 until n) {
            val (u, v) = list[i]
            val uu = (u.coerceIn(0f, 1f) * 65535f).roundToInt().coerceIn(0, 65535)
            val vv = (v.coerceIn(0f, 1f) * 65535f).roundToInt().coerceIn(0, 65535)
            buf[1 + i * 4]     = ((uu shr 8) and 0xff).toByte()
            buf[1 + i * 4 + 1] = (uu and 0xff).toByte()
            buf[1 + i * 4 + 2] = ((vv shr 8) and 0xff).toByte()
            buf[1 + i * 4 + 3] = (vv and 0xff).toByte()
        }
        return buf
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        stopScan()
        writeChar = null
        val g = gatt; gatt = null
        try { g?.disconnect(); g?.close() } catch (_: Exception) {}
    }
}
