package com.ysara.xrhud

import android.annotation.SuppressLint
import android.bluetooth.*
import android.bluetooth.le.*
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import java.util.LinkedList
import java.util.UUID

class BleManager(
    private val context: Context,
    private val onDataReceived: (HudData) -> Unit
) {
    companion object {
        private const val TAG = "BleManager"
        val SERVICE_UUID: UUID = UUID.fromString("4fafc201-1fb5-459e-8fcc-c5c9c331914b")
        val CHAR_UUID: UUID = UUID.fromString("beb5483e-36e1-4688-b7f5-ea07361b26a8")
        val CCCD_UUID: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        private const val SCAN_TIMEOUT = 30000L
        private const val DEVICE_NAME = "XR_HUD_ESP32"
        private const val POLL_INTERVAL = 500L
    }

    private val bluetoothAdapter: BluetoothAdapter? =
        (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
    private var bluetoothGatt: BluetoothGatt? = null
    private var scanning = false
    private val handler = Handler(Looper.getMainLooper())
    private val hudData = HudData()
    private var dataBuffer = StringBuilder()
    private var pollRunnable: Runnable? = null
    private var targetCharacteristic: BluetoothGattCharacteristic? = null

    // GATT 操作队列，防止并发操作导致卡死
    private val gattQueue = LinkedList<Runnable>()
    private var gattBusy = false

    var onConnectionStateChanged: ((Boolean) -> Unit)? = null
    var onStatusMessage: ((String) -> Unit)? = null

    private fun enqueueGattOp(op: Runnable) {
        synchronized(gattQueue) {
            gattQueue.add(op)
            if (!gattBusy) {
                gattBusy = true
                gattQueue.poll()?.run()
            }
        }
    }

    private fun nextGattOp() {
        synchronized(gattQueue) {
            val next = gattQueue.poll()
            if (next != null) {
                next.run()
            } else {
                gattBusy = false
            }
        }
    }

    @SuppressLint("MissingPermission")
    fun startScan() {
        if (bluetoothAdapter == null) { onStatusMessage?.invoke("设备不支持蓝牙"); return }
        if (!bluetoothAdapter.isEnabled) { onStatusMessage?.invoke("请打开蓝牙"); return }
        if (scanning) return
        val scanner = bluetoothAdapter.bluetoothLeScanner ?: return

        handler.postDelayed({
            if (scanning) {
                scanning = false
                scanner.stopScan(scanCallback)
                onStatusMessage?.invoke("未找到ESP32，重试中...")
                handler.postDelayed({ startScan() }, 5000)
            }
        }, SCAN_TIMEOUT)

        scanning = true
        scanner.startScan(null,
            ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(),
            scanCallback)
        onStatusMessage?.invoke("正在搜索ESP32...")
    }

    @SuppressLint("MissingPermission")
    fun stopScan() {
        if (!scanning) return
        scanning = false
        bluetoothAdapter?.bluetoothLeScanner?.stopScan(scanCallback)
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        stopPolling()
        synchronized(gattQueue) { gattQueue.clear(); gattBusy = false }
        bluetoothGatt?.disconnect()
        bluetoothGatt?.close()
        bluetoothGatt = null
    }

    private val scanCallback = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val name = result.device.name ?: result.scanRecord?.deviceName ?: return
            if (name != DEVICE_NAME) return
            stopScan()
            onStatusMessage?.invoke("找到ESP32，正在连接...")
            bluetoothGatt = result.device.connectGatt(context, false, gattCallback)
        }
        override fun onScanFailed(errorCode: Int) {
            scanning = false
            onStatusMessage?.invoke("扫描失败: $errorCode")
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        @SuppressLint("MissingPermission")
        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                Log.d(TAG, "已连接")
                handler.post { onConnectionStateChanged?.invoke(true); onStatusMessage?.invoke("已连接") }
                // 清空队列，重新开始
                synchronized(gattQueue) { gattQueue.clear(); gattBusy = false }
                gatt.discoverServices()
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                Log.d(TAG, "已断开")
                stopPolling()
                synchronized(gattQueue) { gattQueue.clear(); gattBusy = false }
                handler.post { onConnectionStateChanged?.invoke(false); onStatusMessage?.invoke("已断开，重连中...") }
                handler.postDelayed({ startScan() }, 3000)
            }
        }

        @SuppressLint("MissingPermission")
        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            if (status != BluetoothGatt.GATT_SUCCESS) return
            val char = gatt.getService(SERVICE_UUID)?.getCharacteristic(CHAR_UUID) ?: return
            targetCharacteristic = char
            Log.d(TAG, "服务发现成功, props=${char.properties}")

            gatt.setCharacteristicNotification(char, true)

            val descriptor = char.getDescriptor(CCCD_UUID)
            if (descriptor != null) {
                // 先写 descriptor，写完后在回调里启动轮询
                enqueueGattOp(Runnable {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        gatt.writeDescriptor(descriptor, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
                    } else {
                        @Suppress("DEPRECATION")
                        descriptor.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                        @Suppress("DEPRECATION")
                        gatt.writeDescriptor(descriptor)
                    }
                })
            } else {
                // 没有 descriptor，直接启动轮询
                startPolling(gatt, char)
                handler.post { onStatusMessage?.invoke("轮询模式") }
            }
        }

        override fun onDescriptorWrite(gatt: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) {
            Log.d(TAG, "descriptorWrite status=$status")
            nextGattOp() // 释放队列
            // descriptor 写完，启动轮询作为备用
            val char = targetCharacteristic
            if (char != null) {
                startPolling(gatt, char)
            }
            handler.post { onStatusMessage?.invoke("数据通道就绪") }
        }

        // notify 回调 (API 33+)
        override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray) {
            processData(value.toString(Charsets.UTF_8))
        }

        // notify 回调 (旧API)
        @Deprecated("Deprecated in API 33")
        override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
            @Suppress("DEPRECATION")
            processData(characteristic.value?.toString(Charsets.UTF_8) ?: return)
        }

        // 轮询读取回调 (API 33+)
        override fun onCharacteristicRead(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray, status: Int) {
            nextGattOp() // 释放队列
            if (status == BluetoothGatt.GATT_SUCCESS && value.isNotEmpty()) {
                processData(value.toString(Charsets.UTF_8))
            }
        }

        // 轮询读取回调 (旧API)
        @Deprecated("Deprecated in API 33")
        override fun onCharacteristicRead(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int) {
            nextGattOp() // 释放队列
            if (status == BluetoothGatt.GATT_SUCCESS) {
                @Suppress("DEPRECATION")
                val data = characteristic.value?.toString(Charsets.UTF_8) ?: return
                if (data.isNotBlank()) processData(data)
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun startPolling(gatt: BluetoothGatt, char: BluetoothGattCharacteristic) {
        stopPolling()
        pollRunnable = object : Runnable {
            override fun run() {
                if (bluetoothGatt != null) {
                    // 通过队列执行读取，避免和其他GATT操作冲突
                    enqueueGattOp(Runnable { gatt.readCharacteristic(char) })
                    handler.postDelayed(this, POLL_INTERVAL)
                }
            }
        }
        handler.post(pollRunnable!!)
    }

    private fun stopPolling() {
        pollRunnable?.let { handler.removeCallbacks(it) }
        pollRunnable = null
    }

    private fun processData(raw: String) {
        dataBuffer.append(raw)
        while (dataBuffer.contains("\n")) {
            val idx = dataBuffer.indexOf("\n")
            val line = dataBuffer.substring(0, idx).trim()
            dataBuffer.delete(0, idx + 1)
            if (line.isEmpty()) continue
            try {
                for (part in line.split(";")) {
                    val kv = part.split(":", limit = 2)
                    if (kv.size != 2) continue
                    when (kv[0].trim()) {
                        "HR" -> hudData.heartRate = kv[1].trim().toIntOrNull() ?: 0
                        "SPD" -> hudData.speed = kv[1].trim().toIntOrNull() ?: 0
                        "DEST" -> hudData.destination = kv[1].trim()
                        "TIME" -> hudData.remainingTime = kv[1].trim()
                        "DIST" -> hudData.remainingDistance = kv[1].trim()
                        "LOC" -> hudData.currentLocation = kv[1].trim()
                        "TURN" -> hudData.nextTurnDirection = parseTurn(kv[1].trim())
                        "TDIST" -> hudData.nextTurnDistance = kv[1].trim()
                        "LS" -> hudData.leftSignal = kv[1].trim() == "1"
                        "RS" -> hudData.rightSignal = kv[1].trim() == "1"
                    }
                }
                handler.post { onDataReceived(hudData.copy()) }
            } catch (e: Exception) {
                Log.e(TAG, "解析错误", e)
            }
        }
    }

    private fun parseTurn(v: String) = when (v.uppercase()) {
        "L" -> TurnDirection.LEFT; "R" -> TurnDirection.RIGHT
        "S" -> TurnDirection.STRAIGHT; "U" -> TurnDirection.U_TURN
        "SL" -> TurnDirection.SLIGHT_LEFT; "SR" -> TurnDirection.SLIGHT_RIGHT
        else -> TurnDirection.NONE
    }
}
