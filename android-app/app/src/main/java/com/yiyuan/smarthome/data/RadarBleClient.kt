package com.yiyuan.smarthome.data

import android.annotation.SuppressLint
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import java.util.UUID

/** 雷达 BLE 状态:连接与否 + 当前目标列表。 */
data class RadarState(
    val connected: Boolean = false,
    val targets: List<RadarTarget> = emptyList(),
    val status: String = "未连接",
)

/**
 * BSD 毫米波雷达(ESP32-S3,Nordic UART Service)。
 * 帧:[0xBD][count:u8][r:s8, a:s8, v:s8, id:u8] × count,~150ms 一帧。
 * 距离/角度的物理换算是固件相关的近似值,如与实测不符,调下面三个 *_SCALE 常量。
 */
class RadarBleClient(private val context: Context) {

    companion object {
        val NUS_SERVICE: UUID = UUID.fromString("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
        val NUS_TX: UUID = UUID.fromString("6E400003-B5A3-F393-E0A9-E50E24DCCA9E") // Notify
        val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        const val NAME_HINT = "BSD"          // 设备名包含 BSD 即认为是雷达
        const val FRAME_HEADER = 0xBD

        // 物理换算(近似,按固件标定)
        const val RANGE_SCALE = 0.1f         // s8 → m
        const val ANGLE_FULLSCALE = 40f      // s8(±127)线性映射到 ±40°
        const val VELO_SCALE = 1.0f          // s8 → m/s
    }

    @SuppressLint("MissingPermission")
    fun connect(): Flow<RadarState> = callbackFlow {
        val mgr = context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
        val adapter = mgr.adapter
        if (adapter == null || !adapter.isEnabled) {
            trySend(RadarState(status = "蓝牙未开启"))
            awaitClose { }
            return@callbackFlow
        }
        trySend(RadarState(status = "扫描中…"))

        var gatt: BluetoothGatt? = null
        val scanner = adapter.bluetoothLeScanner

        val gattCb = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothGatt.STATE_CONNECTED) {
                    trySend(RadarState(status = "发现服务…"))
                    g.discoverServices()
                } else if (newState == BluetoothGatt.STATE_DISCONNECTED) {
                    trySend(RadarState(connected = false, status = "已断开"))
                }
            }

            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
                val tx = g.getService(NUS_SERVICE)?.getCharacteristic(NUS_TX)
                if (tx == null) {
                    trySend(RadarState(status = "未找到雷达服务"))
                    return
                }
                g.setCharacteristicNotification(tx, true)
                tx.getDescriptor(CCCD)?.let { d ->
                    d.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                    g.writeDescriptor(d)
                }
                trySend(RadarState(connected = true, status = "已连接"))
            }

            // Android 13+ 新签名
            override fun onCharacteristicChanged(
                g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray
            ) {
                if (c.uuid == NUS_TX) decode(value)?.let {
                    trySend(RadarState(connected = true, targets = it, status = "已连接"))
                }
            }

            // 旧签名(API < 33)
            @Deprecated("Deprecated in API 33")
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
                if (c.uuid == NUS_TX) decode(c.value)?.let {
                    trySend(RadarState(connected = true, targets = it, status = "已连接"))
                }
            }
        }

        val scanCb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val dev = result.device
                val name = dev.name ?: result.scanRecord?.deviceName ?: ""
                if (name.contains(NAME_HINT, ignoreCase = true)) {
                    scanner?.stopScan(this)
                    trySend(RadarState(status = "连接 $name …"))
                    gatt = dev.connectGatt(context, false, gattCb)
                }
            }
            override fun onScanFailed(errorCode: Int) {
                trySend(RadarState(status = "扫描失败 $errorCode"))
            }
        }

        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
        scanner?.startScan(null, settings, scanCb)

        awaitClose {
            runCatching { scanner?.stopScan(scanCb) }
            runCatching { gatt?.disconnect(); gatt?.close() }
        }
    }

    private fun decode(data: ByteArray): List<RadarTarget>? {
        if (data.size < 2 || (data[0].toInt() and 0xFF) != FRAME_HEADER) return null
        val count = data[1].toInt() and 0xFF
        val out = ArrayList<RadarTarget>(count)
        for (i in 0 until count) {
            val off = 2 + i * 4
            if (off + 3 >= data.size) break
            val r = data[off].toInt()          // s8
            val a = data[off + 1].toInt()      // s8
            val v = data[off + 2].toInt()      // s8
            val id = data[off + 3].toInt() and 0xFF
            out.add(
                RadarTarget(
                    rangeM = (if (r >= 0) r else 0) * RANGE_SCALE,
                    angleDeg = a / 127f * ANGLE_FULLSCALE,
                    velocity = v * VELO_SCALE,
                    id = id,
                )
            )
        }
        return out
    }
}
