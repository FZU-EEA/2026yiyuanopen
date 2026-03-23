package com.bsd.monitor.viewmodel

import android.app.Application
import android.bluetooth.BluetoothDevice
import androidx.lifecycle.AndroidViewModel
import com.bsd.monitor.ble.BleManager
import com.bsd.monitor.ble.BleStatus
import com.bsd.monitor.ble.ScannedDevice
import com.bsd.monitor.model.BsdState
import kotlinx.coroutines.flow.StateFlow

class BsdViewModel(application: Application) : AndroidViewModel(application) {

    private val bleManager = BleManager(application)

    // ── Exposed state flows ──────────────────────────────────────────────────
    val bleStatus: StateFlow<BleStatus>      = bleManager.bleStatus
    val bsdState: StateFlow<BsdState>        = bleManager.bsdState
    val scannedDevices: StateFlow<List<ScannedDevice>> = bleManager.scannedDevices

    // ── Permission state ─────────────────────────────────────────────────────
    /** True when the app needs to request runtime permissions before scanning. */
    val needsPermissions: Boolean
        get() = !bleManager.hasRequiredPermissions()

    // ── Actions ──────────────────────────────────────────────────────────────
    fun startScan() = bleManager.startScan()
    fun stopScan()  = bleManager.stopScan()

    fun connect(device: BluetoothDevice) = bleManager.connect(device)
    fun connect(scanned: ScannedDevice)  = bleManager.connect(scanned.device)

    fun disconnect() = bleManager.disconnect()

    override fun onCleared() {
        bleManager.disconnect()
        super.onCleared()
    }
}
